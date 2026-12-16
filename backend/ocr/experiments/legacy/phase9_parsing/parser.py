"""Receipt rows (ocr/rows.py) -> purchased items and receipt metadata.

    from ocr.parsing import parse, parse_baseline
    result = parse(layout)            # contextual, layout-aware parser (recommended)
    result = parse_baseline(layout)   # rule-based baseline: keyword exclusion + price pattern, row by row

Input is the output of rows.reconstruct (physical rows in reading order, each with its detections). Neither
parser reads ground truth, and neither modifies its input: every item points back to its row and detection ids,
and every row of the receipt is listed with the role the parser gave it.

Contextual parser (docs/parsing.md explains each decision)
  1. read each row: tokens with OCR-tolerant numbers (tokens.py), structure keywords (lexicon.py, one OCR edit
     allowed on words of 5+ letters), quantity patterns, line total = rightmost amount not used by a quantity
     pattern, product code, tax flag, name = the remaining words.
  2. role per row: excluded (summary / payment / transaction metadata), discount, column header, quantity line,
     item (name + amount), name only, amount only, other.
  3. sections: the item zone runs from the first item-like row (or just after a column header) to the first
     subtotal/total row that carries an amount. Header rows above and summary/payment rows below are never items.
  4. assembly inside the zone: name-only rows (up to 3) followed by an amount or quantity-with-amount row form
     one multiline item; a quantity line without its own total attaches to the neighbouring item whose total it
     explains (qty x unit price = total), else to the item above (flagged); a discount attaches to the item
     above; an orphan amount is reported, not turned into an item.
  5. evidence score per item (WEIGHTS): an item with a name and an amount scores 3.5, the threshold for
     status 'item'; price-column alignment, a product code, a tax flag and a consistent qty x price add
     confidence; low OCR confidence and row ambiguity subtract. Anything below, or without a name and an amount,
     is kept with status 'uncertain' and marked for review, never silently dropped.
"""

from __future__ import annotations

import copy
import re
import time
from functools import lru_cache
from statistics import median

from . import food as F
from .lexicon import (COLUMN_HEADER, COMPANY_SUFFIX, DISCOUNT, EXCLUDE_GROUPS, FOOD, NON_FOOD, PAYMENT,
                      QTY_LINE_WORDS)
from .tokens import Token, number_style, row_tokens, within_one_edit

SCHEMA = "receipt-items/1"
WEIGHTS = {"has_total": 2.0, "has_name": 1.5, "total_aligned": 1.0, "has_code": 0.5, "tax_flag": 0.5,
           "qty_consistent": 1.0, "low_confidence": -1.0, "row_ambiguity": -0.5}
ITEM_THRESHOLD = WEIGHTS["has_total"] + WEIGHTS["has_name"]
LOW_CONFIDENCE = 0.4
MAX_NAME_ROWS = 3
ALIGN_H = 2.5
WEIGHT_UNITS = {"lb", "kg", "g", "oz"}
PACKAGE = re.compile(r"(?<![\w.,])([1-9]\d{0,3}(?:[.,]\d+)?|0[.,]\d+)\s*(FL\s?OZ|[O0]Z|LBS?|KG|GR?|ML|LTR|L|CT|PK|PACK|DOZ|DZ|CNT|MG|S)\b",
                     re.I)
PACKAGE_UNITS = {"FLOZ": "fl oz", "FL OZ": "fl oz", "OZ": "oz", "0Z": "oz", "LB": "lb", "LBS": "lb", "KG": "kg", "G": "g",
                 "GR": "g", "ML": "ml", "LTR": "l", "L": "l", "CT": "count", "CNT": "count", "PK": "pack",
                 "PACK": "pack", "DOZ": "dozen", "DZ": "dozen", "MG": "mg", "S": "count"}
PHONE = re.compile(r"\(?\b\d{3}\)?[\s.-]\d{3}[\s.-]\d{4}\b|\b0\d{1,2}-\d{6,8}\b|\+\d{2}[\d\s-]{8,}")
US_ZIP = re.compile(r"\b[A-Z]{2}\s+\d{5}(?:-\d{4})?\b")
DATE_RES = [re.compile(r"\b\d{1,2}[/\-.]\d{1,2}[/\-.]\d{2,4}\b"), re.compile(r"\b\d{4}[/\-.]\d{1,2}[/\-.]\d{1,2}\b"),
            re.compile(r"\b\d{1,2}\s*[/\- ]?\s*(?:JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)[A-Z]*\s*[/\- ]?\s*\d{2,4}\b", re.I)]
_KW_MAP = str.maketrans({"0": "O", "1": "I", "|": "L", "]": "L", ")": "L", "[": "L", "!": "I", "$": "S", "@": "A"})
_PROTECTED = FOOD | NON_FOOD | {"CHARGER", "TOTS"}


# --- keywords ------------------------------------------------------------------------------------------------------

def _kw_word(text: str) -> str:
    w = text.upper()
    if w in ("PB1", "PBI", "PB 1", "PB I"):
        return "PB1"
    return re.sub(r"[^A-Z]", "", w.translate(_KW_MAP))


