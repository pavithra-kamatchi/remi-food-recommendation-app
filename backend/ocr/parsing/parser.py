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
     item (name + amount), name only, amount only, other. A row excluded only by a word that also occurs inside
     product names (charges / metadata words: 'SVC', 'TABLE', 'ROUND') is restored as an item when the receipt's
     arithmetic shows it is a purchase line: the quantity line beside it explains its amount, or its amount is
     exactly what the items lack to reach the printed subtotal/total (_restore_by_quantity, _restore_by_items_sum).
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

from . import consistency as C
from . import food as F
from . import header as HD
from . import product as P
from .lexicon import (COLUMN_HEADER, DISCOUNT, EXCLUDE_GROUPS, FOOD, GENERIC_DESCRIPTION, NON_FOOD, QTY_LINE_WORDS,
                      SAVINGS_WORDS)
from .numeric import Reading, amount_readings, parse_weight_line
from .tokens import Token, number_style, row_tokens, within_one_edit

SCHEMA = "receipt-items/1"
WEIGHTS = {"has_total": 2.0, "has_name": 1.5, "total_aligned": 1.0, "has_code": 0.5, "tax_flag": 0.5,
           "qty_consistent": 1.0, "low_confidence": -1.0, "row_ambiguity": -0.5}
ITEM_THRESHOLD = WEIGHTS["has_total"] + WEIGHTS["has_name"]
LOW_CONFIDENCE = 0.4
# A name whose every word is corroborated (product.name_evidence) is not sent to review for a low box score unless
# the score is very low: the box score is shared with misread digits/sizes in the same box
CORROBORATED_MIN_CONF = 0.25
MAX_NAME_ROWS = 3
ALIGN_H = 2.5
WEIGHT_UNITS = {"lb", "kg", "g", "oz"}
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
    w = re.sub(r"\((S|ES)\)", r"\1", w)  # 'Item(s)', 'Qty(s)': a printed plural, not a misread 'l'
    return re.sub(r"[^A-Z]", "", w.translate(_KW_MAP))


def _match(word: str, vocab, fuzzy: bool) -> str | None:
    if word in vocab:
        return word
    return _fuzzy(word, frozenset(vocab)) if fuzzy else None


@lru_cache(maxsize=65536)
def _fuzzy(word: str, vocab: frozenset) -> str | None:
    """One OCR edit away from a keyword of 5+ letters. Inserting or dropping a letter is allowed only for keywords of
    7+ letters: for shorter ones it turns ordinary words into keywords ('GROUND' -> 'ROUND')."""
    if len(word) >= 5 and word not in _PROTECTED:
        for k in sorted(vocab):
            if len(k) >= 5 and (len(k) == len(word) or len(k) >= 7) and within_one_edit(word, k):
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


def _weight_line_qty(row: dict, toks: list[Token], style: str) -> dict | None:
    """A weighed-purchase line (numeric.parse_weight_line) as a quantity pattern that uses the whole row, except
    a trailing line total if one is printed."""
    wl = parse_weight_line(row)
    if wl is None:
        return None
    tot = None
    if wl["total_text"]:
        rd = amount_readings(wl["total_text"], style)
        money = [t for t in toks if t.kind == "MONEY"]
        tot = money[-1] if money else (Token(text=wl["total_text"], det=wl["total_det"], pos=len(toks), kind="MONEY",
                                             value=rd[0].value) if rd else None)
    up_rd = amount_readings(wl["price_text"], style)
    up = Token(text=wl["price_text"], det=wl["price_det"], pos=-1, kind="MONEY", value=up_rd[0].value if up_rd else None)
    w = wl["weight"]
    return {"value": w.value, "unit": wl["unit"], "pattern": "weight", "weak": False, "unit_price": up.value,
            "unit_price_token": up, "pos": {t.pos for t in toks if t is not tot}, "text": wl["text"],
            "detection_ids": wl["detection_ids"], "weight_line": wl, "total_token": tot}


