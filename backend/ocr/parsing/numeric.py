"""Context-aware interpretation of amounts and weights read by OCR (Phase 10).

OCR text is never overwritten. For one printed amount this module lists the plausible *readings*: values, each with
the operations that produced it from the OCR text (`ops`). Which reading is used is decided later, from receipt
context (consistency.py), and recorded with its evidence.

Confusions are context-specific and deliberately narrow:

  currency_prefix    a printed '$' read as a leading '5', '6', '8', '9' or 'S'. Only the FIRST character of an amount,
                     only when what remains is still a well-formed amount ('51.45' -> 1.45; never '5.99' -> .99), and
                     only as an alternative: whether a receipt prints a currency sign that OCR turns into a digit is
                     decided per receipt (prefix_evidence + arithmetic), never per amount and never by default.
  lookalike          letters inside a number (O/o/D/Q/U -> 0, I/l/|/i/! -> 1, B -> 8, Z -> 2; g/q -> 9 after the
                     separator), as tokens.py already does.
  separator          spaces around a separator ('56. 40'), a lost decimal point ('835 10'), a decimal comma in a weight
                     ('1,250kg').
  unit               corrupted weight units: k9/kq/k4 -> kg, 1b/Ib/|b -> lb, 0z -> oz.
  digit              single-digit substitutions between shapes OCR confuses (6/8, 3/8, 5/6, 0/8, 8/9, 1/7). These are
                     NEVER used on their own: only as candidates that receipt arithmetic must confirm.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from math import comb

from .tokens import _digits_view, _num

PREFIX_LOOKALIKES = "5689Ss"     # observed misreadings of a printed '$' (docs/numeric.md, manual receipt: 5, 6, 8, 9, S)
LITERAL_CURRENCY = re.compile(r"^(RM|Rp\.?|IDR|USD|US\$|\$|€|£)\s*", re.I)
DIGIT_CONFUSIONS = {"0": "68", "1": "7", "3": "8", "5": "6", "6": "58", "7": "1", "8": "6390", "9": "8"}
NATURAL_LOOKALIKE_LEAD = 0.30   # generous upper bound on the share of real prices starting with 5, 6, 8 or 9
                                # (Benford's law gives 0.24 for leading digits 5, 6, 8, 9)

WEIGHT_UNIT = {"kg": "kg", "k9": "kg", "kq": "kg", "k4": "kg", "kgs": "kg", "lb": "lb", "lbs": "lb", "1b": "lb",
               "ib": "lb", "|b": "lb", "oz": "oz", "0z": "oz", "g": "g", "gr": "g"}
PLAUSIBLE_WEIGHT = {"kg": 25.0, "lb": 50.0, "oz": 400.0, "g": 25000.0}  # one purchased produce/meat line


@dataclass(frozen=True)
class Reading:
    value: float
    text: str                 # the amount as interpreted, e.g. '1.45'
    ops: tuple = ()           # how it differs from the OCR text, e.g. ('currency_prefix 5->$',)
    kind: str = "as_read"     # as_read | currency_prefix | lookalike | digit

    def to_dict(self) -> dict:
        return {"value": self.value, "text": self.text, "ops": list(self.ops), "kind": self.kind}


def _value(core: str, style: str) -> tuple[float, tuple] | None:
    """Value of an amount string (no sign, no currency) with OCR look-alikes, or None if it is not an amount."""
    ops = []
    s = core
    s2 = re.sub(r"\s*([.,])\s*", r"\1", s)
    if s2 != s:
        ops.append("separator spacing")
        s = s2
    m = re.fullmatch(r"([0-9OoIl]{1,4}) (\d{2})", s)
    if m and style == "decimal":  # '835 10': a lost decimal point
        s = f"{m.group(1)}.{m.group(2)}"
        ops.append("separator inferred")
    m = re.fullmatch(r"(.*[.,])([0-9gqOo]{2})", s)
    if m and re.search(r"[gq]", m.group(2)):  # '$12.g9': g/q read for 9 after the separator
        s = m.group(1) + re.sub(r"[gq]", "9", m.group(2))
        ops.append("lookalike g->9")
    dv = _digits_view(s)
    if not dv:
        return None
    digits, corrected = dv
    if corrected:
        ops.append("lookalike letter->digit")
    kind, v = _num(digits, style)
    if kind not in ("MONEY", "NUM", "INT") or v is None:
        return None
    return v, tuple(ops)


def amount_readings(text: str, style: str) -> list[Reading]:
    """Plausible readings of one printed amount, the Phase 9 reading first. Empty if no reading is an amount."""
    s = text.strip()
    neg = s.startswith("-") or s.endswith("-")
    s = s.strip("-").strip()
    lit = LITERAL_CURRENCY.match(s)
    if lit:
        s = s[lit.end():]
    out: list[Reading] = []
    sign = -1 if neg else 1

    def add(core, extra_ops, kind):
        r = _value(core, style)
        if r is not None:
            v, ops = r
            out.append(Reading(round(sign * v, 4), core, tuple(extra_ops) + ops, kind))

    if lit:
        add(s, (), "as_read")
        return out
    if s[:1] in ("S", "s") and len(s) > 1 and (s[1].isdigit() or s[1] in "Oo"):
        add(s[1:], ("currency_prefix S->$",), "currency_prefix")   # Phase 9 reading: S is not a digit
        if style == "decimal":
            add("5" + s[1:], ("lookalike S->5",), "lookalike")
        return out
    add(s, (), "as_read")
    rest = s[1:].lstrip()
    if style == "decimal" and s[:1] in PREFIX_LOOKALIKES and re.match(r"^[0-9OoIl]", rest):
        # what remains must still have an integer part: '51.45' -> '1.45', never '5.99' -> '.99'
        add(rest, (f"currency_prefix {s[0]}->$",), "currency_prefix")
    return [r for i, r in enumerate(out) if all(abs(r.value - o.value) > 1e-9 for o in out[:i])]


def has_prefix_alternative(readings: list[Reading]) -> bool:
    return any(r.kind == "currency_prefix" for r in readings) and any(r.kind != "currency_prefix" for r in readings)


def digit_variants(r: Reading) -> list[Reading]:
    """Single-digit confusions of a reading. Candidates for arithmetic to confirm, never used on their own."""
    out = []
    t = f"{abs(r.value):.2f}"
    for i, c in enumerate(t):
        for alt in DIGIT_CONFUSIONS.get(c, ""):
            s = t[:i] + alt + t[i + 1:]
            v = float(s) * (-1 if r.value < 0 else 1)
            out.append(Reading(v, s, r.ops + (f"digit {c}->{alt}",), "digit"))
    return out


def prefix_evidence(texts: list[str], style: str) -> dict:
    """Does this receipt print a currency sign that OCR reads as a leading digit?

    Counts the amounts (in price positions) that start with a '$' look-alike and would still be an amount without
    it, and tests that count against the share expected from real prices (binomial tail, p0 = 0.30). Amounts that
    OCR read with a literal currency sign show that the receipt prints one."""
    considered = literal = lead = 0
    for t in texts:
        s = t.strip().strip("-").strip()
        if not s:
            continue
        if LITERAL_CURRENCY.match(s):
            literal += 1
            continue
        considered += 1
        rd = amount_readings(t, style)
        if any(r.kind == "currency_prefix" for r in rd):
            lead += 1
    n, k, p0 = considered, lead, NATURAL_LOOKALIKE_LEAD
    tail = sum(comb(n, i) * p0 ** i * (1 - p0) ** (n - i) for i in range(k, n + 1)) if n else 1.0
    return {"amounts": n, "lookalike_leading": k, "literal_currency": literal, "p_value": tail,
            "style": style}


# --- weights -------------------------------------------------------------------------------------------------------

_W_NUM = r"[0-9OoIl]{1,3}(?:\s?[.,]\s?[0-9OoIl]{1,4})?"
_W_UNIT = r"k\s?[g9q4]s?|lbs?|[l1i|]b|[o0]z|gr?"
_PRICE = r"[$S5689]?\s?[0-9OoIl]{1,4}\s?[.,]\s?[0-9gqOo]{2}"
WEIGHT_LINE = re.compile(
    rf"^\s*(?P<w>{_W_NUM})\s?(?P<u>{_W_UNIT})(?![a-z])"
    rf"(?:\s*(?P<net>[a-z]{{2,4}}\.?))?"                                     # NET, OCR: NiT / WFT / MET
    rf"\s*(?P<at>@|[0o®©ea](?=\s))?"                                         # '@', OCR: 0 / O / e
    rf"\s*(?:(?P<p>{_PRICE})\s?/\s?(?P<pu>{_W_UNIT})"                        # 4.00/kg
    rf"|(?P<one>1)\s?(?P<pu2>{_W_UNIT})\s?/\s?(?P<p2>{_PRICE}))"             # 1 lb /0.49
    rf"(?:\s+(?P<t>-?{_PRICE}-?))?(?:\s+[a-z*]{{1,2}})?\s*$", re.I)


def weight_readings(text: str, unit: str) -> list[Reading]:
    """Plausible purchased weights for '0 .650', '1,250', '0.41' in `unit`; implausible ones are dropped."""
    s = re.sub(r"\s*([.,])\s*", r"\1", text.strip())
    ops = ("separator spacing",) if s != text.strip() else ()
    if "," in s:
        s, ops = s.replace(",", "."), ops + ("decimal comma",)
    dv = _digits_view(s)
    if not dv:
        return []
    digits, corrected = dv
    try:
        v = float(digits)
    except ValueError:
        return []
    if corrected:
        ops += ("lookalike letter->digit",)
    return [Reading(v, digits, ops, "as_read")] if 0 < v <= PLAUSIBLE_WEIGHT[unit] else []


def unit_of(text: str) -> tuple[str, tuple] | None:
    u = re.sub(r"\s", "", text).lower()
    if u not in WEIGHT_UNIT:
        return None
    norm = WEIGHT_UNIT[u]
    return norm, (() if u in (norm, norm + "s", "gr") else (f"unit {u}->{norm}",))


def parse_weight_line(row: dict) -> dict | None:
    """A weighed-purchase line ('0.650kg NET @ $4.00/kg', OCR '0 .650k9 NET 0 94.00/k9'), or None.

    Returns the purchased weight and unit, the price per unit (its raw text and readings), an optional line total,
    the net-weight indicator, and the detection ids of every part, all with the OCR text they came from."""
    parts, pos = [], 0
    for d in row["detections"]:
        parts.append((pos, pos + len(d["text"]), d["id"]))
        pos += len(d["text"]) + 1
    text = " ".join(d["text"] for d in row["detections"])
    m = WEIGHT_LINE.match(text)
    if not m:
        return None
    u = unit_of(m.group("u"))
    if u is None:
        return None
    unit, unit_ops = u
    w = weight_readings(m.group("w"), unit)
    if not w:
        return None
    per = unit_of(m.group("pu") or m.group("pu2"))
    if per is None or per[0] != unit:
        return None

    def det(g):
        a = m.start(g)
        return next((i for s, e, i in parts if s <= a < e), parts[-1][2])
    pg = "p" if m.group("p") else "p2"
    net = m.group("net")
    return {"weight": w[0], "unit": unit, "unit_ops": unit_ops, "weight_text": m.group("w"),
            "net_indicator": net, "net_ocr": bool(net) and _near_net(net),
            "at_text": m.group("at"),
            "price_text": m.group(pg), "price_det": det(pg), "per": per[0], "per_ops": per[1],
            "total_text": m.group("t"), "total_det": det("t") if m.group("t") else None,
            "detection_ids": sorted({i for _, _, i in parts}), "text": text}


def _near_net(word: str) -> bool:
    from .tokens import within_one_edit
    w = word.upper().rstrip(".")
    return w in ("NET", "NT", "NW", "N.W") or within_one_edit(w, "NET")