def _match(word: str, vocab, fuzzy: bool) -> str | None:
    if word in vocab:
        return word
    return _fuzzy(word, frozenset(vocab)) if fuzzy else None


@lru_cache(maxsize=65536)
def _fuzzy(word: str, vocab: frozenset) -> str | None:
    if len(word) >= 5 and word not in _PROTECTED:
        for k in sorted(vocab):
            if len(k) >= 5 and within_one_edit(word, k):
                return k
    return None


def keyword_hits(texts: list[str], groups: dict, fuzzy: bool = True) -> dict[str, list[str]]:
    """{group: matched keywords} over single words and pairs of adjacent words ("SUB TOTAL", "KEMBA| I")."""
    words = [w for w in (_kw_word(t) for t in texts) if w]
    cands = words + [a + b for a, b in zip(words, words[1:])]
    exact = {c for c in cands if any(c in v for v in groups.values())}
    out = {}
    for g, vocab in groups.items():
        hits = sorted({h for c in cands if (h := _match(c, vocab, fuzzy and c not in exact))})
        if hits:
            out[g] = hits
    return out


# --- quantity patterns ---------------------------------------------------------------------------------------------

def _amount(t: Token | None):
    return t is not None and t.kind in ("MONEY", "NUM") and t.value is not None


def _close(a: float, b: float, style: str) -> bool:
    tol = 1.0 if style == "grouped" else max(0.011, 0.01 * abs(b))
    return abs(a - b) <= tol


def find_quantity(toks: list[Token], style: str, allowed: tuple) -> dict | None:
    """The first purchased-quantity pattern in a row. Returns value, unit, unit price, the pattern, and the token
    positions it used (so they are not mistaken for the line total, the code or the name)."""
    n = len(toks)
    k = lambda i: toks[i].kind if 0 <= i < n else None  # noqa: E731

    def res(pattern, q, unit, p_tok, used, weak=False, price=None):
        used = sorted(set(used))
        return {"value": q, "unit": unit, "pattern": pattern, "weak": weak,
                "unit_price": price if price is not None else (p_tok.value if _amount(p_tok) else None),
                "unit_price_token": p_tok, "pos": set(used),
                "text": " ".join(toks[i].text for i in used), "detection_ids": sorted({toks[i].det for i in used})}

    for i in range(n):
        t = toks[i]
        # weight: 0.41 lb @ 1 lb / 0.49   |   1.08 lb @ 1.99 / lb
        if "weight" in allowed and t.kind in ("NUM", "MONEY", "INT") and k(i + 1) == "UNIT" \
                and toks[i + 1].norm in WEIGHT_UNITS and (k(i + 2) == "AT" or (k(i + 2) == "INT" and toks[i + 2].text in ("0", "O", "o"))):
            j = i + 3
            if k(j) == "INT" and toks[j].value == 1 and k(j + 1) == "UNIT":
                j += 2
            while j < n and toks[j].text == "/":
                j += 1
            if j < n and _amount(toks[j]):
                end = j
                if k(j + 1) == "WORD" and toks[j + 1].text == "/" or (j + 2 < n and toks[j + 1].text == "/" and k(j + 2) == "UNIT"):
                    end = j + 2
                return res("weight", t.value, toks[i + 1].norm, toks[j], range(i, end + 1))
        # count @ unit price: 2 @ 0.49 | 3EA @ 0.29/EA | Zx @12.000 | 2 0 1.82 ('@' read as '0')
        if "at" in allowed and t.kind in ("INT", "QTYX") and t.value and 0 < t.value < 1000:
            j = i + 1
            if k(j) in ("UNIT",) and toks[j].norm == "each":
                j += 1
            at_as_zero = "weight" in allowed and k(j) == "INT" and toks[j].text in ("0", "O") and \
                j + 1 < n and toks[j + 1].kind in ("MONEY", "NUM", "INT") and j + 2 >= n
            if k(j) == "AT" or at_as_zero:
                p = toks[j + 1] if j + 1 < n else None
                end = j + 1 if p is not None and p.kind in ("MONEY", "NUM", "INT") else j
                if end + 2 < n + 1 and end + 1 < n and toks[end + 1].text == "/":
                    end += 2 if end + 2 < n else 1
                return res("at", t.value, "each", p if p is not None and p.kind in ("MONEY", "NUM") else None,
                           range(i, min(end, n - 1) + 1))
        # count x unit price: 2 X 1,00 | 1X 12,80 | 2 * 2,60 | 2x4000
        if "x" in allowed:
            if t.kind == "QTYX" and " " in t.norm:  # "2X4000": quantity and price in one token
                p = float(t.norm.split()[1])
                last = next((x for x in reversed(toks) if x.kind == "MONEY"), None)
                # "15X20" is a dimension unless the arithmetic or an integer-currency price supports a quantity
                if (last is not None and _close(t.value * p, last.value, style)) or (style == "grouped" and p >= 100):
                    return res("x", t.value, "each", None, [i], price=p)
            if t.kind == "INT" and t.value and 0 < t.value < 1000 and k(i + 1) == "X" and _amount(toks[i + 2] if i + 2 < n else None):
                return res("x", t.value, "each", toks[i + 2], [i, i + 1, i + 2])
            if t.kind == "QTYX" and t.value and not t.norm.startswith("X") and k(i + 1) in ("MONEY", "NUM"):
                return res("x", t.value, "each", toks[i + 1], [i, i + 1])
            if t.kind == "QTYX" and t.value and not t.norm.startswith("X") and k(i + 1) == "AT" \
                    and _amount(toks[i + 2] if i + 2 < n else None):
                return res("x", t.value, "each", toks[i + 2], [i, i + 1, i + 2])
    if "x" in allowed:
        for i, t in enumerate(toks):  # standalone "x2" / "2x" next to a name
            if t.kind == "QTYX" and t.value and " " not in t.norm:
                return res("x", t.value, "each", None, [i])
    if "column" in allowed:
        money = [i for i, t in enumerate(toks) if t.kind == "MONEY"]
        for a, b in zip(money, money[1:]):
            mid = [i for i in range(a + 1, b) if toks[i].kind == "INT"]
            if len(mid) == 1 and b == a + 2 and 0 < toks[mid[0]].value < 1000 \
                    and _close(toks[a].value * toks[mid[0]].value, toks[b].value, style):  # price qty total
                return res("column", toks[mid[0]].value, "each", toks[a], [a, mid[0]])
            if a >= 1 and toks[a - 1].kind == "INT" and 0 < toks[a - 1].value < 1000 \
                    and _close(toks[a - 1].value * toks[a].value, toks[b].value, style):  # qty price total
                return res("column", toks[a - 1].value, "each", toks[a], [a - 1, a])
        if money:
            last = money[-1]
            if last >= 2 and toks[last - 1].kind == "INT" and 0 < toks[last - 1].value < 100 \
                    and toks[last - 2].kind == "WORD" and len(money) == 1:  # name qty total
                return res("column", toks[last - 1].value, "each", None, [last - 1], weak=True)
    if "leading" in allowed and len(toks) >= 3 and toks[0].kind == "INT" and 0 < toks[0].value < 1000 \
            and toks[1].kind == "X" and toks[2].kind == "WORD":  # '2 x NASI GORENG'
        return res("leading", toks[0].value, "each", None, [0, 1])
    if "leading" in allowed and toks and toks[0].kind == "QTYU" and toks[0].value:
        return res("leading", toks[0].value, toks[0].norm.split()[1].lower(), None, [0])
    if "leading" in allowed and len(toks) >= 2 and toks[0].kind == "INT" and 0 < toks[0].value < 100 \
            and toks[1].kind == "WORD" and sum(c.isalpha() for c in toks[1].text) >= 2:
        return res("leading", toks[0].value, "each", None, [0], weak=True)
    return None