def analyze_row(row: dict, style: str, *, contextual: bool = True) -> dict:
    toks = row_tokens(row, style, tolerant=contextual, infer_separator=contextual)
    allowed = ("weight", "at", "x", "column", "leading") if contextual else ("at", "x")
    qty = _weight_line_qty(row, toks, style) if contextual else None
    qty = qty or find_quantity(toks, style, allowed)
    used = qty["pos"] if qty else set()
    free = [t for t in toks if t.kind == "MONEY" and t.pos not in used]
    total = free[-1] if free else (qty.get("total_token") if qty else None)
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
    desc_toks = list(name_toks)  # before trailing numbers are trimmed from the name: '... PUNCH 64OZ' keeps its size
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
            "name_tokens": name_toks, "desc_tokens": desc_toks, "has_name": bool(name_words), "hits": hits, "role": role,
            "excluded_groups": excluded, "conf": confs,
            "total_right": _right_edge(row, total.det) if total is not None else None}


# --- keyword exclusions overridden by arithmetic -------------------------------------------------------------------

# Exclusion groups whose words also occur inside product names, through OCR misreads or legitimately ('PEANUT BUTTER
# SWC' read as 'SVC', 'TABLE SALT', 'ROUND STEAK'). Subtotal, total, tax and payment words are never overridden.
OVERRIDABLE_GROUPS = frozenset({"charges", "meta"})
# Metadata evidence that is not a word, and never part of a product line.
_NON_WORD_META = {"#", "phone/zip", "date"}


def _overridable(g: dict) -> bool:
    """Excluded only by name-like keywords, with name words of its own and a positive amount: a candidate purchase
    line that only arithmetic can restore."""
    meta = set(g["hits"].get("meta", []))
    return (g["role"] == "excluded" and bool(g["excluded_groups"]) and set(g["excluded_groups"]) <= OVERRIDABLE_GROUPS
            and not meta & _NON_WORD_META and "discount" not in g["hits"] and g["has_name"] and g["qty"] is None
            and g["total"] is not None and g["total"].value is not None and g["total"].value > 0)


def _restored(g: dict, how: str) -> dict:
    return {**g, "role": "item", "restored_by": how}


def _restore_by_quantity(infos: list[dict], style: str) -> list[dict]:
    """Spatial + arithmetic: an overridable row directly beside (in reading order) a quantity line that has no total
    of its own, where quantity x unit price = the row's amount, is that quantity's purchase line."""
    out = list(infos)
    for i, g in enumerate(infos):
        if not _overridable(g):
            continue
        for j in (i + 1, i - 1):
            q = infos[j] if 0 <= j < len(infos) else None
            if q is not None and q["role"] == "quantity" and q["qty"] and q["total"] is None \
                    and _explains(q["qty"], [g], style):
                out[i] = _restored(g, "quantity_arithmetic")
                break
    return out


def _restore_by_items_sum(infos: list[dict], res: dict, start: int, end: int, price_col, H, style: str) -> list[dict] | None:
    """Arithmetic + spatial: when the items fall short of the printed subtotal/total by exactly the amount of ONE
    overridable row inside the item zone (or the row just above it), in the price column, restore that row. None when
    no single row explains the gap."""
    check = next((c for c in (res.get("consistency") or {}).get("checks", []) if c["check"] == "items_sum"), None)
    if check is None or check["status"] != "inconsistent" or check["residual"] >= 0:
        return None
    gap, tol = -check["residual"], C.tolerance(style)
    cands = []
    for i in range(max(start - 1, 0), end):
        g = infos[i]
        if not _overridable(g):
            continue
        if price_col is not None and H and (g["total_right"] is None or abs(g["total_right"] - price_col) > H):
            continue
        if any(abs(v - gap) <= tol for v in _token_readings(g["total"], style)):
            cands.append(i)
    if len(cands) != 1:
        return None
    out = list(infos)
    out[cands[0]] = _restored(infos[cands[0]], "items_sum")
    return out


# --- items ---------------------------------------------------------------------------------------------------------

