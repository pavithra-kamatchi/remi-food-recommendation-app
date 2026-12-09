"""Merchant (store) name from the receipt header, by scored evidence rather than position alone.

No retailer names are built in. Header lines above the item zone, including rows the reconstruction marked
ambiguous (a large logo is usually one tall box), are candidates. A line is ruled out, with the reason recorded,
when it is a phone number / postcode / date, a web address, a street address (house number + street word, or the
line just above a city/postcode line), transaction identifiers ('ST# 12 OP# 3 REG 4 TRANS 567'), or carries
payment / summary / transaction keywords. The others are scored:

  company suffix (SDN BHD, INC, LTD ...)  decisive, as in Phase 9: the first such line wins
  merchant identifier 'NAME #123' / 'NAME STORE 123'   +2  (the number is reported as store_number, not as name)
  the name recurs elsewhere on the receipt (store brand items, web address, loyalty card)   +0.5 per line, max 2
  another candidate (e.g. the logo) reads the same name, or contains it   +1
  larger print than the median text   +1.5
  among the first three header lines   +0.5

The chosen line's OCR text is kept in `text`; `value` is the name without the store number or stray punctuation.
Every candidate considered is listed with its score or the reason it was excluded.
"""

from __future__ import annotations

import re
from statistics import median

from .lexicon import COMPANY_SUFFIX, STREET_WORDS

MAX_HEADER_ROWS = 12
_IDENT = re.compile(r"^(?P<name>.*?[A-Za-z]{2,}.*?)\s*(?:#|\bNO\.?\s*|\bSTORE\s+)\s*(?P<num>\d{1,6})\s*$", re.I)
_ID_PAIRS = re.compile(r"\b[A-Z]{1,5}\s*[#=:\-]?\s*\d{2,}\b", re.I)
_WEB = re.compile(r"\bwww\b|\.\s?com\b|https?:|@\w+\.", re.I)
_HOUSE = re.compile(r"^\s*\d{1,6}[A-Z]?\s+\S")
_CITY = re.compile(r"\b[A-Z]{2}\s+\d{5}(?:-\d{4})?\b|\b\d{5}\s+[A-Z]", re.I)


def _height(row: dict) -> float:
    hs = [max(p[1] for p in d["polygon"]) - min(p[1] for p in d["polygon"]) for d in row["detections"]]
    return median(hs) if hs else 0.0


def _clean(text: str) -> str:
    """Stray punctuation around a name ('Grocer)' from a logo); balanced brackets ('(1234-X)') are kept."""
    v = text.strip(" .,;:_|*~-=")
    while v and v[-1] in ")]}" and v.count(v[-1]) > v.count({")": "(", "]": "[", "}": "{"}[v[-1]]):
        v = v[:-1].rstrip(" .,;:_|*~-=")
    while v and v[0] in "([{" and v.count(v[0]) > v.count({"(": ")", "[": "]", "{": "}"}[v[0]]):
        v = v[1:].lstrip(" .,;:_|*~-=")
    return v


def _key(text: str) -> str:
    return re.sub(r"[^A-Z]", "", text.upper())


def _exclusion(text: str, info: dict | None, next_text: str, phone, zip_re, dates) -> str | None:
    if phone.search(text) or zip_re.search(text) or _CITY.search(text):
        return "phone number or postcode"
    if any(rx.search(text) for rx in dates):
        return "date"
    if _WEB.search(text):
        return "web address"
    if len(_ID_PAIRS.findall(text)) >= 2:
        return "transaction identifiers"
    words = [re.sub(r"[^A-Z]", "", w.upper()) for w in text.split()]
    if _HOUSE.match(text) and (any(w in STREET_WORDS for w in words[1:]) or _CITY.search(next_text) or zip_re.search(next_text)):
        return "street address"
    if info is not None:
        groups = {g for g, kws in info["hits"].items() if not (g == "meta" and set(kws) <= {"#"})}
        if groups:
            return "keywords: " + ", ".join(sorted(groups))
    letters = sum(c.isalpha() for c in text)
    if letters < 3 or letters / max(1, len(text.replace(" ", ""))) < 0.5:
        return "too few letters"
    return None