# --- one row -------------------------------------------------------------------------------------------------------

def _right_edge(row: dict, det_id: str) -> float | None:
    for d in row["detections"]:
        if d["id"] == det_id:
            return max(p[0] for p in d["polygon"])
    return None


def analyze_row(row: dict, style: str, *, contextual: bool = True) -> dict:
    toks = row_tokens(row, style, tolerant=contextual, infer_separator=contextual)
    allowed = ("weight", "at", "x", "column", "leading") if contextual else ("at", "x")
    qty = find_quantity(toks, style, allowed)
    used = qty["pos"] if qty else set()
    free = [t for t in toks if t.kind == "MONEY" and t.pos not in used]
    total = free[-1] if free else None
    if total is None and contextual and style == "grouped":
        ints = [t for t in toks if t.kind == "INT" and t.pos not in used and t.value >= 100]
        if ints and ints[-1].pos >= len(toks) - 2:
            total = ints[-1]
        elif toks and toks[-1].kind == "INT" and toks[-1].value == 0 and toks[-1].pos not in used and len(toks) >= 2:
            total = toks[-1]  # a printed 0 in the price column (free item)
    flags = []
    if total is not None:
        for t in toks[total.pos + 1:]:
            if t.kind == "WORD" and 1 <= len(t.text) <= 3 and t.text.isalpha() and t.text.isupper():
                flags.append(t.text)
    code = next((t for t in toks if t.kind == "CODE" and t.pos not in used), None)
    stop = total.pos if total is not None else len(toks)
    span = toks[:stop]
    if code is not None and any(t.kind == "WORD" and sum(c.isalpha() for c in t.text) >= 3 for t in toks[:code.pos]):
        span = toks[:code.pos]  # NAME CODE [flag] PRICE: what follows the code is not the name
    name_toks = [t for t in span if t.pos not in used and t.kind in ("WORD", "UNIT", "INT", "NUM", "PERCENT", "X", "QTYX", "QTYU")]  # unused '15X20' stays in the name
    name_toks = [t for t in name_toks if t.kind != "WORD" or any(c.isalnum() for c in t.text)]
    while name_toks and name_toks[-1].kind != "WORD" and not (
            name_toks[-1].kind == "UNIT" and len(name_toks) >= 2 and name_toks[-2].kind in ("INT", "NUM")) and not (
            name_toks[-1].kind == "QTYX" and " " in name_toks[-1].norm):  # keep '2 LB' and a dimension '15X20'
        name_toks.pop()
    while name_toks and name_toks[0].kind not in ("WORD",):
        name_toks.pop(0)
    texts = [t.text for t in toks if t.kind in ("WORD", "UNIT")]
    groups = {**EXCLUDE_GROUPS, "discount": DISCOUNT}
    hits = keyword_hits(texts, groups, fuzzy=contextual)
    if any("#" in t.text for t in toks if t.kind in ("WORD", "CODE")):
        hits.setdefault("meta", []).append("#")
    text = row["text"]
    if PHONE.search(text) or US_ZIP.search(text):
        hits.setdefault("meta", []).append("phone/zip")
    if any(rx.search(text) for rx in DATE_RES):
        hits.setdefault("meta", []).append("date")
    kw_words = {h for v in hits.values() for h in v}
    name_words = [t for t in name_toks if t.kind == "WORD" and sum(c.isalpha() for c in t.text) >= 3
                  and _kw_word(t.text) not in kw_words and _kw_word(t.text) not in QTY_LINE_WORDS]
    header_cols = keyword_hits(texts, {"cols": COLUMN_HEADER}, fuzzy=False).get("cols", [])
    excluded = [g for g in EXCLUDE_GROUPS if g in hits]
    is_discount = "discount" in hits or (total is not None and total.value is not None and total.value < 0)
    if len(header_cols) >= 2 and not free:
        role = "column_header"
    elif excluded:
        role = "excluded"
    elif is_discount:
        role = "discount"
    elif qty and qty["pattern"] in ("weight", "at", "x", "column") and not qty["weak"] and not name_words:
        role = "quantity"
    elif name_words and total is not None:
        role = "item"
    elif name_words:
        role = "name"
    elif total is not None:
        role = "amount"
    else:
        role = "other"
    confs = [d["confidence"] for d in row["detections"] if d.get("confidence") is not None]
    return {"row": row, "tokens": toks, "qty": qty, "total": total, "code": code, "flags": flags,
            "name_tokens": name_toks, "has_name": bool(name_words), "hits": hits, "role": role,
            "excluded_groups": excluded, "conf": confs,
            "total_right": _right_edge(row, total.det) if total is not None else None}