def discount_semantics(g: dict, after_total: bool = False) -> dict:
    """What a discount/savings line means for the arithmetic, from the evidence printed on it. 'fixed' cues decide;
    savings wording alone ('YOU SAVED 1.50') leaves the decision to the receipt arithmetic (consistency.py)."""
    words = set(g["hits"].get("discount", []))
    minus = g["total"] is not None and g["total"].value is not None and g["total"].value < 0
    if after_total:
        return {"semantics": "informational", "flexible": False, "decided_by": "position",
                "cues": ["printed after the total or payment: it cannot change the amount paid"]}
    if minus:
        return {"semantics": "adjustment", "flexible": False, "decided_by": "sign", "cues": ["printed with a minus sign"]}
    if words - SAVINGS_WORDS:
        return {"semantics": "adjustment", "flexible": False, "decided_by": "wording",
                "cues": [f"transaction wording: {', '.join(sorted(words - SAVINGS_WORDS))}"]}
    return {"semantics": "informational", "flexible": True, "decided_by": None,
            "cues": ["savings wording without a minus sign: may report reductions already in the prices"]}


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
                    "kind": "weight" if q["unit"] in WEIGHT_UNITS else "count", "detection_ids": q["detection_ids"]}
        wl = q.get("weight_line")
        if wl:  # purchased weight from a weighed-purchase line: never the package size printed in the name
            quantity.update(weight_text=wl["weight_text"], net_indicator=wl["net_indicator"],
                            corrections=[o for o in wl["weight"].ops + wl["unit_ops"] if o != "separator spacing"])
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
    item_flags += [f"restored_by_{g['restored_by']}" for g in group if g.get("restored_by")]
    desc_rows = [g for g in name_rows if g.get("desc_tokens")]
    description = " ".join(t.text for g in desc_rows for t in g["desc_tokens"]).strip() or name
    desc_det = next((t.det for g in desc_rows for t in g["desc_tokens"]), None)
    package, size_rejected = P.package_size(description, desc_det)
    if not quantity["observed"]:
        inventory = {"value": 1, "unit": "each", "assumed": True, "basis": "assumed_one_package",
                     **({"package_size": {k: package[k] for k in ("value", "unit", "text")}} if package else {})}
    elif quantity["unit"] in WEIGHT_UNITS:
        inventory = {"value": quantity["value"], "unit": quantity["unit"], "assumed": False, "basis": "purchased_weight"}
    else:
        inventory = {"value": quantity["value"], "unit": quantity["unit"], "assumed": False, "basis": "purchased_count",
                     **({"package_size": {k: package[k] for k in ("value", "unit", "text")}} if package else {})}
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
                  "text": g["row"]["text"], "row_id": g["row"]["row_id"], **discount_semantics(g)}
                 for g in group if g["role"] == "discount"]
    food = F.classify(name, weight_unit=weight_unit)
    up_tok = q.get("unit_price_token") if q else None
    up_field = _field("unit_price", up_tok, style)
    if not up_field.ok and q and q.get("unit_price") is not None:  # '2x4000': the price is part of the quantity token
        up_field = C.Field("unit_price", None, style, readings=[Reading(q["unit_price"], f"{q['unit_price']:g}")])
    numeric = {"q": quantity["value"] if quantity["observed"] and up_field.ok else None,
               "up": up_field, "total": _field("line_total", total, style),
               "attachment": next((g.get("qty_attachment") for g in group if g.get("qty_attachment")), None),
               "price_conf": next((d.get("confidence") for d in dets if total is not None and d["id"] == total.det), None),
               "name_conf": [d["confidence"] for g in name_rows for d in g["row"]["detections"]
                             if d.get("confidence") is not None and d["id"] in {t.det for t in g["name_tokens"]}],
               "name_words": [(t.text, t.det) for g in name_rows for t in g["name_tokens"] if t.kind == "WORD"],
               # description tokens that are not words (numbers, sizes): the box score covers them too
               "desc_other": [t.text for g in desc_rows for t in g["desc_tokens"] if t.kind != "WORD"],
               "package": package,
               "rows_text": " ".join(g["row"]["text"] for g in name_rows)}
    return {
        "item_id": f"i{k}", "status": status, "score": round(score, 2), "features": feats,
        "name_raw": name, "description_raw": description,
        "text_raw": " | ".join(r["text"] for r in rows), "code": ({"text": code.text, "value": code.norm, "detection_id": code.det,
                                    **({"ocr_corrected": True} if code.corrected else {})} if code else None),
        "quantity": quantity, "inventory_quantity": inventory, "package_size": package,
        **({"package_size_rejected": size_rejected} if size_rejected else {}),
        "unit_price": unit_price, "line_total": _money_out(total), "tax_flag": " ".join(flags_tax) or None,
        "discounts": discounts, "food": food,
        "source": {"row_ids": [r["row_id"] for r in rows], "detection_ids": [d["id"] for d in dets],
                   "passes": sorted({d.get("source", "pass1") for d in dets})},
        "ocr_confidence": {"mean": mean_conf, "min": min(confs) if confs else None},
        "flags": sorted(set(item_flags) | set(row_flags)),
        "review_required": bool(reasons), "review_reasons": reasons, "_n": numeric,
    }