def store_name(infos: list[dict], layout_rows: list[dict], start: int, phone, zip_re, dates, kw_word) -> dict | None:
    """The store-name field (module docstring), or None when no header line qualifies."""
    by_id = {g["row"]["row_id"]: g for g in infos}
    zone_order = infos[start]["row"]["reading_order"] if start < len(infos) else None
    head = [r for r in layout_rows if r["kind"] in ("row", "ambiguous")
            and (zone_order is None or r["reading_order"] < zone_order)]
    if zone_order is None:  # no item zone found: the first lines only
        head = head[:6]
    if not head:
        return None
    for r in head:  # Phase 9 rule, unchanged: a line with a company suffix is the registered name
        if r["kind"] == "row" and any(kw_word(w) in COMPANY_SUFFIX for w in r["text"].split()):
            return {"text": r["text"], "value": _clean(r["text"]), "row_id": r["row_id"], "evidence": ["company suffix"],
                    "confidence": "high", "candidates": []}
    head = head[:MAX_HEADER_ROWS]
    all_text = [r["text"] for r in layout_rows]
    hmed = median([_height(r) for r in layout_rows if r["kind"] == "row"] or [0.0]) or 1.0
    cands = []
    for k, r in enumerate(head):
        nxt = head[k + 1]["text"] if k + 1 < len(head) else ""
        why = _exclusion(r["text"], by_id.get(r["row_id"]), nxt, phone, zip_re, dates)
        m = _IDENT.match(r["text"])
        value = _clean(m.group("name") if m else r["text"])
        c = {"text": r["text"], "value": value, "row_id": r["row_id"], "score": 0.0, "evidence": [],
             "excluded": why, "logo": r["kind"] == "ambiguous"}
        if why is None and len(_key(value)) >= 3:
            if m:
                c["score"] += 2
                c["evidence"].append("merchant identifier (name followed by a store number)")
                c["store_number"] = m.group("num")
            main = max(re.findall(r"[A-Za-z]{4,}", value) or [""], key=len).upper()
            if main:
                n = sum(main in t.upper().replace(" ", "") for i, t in enumerate(all_text) if layout_rows[i]["row_id"] != r["row_id"])
                if n:
                    c["score"] += min(2.0, 0.5 * n)
                    c["evidence"].append(f"name recurs in {n} other line(s) of the receipt")
            if _height(r) >= 1.3 * hmed:
                c["score"] += 1.5
                c["evidence"].append("larger print than the receipt text")
            if k < 3:
                c["score"] += 0.5
                c["evidence"].append("at the top of the receipt")
        elif why is None:
            c["excluded"] = "too few letters"
        cands.append(c)
    ok = [c for c in cands if c["excluded"] is None]
    for c in ok:
        a = _key(c["value"])
        same = [o for o in ok if o is not c and min(len(a), len(_key(o["value"]))) >= 4
                and (a in _key(o["value"]) or _key(o["value"]) in a)]
        if same:
            c["score"] += 1
            c["evidence"].append("another header line reads the same name" + (" (logo)" if any(o["logo"] for o in same) else ""))
    if not ok:
        return None
    best = max(ok, key=lambda c: (c["score"], -head.index(next(r for r in head if r["row_id"] == c["row_id"]))))
    conf ="high" if best["score"] >= 3 else "medium" if best["score"] >= 1.5 else "low"
    out = {"text": best["text"], "value": best["value"], "row_id": best["row_id"], "evidence": best["evidence"],
           "confidence": conf,
           "candidates": [{"text": c["text"], **({"excluded": c["excluded"]} if c["excluded"] else {"score": c["score"]})}
                          for c in cands if c is not best]}
    if "store_number" in best:
        out["store_number"] = best["store_number"]
    return out