# --- items ---------------------------------------------------------------------------------------------------------

def _package(name: str) -> dict | None:
    for m in PACKAGE.finditer(name):
        unit = m.group(2).upper().replace(" ", "")
        if unit == "S" and not re.search(r"\d+\s*'?S\b", m.group(0)):
            continue
        return {"value": float(m.group(1).replace(",", ".")), "unit": PACKAGE_UNITS.get(unit, unit.lower()),
                "text": m.group(0)}
    return None


def _money_out(t: Token | None) -> dict | None:
    if t is None or t.value is None:
        return None
    d = {"value": t.value, "text": t.text, "detection_id": t.det}
    if t.corrected:
        d["ocr_corrected"] = True
    if t.inferred:
        d["separator_inferred"] = True
    return d


def _build_item(k: int, group: list[dict], style: str, contextual: bool, price_col, H) -> dict:
    name_rows = [g for g in group if g["role"] in ("name", "item") or (g["role"] == "amount" and g["name_tokens"])]
    name = " ".join(t.text for g in name_rows for t in g["name_tokens"]).strip()
    total_row = next((g for g in reversed(group) if g["total"] is not None and g["role"] != "discount"), None)
    total = total_row["total"] if total_row else None
    qrow = next((g for g in group if g.get("attached_qty") or (g["qty"] and g["role"] == "quantity")), None) or \
        next((g for k, g in enumerate(group) if g["qty"] and (k == 0 or g["qty"]["pattern"] != "leading")), None)
    q = qrow["qty"] if qrow else None
    code = next((g["code"] for g in group if g["code"] is not None), None)
    flags_tax = next((g["flags"] for g in group if g["flags"]), [])
    rows = [g["row"] for g in group]
    dets = [d for r in rows for d in r["detections"]]
    confs = [d["confidence"] for d in dets if d.get("confidence") is not None]
    row_flags = sorted({f for r in rows for f in r["flags"]})
    item_flags = []
    quantity = {"observed": False, "value": None, "unit": None}
    unit_price = None
    consistent = None
    if q:
        quantity = {"observed": True, "value": q["value"], "unit": q["unit"], "text": q["text"], "pattern": q["pattern"],
                    "detection_ids": q["detection_ids"]}
        if q["weak"]:
            quantity["weak_evidence"] = True
            item_flags.append(f"quantity_from_{q['pattern']}_position")
        if q["unit_price"] is not None:
            unit_price = {"value": q["unit_price"], "per": q["unit"],
                          **({"text": q["unit_price_token"].text, "detection_id": q["unit_price_token"].det}
                             if q.get("unit_price_token") is not None else {})}
        if q["unit_price"] is not None and total is not None and total.value is not None:
            consistent = _close(q["value"] * q["unit_price"], total.value, style)
            if not consistent:
                item_flags.append("quantity_price_total_mismatch")
    if any(g.get("qty_attachment") == "unverified" for g in group):
        item_flags.append("quantity_attachment_unverified")
    inventory = ({"value": quantity["value"], "unit": quantity["unit"], "assumed": False} if quantity["observed"]
                 else {"value": 1, "unit": "each", "assumed": True})
    weight_unit = quantity["unit"] if quantity["observed"] and quantity["unit"] in WEIGHT_UNITS else None
    aligned = bool(price_col is not None and H and total_row is not None and total_row["total_right"] is not None
                   and abs(total_row["total_right"] - price_col) <= ALIGN_H * H)
    mean_conf = sum(confs) / len(confs) if confs else None
    feats = {"has_total": total is not None, "has_name": bool(name) and any(g["has_name"] for g in group),
             "total_aligned": aligned, "has_code": code is not None, "tax_flag": bool(flags_tax),
             "qty_consistent": bool(consistent), "low_confidence": mean_conf is not None and mean_conf < LOW_CONFIDENCE,
             "row_ambiguity": any(f in row_flags for f in ("competing_rows", "tall_box", "mixed_heights"))}
    score = sum(WEIGHTS[f] for f, on in feats.items() if on)
    is_item = feats["has_total"] and feats["has_name"] and score >= ITEM_THRESHOLD and total.value != 0
    status = "item" if (is_item or not contextual) else "uncertain"
    reasons = []
    if status == "uncertain":
        reasons.append("uncertain_item")
    if not feats["has_total"]:
        reasons.append("no_price_found")
    elif total.value == 0:
        reasons.append("zero_price")
    if len(re.sub(r"[^A-Za-z]", "", name)) < 3:
        reasons.append("no_readable_name")
    if feats["low_confidence"] or (confs and min(confs) < 0.2):
        reasons.append("low_ocr_confidence")
    if feats["row_ambiguity"]:
        reasons.append("ambiguous_row_geometry")
    if total is not None and (total.corrected or total.inferred):
        reasons.append("price_read_with_ocr_correction")
    for f in item_flags:
        if f in ("quantity_price_total_mismatch", "quantity_attachment_unverified"):
            reasons.append(f)
    discounts = [{"value": -abs(g["total"].value) if g["total"] is not None and g["total"].value is not None else None,
                  "text": g["row"]["text"], "row_id": g["row"]["row_id"]} for g in group if g["role"] == "discount"]
    food = F.classify(name, weight_unit=weight_unit)
    return {
        "item_id": f"i{k}", "status": status, "score": round(score, 2), "features": feats,
        "name_raw": name, "code": ({"text": code.text, "value": code.norm, "detection_id": code.det,
                                    **({"ocr_corrected": True} if code.corrected else {})} if code else None),
        "quantity": quantity, "inventory_quantity": inventory, "package_size": _package(name),
        "unit_price": unit_price, "line_total": _money_out(total), "tax_flag": " ".join(flags_tax) or None,
        "discounts": discounts, "food": food,
        "source": {"row_ids": [r["row_id"] for r in rows], "detection_ids": [d["id"] for d in dets],
                   "passes": sorted({d.get("source", "pass1") for d in dets})},
        "ocr_confidence": {"mean": mean_conf, "min": min(confs) if confs else None},
        "flags": sorted(set(item_flags) | set(row_flags)),
        "review_required": bool(reasons), "review_reasons": reasons,
    }