def _field(key: str, t: Token | None, style: str) -> C.Field:
    """A numeric field whose reading 0 is the Phase 9 value of the token, followed by numeric.py's alternatives."""
    if t is None or t.value is None:
        return C.Field(key, None, style)
    alts = amount_readings(t.text, style)
    ops = tuple(["lookalike letter->digit"] if t.corrected else []) + tuple(["separator inferred"] if t.inferred else [])
    base = next((r for r in alts if abs(r.value - t.value) < 1e-9), None) or Reading(t.value, t.text, ops, "as_read")
    readings = [base] + [r for r in alts if abs(r.value - t.value) >= 1e-9]
    return C.Field(key, t.text, style, det=t.det, readings=readings)


def _price_column(infos) -> float | None:
    xs = [g["total_right"] for g in infos if g["role"] in ("item", "amount", "quantity") and g["total_right"] is not None]
    return median(xs) if xs else None


def _token_readings(t: Token | None, style: str) -> list[float]:
    """Phase 9 value of an amount token plus the alternative readings numeric.py offers for its text."""
    if t is None or t.value is None:
        return []
    return [t.value] + [r.value for r in amount_readings(t.text, style) if r.kind != "digit"]


def _explains(q: dict, g: list[dict], style: str) -> bool:
    """Does quantity line q explain the line total of group g (quantity x unit price = total, for any readings)?"""
    t = next((x["total"] for x in reversed(g) if x["total"] is not None), None)
    ups = _token_readings(q.get("unit_price_token"), style) or ([q["unit_price"]] if q.get("unit_price") is not None else [])
    tots = _token_readings(t, style)
    return any(abs(q["value"] * a - b) <= C.tolerance(style) or _close(q["value"] * a, b, style) for a in ups for b in tots)


def _layout_direction(zone, style) -> str | None:
    """Where this receipt prints a product's quantity/weight line: below its name ('prev') or above it ('next').
    Learned from the lines whose arithmetic identifies their product; None without a clear majority of 2+."""
    votes = {"prev": 0, "next": 0}
    for i, g in enumerate(zone):
        if g["role"] != "quantity" or g["total"] is not None or not g["qty"]:
            continue
        if i > 0 and zone[i - 1]["total"] is not None and zone[i - 1]["role"] in ("item", "amount") \
                and _explains(g["qty"], [zone[i - 1]], style):
            votes["prev"] += 1
        if i + 1 < len(zone) and zone[i + 1]["role"] == "item" and _explains(g["qty"], [zone[i + 1]], style):
            votes["next"] += 1
    best = max(votes, key=votes.get)
    return best if votes[best] >= 2 and votes[best] > 2 * votes[min(votes, key=votes.get)] else None


def _attach_quantity(groups, qinfo, prev_i, next_info, style, direction=None):
    """A quantity line without its own total: give it to the item whose total it explains; failing that, to the
    side where this receipt's other quantity lines belong; failing that, to the item above (flagged)."""
    q = qinfo["qty"]
    prev_g = groups[prev_i] if prev_i is not None else None
    if prev_g is not None and _explains(q, prev_g, style):
        return "prev", "verified"
    if next_info is not None and next_info["role"] == "item" and _explains(q, [next_info], style):
        return "next", "verified"
    if direction == "next" and next_info is not None and next_info["role"] == "item":
        return "next", "layout_pattern"
    if direction == "prev" and prev_g is not None:
        return "prev", "layout_pattern"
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


def _metadata(infos, start, layout_rows) -> dict:
    meta = {}
    store = HD.store_name(infos, layout_rows, start, PHONE, US_ZIP, DATE_RES, _kw_word)
    if store:
        meta["store_name"] = store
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
        return {**_money_out(t), "row_id": g["row"]["row_id"], "row_text": g["row"]["text"], **extra, "_tok": t}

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