def _price_column(infos) -> float | None:
    xs = [g["total_right"] for g in infos if g["role"] in ("item", "amount", "quantity") and g["total_right"] is not None]
    return median(xs) if xs else None


def _attach_quantity(groups, qinfo, prev_i, next_info, style):
    """A quantity line without its own total: give it to the item whose total it explains."""
    q = qinfo["qty"]
    def explains(g):
        t = next((x["total"] for x in reversed(g) if x["total"] is not None), None)
        return q["unit_price"] is not None and t is not None and t.value is not None and \
            _close(q["value"] * q["unit_price"], t.value, style)
    prev_g = groups[prev_i] if prev_i is not None else None
    if prev_g is not None and explains(prev_g):
        return "prev", "verified"
    if next_info is not None and next_info["role"] == "item" and explains([next_info]):
        return "next", "verified"
    if prev_g is not None:
        return "prev", "unverified"
    if next_info is not None and next_info["role"] == "item":
        return "next", "unverified"
    return None, None


def _continuation(name_info, prev_group) -> bool:
    """A words-only row right after an item that already has its price continues that item's description
    (CORD 'CHULPAN CHEESE 230,000' / 'DAK GALBI'). A row with a code, a quantity or a number of its own is a
    product line whose price was lost instead, and becomes its own (uncertain) item."""
    if any(t.kind not in ("WORD",) for t in name_info["name_tokens"]) or name_info["code"] is not None \
            or name_info["qty"] is not None or any(t.kind in ("INT", "NUM", "MONEY") for t in name_info["tokens"]):
        return False
    return any(x["total"] is not None for x in prev_group) and len(prev_group) < MAX_NAME_ROWS + 1


def _zone(infos) -> tuple[int, int, list[str]]:
    warns = []
    first = None
    e0 = next((i for i, g in enumerate(infos) if any(k in g["excluded_groups"] for k in ("subtotal", "total"))
               and any(t.kind == "MONEY" for t in g["tokens"])), len(infos))
    for i, g in enumerate(infos[:e0]):
        if g["role"] == "item":
            first = i
            break
        if g["role"] == "name":
            # a name whose price or quantity follows within MAX_NAME_ROWS, with no header information (date,
            # address, phone, column header) in between: '123 MAIN ST' / date / '2 @ 0.49' is not an item
            for j in range(i + 1, min(i + 1 + MAX_NAME_ROWS, e0)):
                if infos[j]["role"] in ("excluded", "column_header"):
                    break
                if infos[j]["role"] in ("amount", "quantity"):
                    first = i
                    break
            if first is not None:
                break
    end = None
    for i, g in enumerate(infos):
        if first is not None and i <= first:
            continue
        if any(k in g["excluded_groups"] for k in ("subtotal", "total")) and \
                any(t.kind == "MONEY" for t in g["tokens"]):
            end = i
            break
    if end is None and first is None:  # damaged amounts: the first subtotal/total word still ends the zone
        end = next((i for i, g in enumerate(infos) if any(k in g["excluded_groups"] for k in ("subtotal", "total"))), None)
    hdr = [i for i, g in enumerate(infos) if g["role"] == "column_header" and (end is None or i < end)]
    start = first if first is not None else len(infos)
    if first is not None and first >= 1 and infos[first - 1]["role"] == "quantity":
        start = first - 1  # '2X 13.000' printed above its item
    if first is None and end is not None:
        # no row looks like an item (damaged prices): keep the name rows above the total as uncertain candidates,
        # below the last row that is clearly header information
        meta_rows = [i for i, g in enumerate(infos[:end]) if g["hits"]]
        start = meta_rows[-1] + 1 if meta_rows else 0
        warns.append("no row with both a name and a price: candidates above the total are kept as uncertain")
    if hdr and hdr[0] < start:
        start = hdr[0] + 1
    if end is None:
        end = len(infos)
        if first is not None:
            warns.append("no subtotal/total line found: the item zone runs to the end of the receipt")
    return start, end, warns


def labelled_amounts(g) -> list[tuple[str, str, Token]]:
    """(group, keyword, amount) for each amount in a row, labelled by the nearest keyword to its left:
    'Tax .93 BAL 45.44' -> tax 0.93, total 45.44."""
    groups = {k: v for k, v in EXCLUDE_GROUPS.items() if k != "meta"}
    qualifier = bool(set(g["hits"].get("meta", [])) & {"INCLUDED", "INCLUSIVE", "INCL"})
    runs, cur, skip = [], None, False
    toks = g["tokens"]
    for i, t in enumerate(toks):
        if skip:
            skip = False
            continue
        if t.kind in ("WORD", "UNIT"):
            nxt = toks[i + 1].text if i + 1 < len(toks) and toks[i + 1].kind == "WORD" else ""
            pair = keyword_hits([t.text + nxt], groups) if nxt else {}
            hit = pair if pair else keyword_hits([t.text], groups)
            skip = bool(pair)
            if hit and not (qualifier and cur is not None):  # 'Total incl. GST', 'GST included in total'
                grp = "subtotal" if "subtotal" in hit else next(iter(hit))
                cur = [grp, hit[grp][0], None]
                runs.append(cur)
        elif t.kind == "MONEY" and cur is not None and not (i + 1 < len(toks) and toks[i + 1].text.startswith("%")):
            cur[2] = t  # the LAST amount after a keyword: 'TAX 7.000 % 3.46'
    return [(grp, kw, t) for grp, kw, t in runs if t is not None]