def _checks(items, meta) -> list[str]:
    """Item count against a printed 'items sold' line (the money relations are in consistency.py)."""
    warns = []
    if "items_sold" in meta and items:
        n_units = sum(i["inventory_quantity"]["value"] if i["inventory_quantity"]["unit"] == "each" else 1 for i in items)
        if meta["items_sold"]["value"] not in (len(items), n_units):
            warns.append(f"the receipt says {meta['items_sold']['value']:g} items sold; {len(items)} items were found")
    return warns


def _summary_adjustments(infos, end, style, meta) -> list[C.Field]:
    """Amounts below the item zone that may change the subtotal: discounts / loyalty / coupons (negative) and
    charges. Each discount carries its semantics (discount_semantics): a savings line printed after the total or the
    payment is informational and never enters the arithmetic."""
    out = []
    idx = {g["row"]["row_id"]: i for i, g in enumerate(infos)}
    t_idx = idx.get((meta.get("total") or {}).get("row_id"))
    p_idx = next((i for i in range(end, len(infos)) if "payment" in infos[i]["hits"]), None)
    for i, g in enumerate(infos[end:], start=end):
        if "payment" in g["hits"]:
            continue
        lab = labelled_amounts(g)
        for grp, _, t in lab:
            if grp == "charges":
                out.append(_field("charge", t, style))
        if lab or g["total"] is None or g["total"].value is None:
            continue
        if g["total"].value < 0 or "discount" in g["hits"]:
            f = _field("adjustment", g["total"], style)
            if f.ok and "discount" in g["hits"]:
                f.readings = [Reading(-abs(r.value), r.text, r.ops, r.kind) for r in f.readings]
            after = (t_idx is not None and i > t_idx) or (p_idx is not None and i > p_idx)
            sem = discount_semantics(g, after_total=after)
            f.semantics, f.flexible, f.decided_by, f.cues = sem["semantics"], sem["flexible"], sem["decided_by"], sem["cues"]
            f.row_id = g["row"]["row_id"]
            out.append(f)
    return out


def _generic(name: str) -> bool:
    words = [w for w in re.findall(r"[A-Za-z]{3,}", name)]
    return bool(words) and all(_kw_word(w) in GENERIC_DESCRIPTION for w in words)


def _level(x: float | None) -> str | None:
    return None if x is None else "high" if x >= 0.7 else "medium" if x >= LOW_CONFIDENCE else "low"