def _metadata(infos, start) -> dict:
    meta = {}
    head = infos[:start] if start < len(infos) else infos[:6]
    for g in head:
        words = [_kw_word(t.text) for t in g["tokens"] if t.kind == "WORD"]
        if any(w in COMPANY_SUFFIX for w in words):
            meta["store_name"] = {"text": g["row"]["text"], "row_id": g["row"]["row_id"], "evidence": "company word"}
            break
    if "store_name" not in meta:  # otherwise the largest lettering at the top: store names are printed big
        cands = []
        for g in head[:10]:
            letters = sum(c.isalpha() for c in g["row"]["text"])
            if letters >= 3 and letters / max(1, len(g["row"]["text"].replace(" ", ""))) >= 0.6 and not g["hits"]:
                hs = [max(p[1] for p in d["polygon"]) - min(p[1] for p in d["polygon"]) for d in g["row"]["detections"]]
                cands.append((median(hs), -g["row"]["reading_order"], g))
        if cands:
            g = max(cands, key=lambda c: c[:2])[2]
            meta["store_name"] = {"text": g["row"]["text"], "row_id": g["row"]["row_id"], "evidence": "largest text in header"}
    for g in infos:
        for rx in DATE_RES:
            m = rx.search(g["row"]["text"])
            if m:
                meta["date"] = {"text": m.group(0), "row_id": g["row"]["row_id"]}
                break
        if "date" in meta:
            break
    tm = next(((m.group(0), g) for g in infos for m in [re.search(r"(?<![\d.])\d{1,2}[:;.]\d{2}(?:[:;]\d{2})\s*(?:AM|PM)?|(?<![\d.:])\d{1,2}:\d{2}\s*(?:AM|PM)?\b",
                                                                  g["row"]["text"], re.I)] if m), None)
    if tm:
        meta["time"] = {"text": tm[0], "row_id": tm[1]["row"]["row_id"]}

    def rec(t, g, **extra):
        return {**_money_out(t), "row_id": g["row"]["row_id"], "row_text": g["row"]["text"], **extra}

    totals = []
    for g in infos:
        for grp, kw, t in labelled_amounts(g):
            if grp == "subtotal":
                meta.setdefault("subtotal", rec(t, g))
            elif grp == "tax" and "meta" not in g["hits"]:
                meta.setdefault("tax", rec(t, g))
            elif grp == "payment" and kw in ("CHANGE", "KEMBALI", "KEMBALIAN"):
                meta.setdefault("change", rec(t, g))
            elif grp == "payment" and "total" not in g["hits"]:
                meta.setdefault("payment", rec(t, g, method=kw))
            elif grp == "total" and t.value is not None and t.value > 0 and \
                    not set(g["hits"].get("meta", [])) & {"EXCLUDING", "EXCL"}:
                totals.append((t, g))
    if totals:
        t, g = max(totals, key=lambda x: (x[0].value, -x[1]["row"]["reading_order"]))
        meta["total"] = rec(t, g)
    for g in infos:
        if {"SOLD"} & set(g["hits"].get("meta", [])) or {"ITEMS", "QTYS"} & set(g["hits"].get("meta", [])):
            ints = [t for t in g["tokens"] if t.kind == "INT"]
            if ints:
                meta["items_sold"] = {"value": ints[-1].value, "text": g["row"]["text"], "row_id": g["row"]["row_id"]}
                break
    return meta


def _checks(items, meta, style, printed) -> list[str]:
    """Consistency of the items with the receipt's own printed amounts (subtotal / totals)."""
    warns = []
    tot = [i["line_total"]["value"] for i in items if i["line_total"]]
    disc = [d["value"] for i in items for d in i["discounts"] if d["value"] is not None]
    if printed and tot:
        s = sum(tot) + sum(disc)
        if not any(_close(s, p, style) or _close(sum(tot), p, style) for p in printed):
            ref = meta.get("subtotal") or meta.get("total") or {"value": printed[0]}
            warns.append(f"item prices add up to {s:g}, the receipt says {ref['value']:g}: items may be missing, "
                         f"extra or misread")
    if "items_sold" in meta and items:
        n_units = sum(i["inventory_quantity"]["value"] if i["inventory_quantity"]["unit"] == "each" else 1 for i in items)
        if meta["items_sold"]["value"] not in (len(items), n_units):
            warns.append(f"the receipt says {meta['items_sold']['value']:g} items sold; {len(items)} items were found")
    return warns


def _result(layout, algorithm, infos, items, meta, warns, zone, t0, style, unassigned):
    roles = {}
    for k, it in enumerate(items):
        for rid in it["source"]["row_ids"]:
            roles[rid] = it["item_id"]
    rows = []
    for i, g in enumerate(infos):
        r = g["row"]
        sec = None if zone is None else ("header" if i < zone[0] else "items" if i < zone[1] else "summary")
        rows.append({"row_id": r["row_id"], "reading_order": r["reading_order"], "text": r["text"], "role": g["role"],
                     "section": sec, "item_id": roles.get(r["row_id"]), "keywords": g["hits"] or None})
    for it in items:
        if it["food"]["class"] == "unknown":
            it.setdefault("warnings", []).append("food status unknown")
        if not it["quantity"]["observed"]:
            it.setdefault("warnings", []).append("quantity not printed: inventory quantity 1 is an assumption")
    return {"schema": SCHEMA, "algorithm": algorithm, "image": layout.get("image"), "number_style": style,
            "items": items, "metadata": meta, "rows": rows, "unassigned_rows": unassigned, "warnings": warns,
            "num_items": sum(i["status"] == "item" for i in items),
            "num_uncertain": sum(i["status"] == "uncertain" for i in items),
            "num_review": sum(i["review_required"] for i in items),
            "seconds": time.perf_counter() - t0}