def _finalize(it: dict, report: dict, style: str, vocab=None) -> None:
    """Write the resolved numbers back, then derive status, review reasons and field-level confidence."""
    n = it.pop("_n")
    tot, up = n["total"], n["up"]
    it["line_total"] = tot.out() if tot.ok else None
    if up.ok:
        it["unit_price"] = {**up.out(), "per": it["unit_price"]["per"] if it["unit_price"] else it["quantity"]["unit"]}
    chk = next((c for c in report["checks"] if c.get("item_id") == it["item_id"]), None)
    feats = it["features"]
    feats["qty_consistent"] = bool(chk and chk["status"] == "consistent")
    it["score"] = round(sum(WEIGHTS[f] for f, on in feats.items() if on), 2)
    if it["status"] == "item" or it["score"] >= ITEM_THRESHOLD:
        ok = feats["has_total"] and feats["has_name"] and it["score"] >= ITEM_THRESHOLD and tot.ok and tot.value != 0
        it["status"] = "item" if ok else "uncertain"
    flags = set(it["flags"]) - {"quantity_price_total_mismatch", "quantity_attachment_unverified"}
    sum_bad = any(c["check"] == "items_sum" and c["status"] == "inconsistent" for c in report["checks"])
    generic = _generic(it["name_raw"])
    name_conf = sum(n["name_conf"]) / len(n["name_conf"]) if n["name_conf"] else None
    ne = P.name_evidence(n["name_words"], name_conf, n["rows_text"], vocab if vocab is not None else P.receipt_words([]))
    it["name_evidence"] = ne
    # a low box score is explained away only when every word is corroborated AND every other token in the
    # description is part of a package size read as printed ('WHOLE MILK 18 GAL': the '18' is unexplained)
    pk = n["package"]
    other_ok = all(pk is not None and pk["status"] == "observed" and t in pk["text"] for t in n["desc_other"])
    corroborated = ne["corroborated"] and other_ok and name_conf is not None and name_conf >= CORROBORATED_MIN_CONF
    for d in it["discounts"]:
        d.pop("flexible", None)
    q = it["quantity"]
    reasons = []
    if it["status"] == "uncertain":
        reasons.append("uncertain_item")
    if not tot.ok:
        reasons.append("no_price_found")
    elif tot.value == 0:
        reasons.append("zero_price")
    if len(re.sub(r"[^A-Za-z]", "", it["name_raw"])) < 3:
        reasons.append("no_readable_name")
    elif generic:
        reasons.append("generic_description")
    if ne["possible_misreads"]:
        reasons.append("name_possible_misread")
    if name_conf is not None and name_conf < LOW_CONFIDENCE and not corroborated:
        reasons.append("name_low_ocr_confidence")
    if tot.ok and not tot.verified_by and n["price_conf"] is not None and n["price_conf"] < LOW_CONFIDENCE:
        reasons.append("price_low_ocr_confidence")
    if feats["row_ambiguity"]:
        reasons.append("ambiguous_row_geometry")
    if tot.ok and (tot.ambiguous or up.ambiguous):
        reasons.append("price_ambiguous")
    if tot.ok and tot.adopted_digit:
        reasons.append("price_corrected_by_arithmetic")
    elif any(f.ok and f.out()["provenance"] == "corrected" and not f.verified_by and not f.ambiguous for f in (tot, up)):
        reasons.append("price_corrected_unverified")
    if chk and chk["status"] == "inconsistent":
        reasons.append("quantity_price_total_mismatch")
        flags.add("quantity_price_total_mismatch")
    if n["attachment"] == "unverified":
        reasons.append("quantity_attachment_unverified")
        flags.add("quantity_attachment_unverified")
    elif n["attachment"] == "layout_pattern":
        flags.add("quantity_attachment_by_layout_pattern")
    unconfirmed = sum_bad and tot.ok and not tot.verified_by
    if unconfirmed:  # the receipt carries the review flag; the item only if the gap points at it
        flags.add("receipt_totals_inconsistent")
        if it["item_id"] in report.get("suspects", {}):
            reasons.append("explains_receipt_mismatch")
            it.setdefault("warnings", []).append(report["suspects"][it["item_id"]])
    it["flags"] = sorted(flags)
    it["review_reasons"] = reasons
    it["review_required"] = bool(reasons)
    if generic:
        it["food"] = {"class": "unknown", "evidence": ["generic description: product not identified"]}
    price = ("missing" if not tot.ok else "ambiguous" if (tot.ambiguous or up.ambiguous) else
             "verified" if tot.verified_by else "unconfirmed" if unconfirmed else
             "corrected" if tot.out()["provenance"] == "corrected" else "observed")
    quantity = ("assumed" if not q["observed"] else "verified" if feats["qty_consistent"] else
                "weak" if q.get("weak_evidence") or n["attachment"] == "unverified" else "observed")
    it["confidence"] = {
        "purchase_line": "low" if it["status"] == "uncertain" else "high" if (it["score"] >= 4.5 or price == "verified") else "medium",
        "product": "unreadable" if "no_readable_name" in reasons else "generic" if generic else "named",
        "name": "low" if ne["possible_misreads"] else "high" if corroborated else _level(name_conf),
        "quantity": quantity,
        "price": price,
    }


def _receipt_review(items, report) -> list[str]:
    reasons = [f"{c['check']}_inconsistent" for c in report["checks"]
               if c["check"] != "quantity_x_unit_price" and c["status"] == "inconsistent"]
    if report.get("ambiguous_fields"):
        reasons.append("ambiguous_amounts")
    if report.get("discounts_undetermined"):
        reasons.append("discount_semantics_undetermined")
    if items and sum(i["review_required"] for i in items) > len(items) / 2:
        reasons.append("most_items_need_review")
    return reasons


def _check_warnings(report, style) -> list[str]:
    fmt = (lambda v: f"{v:,.0f}") if style == "grouped" else (lambda v: f"{v:.2f}")  # noqa: E731
    out = []
    for c in report["checks"]:
        if c["status"] != "inconsistent":
            continue
        if c["check"] == "items_sum":
            out.append(f"item prices add up to {fmt(c['observed'])}, the receipt's {c['reference']} says "
                       f"{fmt(c['expected'])}: items may be missing, extra or misread")
        elif c["check"] == "subtotal_adjustments_total":
            out.append(f"subtotal and adjustments give {', '.join(fmt(v) for v in c['observed'])}, the total says "
                       f"{fmt(c['expected'])}")
        elif c["check"] == "payment_minus_change":
            out.append(f"payment minus change is {fmt(c['observed'])}, the total says {fmt(c['expected'])}")
        elif c["check"] == "quantity_x_unit_price":
            out.append(f"{c['item_id']}: quantity x unit price is {fmt(c['expected'])}, the line total says "
                       f"{fmt(c['observed'])}")
    return out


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
                     "section": sec, "item_id": roles.get(r["row_id"]), "keywords": g["hits"] or None,
                     **({"restored_by": g["restored_by"]} if g.get("restored_by") else {})})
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
            "consistency": None, "review_required": not items, "review_reasons": [] if items else ["no_items_found"],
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
    infos = _restore_by_quantity(infos, style)
    res, (start, end, price_col, H) = _assemble(layout, rows, style, infos, t0)
    restored = _restore_by_items_sum(infos, res, start, end, price_col, H, style)
    if restored is not None:
        retry, _ = _assemble(layout, rows, style, restored, t0)
        check = next((c for c in retry["consistency"]["checks"] if c["check"] == "items_sum"), None)
        if check is not None and check["status"] == "consistent":  # kept only if it closes the receipt's arithmetic
            res = retry
    res["seconds"] = time.perf_counter() - t0
    return res


def _assemble(layout, rows, style, infos, t0):
    """Zone, item assembly, metadata and consistency for already analysed rows. Returns the result and the
    (zone start, zone end, price column, text height) it used."""
    start, end, warns = _zone(infos)
    zone = infos[start:end]
    H = layout.get("median_text_height")
    price_col = _price_column(zone)
    direction = _layout_direction(zone, style)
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
                                              zone[i + 1] if i + 1 < len(zone) else None, style, direction)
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
    meta = _metadata(infos, start, rows)
    mfields = {k: _field(k, v.pop("_tok"), style) for k, v in meta.items() if isinstance(v, dict) and "_tok" in v}
    adjustments = _summary_adjustments(infos, end, style, meta)
    report = C.resolve(items, mfields, adjustments, style)
    for k, fobj in mfields.items():
        meta[k].update(fobj.out())
    info = [a for a in adjustments if a.ok and a.semantics == "informational" and a.decided_by != "undetermined"]
    if info:  # a savings summary ('YOU SAVED'): reported, never subtracted
        a = info[0].out()
        meta["savings_reported"] = {"value": abs(a["value"]), "text": a["text"], "row_id": a["row_id"],
                                    "detection_id": a["detection_id"], "semantics": "informational",
                                    "decided_by": a["decided_by"], "cues": a["cues"]}
    vocab = P.receipt_words([r["text"] for r in rows])
    for it in items:
        _finalize(it, report, style, vocab)
    report["adjustments"] = [a.out() for a in adjustments if a.ok]
    warns += _check_warnings(report, style)
    warns += _checks([it for it in items if it["status"] == "item"], meta)
    if not items:
        warns.append("no purchased items found")
    if unassigned:
        warns.append(f"{len(unassigned)} row(s) in the item zone could not be attached to an item")
    res = _result(layout, "contextual", infos, items, meta, warns, (start, end), t0, style, unassigned)
    reasons = _receipt_review(items, report) + ([] if items else ["no_items_found"])
    res.update(consistency=report, review_required=bool(reasons), review_reasons=reasons)
    res["num_review"] = sum(i["review_required"] for i in items)
    res["seconds"] = time.perf_counter() - t0
    return res, (start, end, price_col, H)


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
    for it in items:
        it.pop("_n", None)
    return _result(layout, "baseline_rules", infos, items, None, [] if items else ["no purchased items found"],
                   None, t0, style, [])