def _prepare(layout, contextual):
    rows = [r for r in copy.deepcopy(layout["rows"])]
    style = number_style([r["text"] for r in rows])
    infos = [analyze_row(r, style, contextual=contextual) for r in rows if r["kind"] == "row"]
    return rows, style, infos


def parse(layout: dict) -> dict:
    """Contextual, layout-aware parser (module docstring)."""
    t0 = time.perf_counter()
    rows, style, infos = _prepare(layout, True)
    if not infos:
        return _result(layout, "contextual", [], [], {}, ["no text rows: empty or unreadable receipt"], None, t0,
                       style, [])
    start, end, warns = _zone(infos)
    zone = infos[start:end]
    H = layout.get("median_text_height")
    price_col = _price_column(zone)
    groups: list[list[dict]] = []
    unassigned = []
    i = 0
    while i < len(zone):
        g = zone[i]
        role = g["role"]
        if role == "item":
            groups.append([g])
            i += 1
        elif role == "name":
            j = i
            names = []
            while j < len(zone) and len(names) < MAX_NAME_ROWS and (zone[j]["role"] == "name" or (
                    zone[j]["role"] == "other" and names and j + 1 < len(zone)
                    and zone[j + 1]["role"] in ("amount", "quantity", "name"))):  # short noise rows inside an item block
                names.append(zone[j])
                j += 1
            nxt = zone[j] if j < len(zone) else None
            if not (nxt is not None and nxt["role"] in ("amount", "quantity")):
                while names and names[-1]["role"] == "other":
                    names.pop()
                    j -= 1
                nxt = zone[j] if j < len(zone) else None
            if nxt is not None and (nxt["role"] == "amount" or (nxt["role"] == "quantity" and nxt["total"] is not None)):
                groups.append(names + [nxt])
                i = j + 1
            else:
                for n in (x for x in names if x["role"] == "name"):
                    if groups and _continuation(n, groups[-1]):
                        groups[-1].append({**n, "continuation": True})
                    else:
                        groups.append([n])
                i = j
        elif role == "quantity":
            if g["total"] is not None and groups and all(x["total"] is None for x in groups[-1]):
                groups[-1].append(g)
            elif g["total"] is not None:
                if i + 1 < len(zone) and zone[i + 1]["role"] == "name":  # price line printed above its name
                    groups.append([g, zone[i + 1]])
                    i += 2
                    continue
                unassigned.append({"row_id": g["row"]["row_id"], "text": g["row"]["text"], "reason": "priced quantity line without a product name"})
            else:
                where, how = _attach_quantity(groups, g, len(groups) - 1 if groups else None,
                                              zone[i + 1] if i + 1 < len(zone) else None, style)
                g = {**g, "attached_qty": True, "qty_attachment": how}
                if where == "prev":
                    groups[-1].append(g)
                elif where == "next":
                    groups.append([g, zone[i + 1]])
                    i += 1
                else:
                    unassigned.append({"row_id": g["row"]["row_id"], "text": g["row"]["text"], "reason": "quantity line without an item"})
            i += 1
        elif role == "amount":
            if groups and all(x["total"] is None for x in groups[-1]):
                groups[-1].append(g)
            elif i + 1 < len(zone) and zone[i + 1]["role"] == "name":  # price line printed above its name
                groups.append([g, zone[i + 1]])
                i += 2
                continue
            else:
                unassigned.append({"row_id": g["row"]["row_id"], "text": g["row"]["text"], "reason": "amount without a product name"})
            i += 1
        elif role == "discount":
            if groups:
                groups[-1].append(g)
            else:
                unassigned.append({"row_id": g["row"]["row_id"], "text": g["row"]["text"], "reason": "discount before any item"})
            i += 1
        else:
            i += 1
    items = [_build_item(k, grp, style, True, price_col, H) for k, grp in enumerate(groups)]
    meta = _metadata(infos, start)
    printed = [t.value for g in infos for grp, _, t in labelled_amounts(g) if grp in ("subtotal", "total") and t.value]
    warns += _checks([it for it in items if it["status"] == "item"], meta, style, printed)
    if not items:
        warns.append("no purchased items found")
    if unassigned:
        warns.append(f"{len(unassigned)} row(s) in the item zone could not be attached to an item")
    return _result(layout, "contextual", infos, items, meta, warns, (start, end), t0, style, unassigned)


def parse_baseline(layout: dict) -> dict:
    """Rule-based baseline: every row with a price pattern, a word of 3+ letters and no exclusion keyword
    (exact match) is one item; name = the words before the price; quantity only from 'N x price' / 'N @ price'
    in the same row. No sections, no multiline items, no OCR-tolerant number reading."""
    t0 = time.perf_counter()
    rows, style, infos = _prepare(layout, False)
    items = []
    for g in infos:
        if g["total"] is not None and g["has_name"] and not g["excluded_groups"] and "discount" not in g["hits"] \
                and g["total"].value is not None and g["total"].value > 0:
            items.append(_build_item(len(items), [g], style, False, None, None))
    return _result(layout, "baseline_rules", infos, items, None, [] if items else ["no purchased items found"],
                   None, t0, style, [])
