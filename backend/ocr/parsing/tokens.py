"""Tokens of a reconstructed receipt row, with OCR-tolerant reading of numbers.

Every token keeps its original text and the id of the detection it came from; interpreted values sit beside the
original, never in place of it. Interpretation is deliberately narrow (this is not OCR correction):

  * digit look-alikes (O/o/Q/D/U -> 0, I/l/|/i/! -> 1, S -> 5, B -> 8, Z/z -> 2) are read as digits only inside
    a token that already contains real digits, at least as many as look-alikes, and nothing but digits,
    look-alikes, separators and a currency sign; the token is then marked `corrected`;
  * an amount split over tokens ("81 , 000", "6 . 00O", "35. 000") is joined;
  * optionally (contextual parser), a lost decimal point at the end of a row ("1 99" -> 1.99) is inferred and
    marked `inferred`.

Number style is per receipt: "decimal" (1.99 / 1,99: two decimals) or "grouped" (12.000 / 2,000,000: thousands
separators, integer currency such as IDR), whichever has more evidence on the receipt.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

LOOKALIKE = str.maketrans({"O": "0", "o": "0", "Q": "0", "D": "0", "U": "0", "u": "0", "I": "1", "l": "1", "|": "1",
                           "i": "1", "!": "1", "S": "5", "B": "8", "Z": "2", "z": "2"})
_LOOK = set("OoQDUuIl|i!SBZz")
_GROUP_EXTRA = str.maketrans({"C": "0", "c": "0", "d": "0"})
CURRENCY = re.compile(r"^(?:RM|Rp\.?|IDR|USD|\$|€|£|S(?=\d))", re.I)
UNIT_WORDS = {"LB": "lb", "LBS": "lb", "IB": "lb", "1B": "lb", "KG": "kg", "G": "g", "GR": "g", "OZ": "oz", "0Z": "oz",
              "EA": "each", "EACH": "each", "PC": "each", "PCS": "each", "E4": "each"}


@dataclass
class Token:
    text: str                 # as OCR read it
    det: str                  # detection id ("p<index>")
    pos: int                  # position in the row
    kind: str = "WORD"        # MONEY NUM INT CODE QTYX AT X UNIT PERCENT WORD
    norm: str = ""            # normalized form used for pattern matching
    value: float | None = None
    corrected: bool = False   # digit look-alikes were read as digits
    inferred: bool = False    # a lost decimal separator was inferred
    parts: list = field(default_factory=list)  # original texts when tokens were joined

    def to_dict(self) -> dict:
        d = {"text": self.text, "detection_id": self.det, "kind": self.kind, "value": self.value}
        if self.corrected:
            d["ocr_corrected"] = True
        if self.inferred:
            d["separator_inferred"] = True
        return d


def _digits_view(s: str) -> tuple[str, bool] | None:
    """The token with look-alikes read as digits, or None if it is not number-like."""
    core = CURRENCY.sub("", s.strip())
    m = re.fullmatch(r"(\d{1,3}[.,])([0-9OoQDUuCcd]{3})", core)
    if m and not m.group(2).isdigit():  # '26,C00', '28,dod': the group after a thousands separator
        return m.group(1) + m.group(2).translate(LOOKALIKE).translate(_GROUP_EXTRA), True
    core = core.strip("-")  # a discount printed '-15.00' or '15.00-'; the sign is read by the caller
    if not core or not any(c.isdigit() for c in core):
        return None
    if any(not (c.isdigit() or c in ".," or c in _LOOK) for c in core):
        return None
    n_real = sum(c.isdigit() for c in core)
    n_look = sum(c in _LOOK for c in core)
    if n_look > n_real:
        return None
    return core.translate(LOOKALIKE), n_look > 0


DEC2 = re.compile(r"^\d*[.,]\d{2}$")
GROUP3 = re.compile(r"^\d{1,3}(?:[.,]\d{3})+$")
GROUP3_DEC = re.compile(r"^\d{1,3}(?:[.,]\d{3})+[.,]\d{2}$")
DECN = re.compile(r"^\d*[.,]\d+$")


def number_style(texts: list[str]) -> str:
    """'grouped' if the receipt has more 3-digit groups (12.000) than 2-decimal amounts (1.99), else 'decimal'."""
    dec = grp = 0
    for t in texts:
        t = re.sub(r"(?<=\d)\s*([.,])\s*(?=[\dOoQDUu]{2,3}\b)", r"\1", t)  # '6 . 00O' -> '6.00O'
        for w in t.split():
            v = _digits_view(w)
            if not v:
                continue
            s = v[0]
            if DEC2.match(s) or GROUP3_DEC.match(s):
                dec += 1
            elif GROUP3.match(s):
                grp += 1
    return "grouped" if grp > dec else "decimal"


def _num(s: str, style: str) -> tuple[str, float | None]:
    """Classify a digit string (look-alikes already mapped): kind and value."""
    neg = s.endswith("-") or s.startswith("-")
    s = s.strip("-")
    sign = -1 if neg else 1
    if s.isdigit():
        if len(s) >= 6:
            return "CODE", None
        return "INT", float(int(s)) * sign
    if sum(c.isdigit() for c in s) >= 7 and not (GROUP3.match(s) or GROUP3_DEC.match(s)):
        return "CODE", None  # a product code with a stray separator: 7056096,902
    if style == "decimal":
        if DEC2.match(s):
            return "MONEY", sign * float(s.replace(",", "."))
        if GROUP3_DEC.match(s):
            return "MONEY", sign * float(re.sub(r"[.,]", "", s[:-3]) + "." + s[-2:])
        if re.fullmatch(r"\d{1,3}(?:,\d{3})+", s):  # 2,000 in a decimal-style receipt
            return "MONEY", sign * float(s.replace(",", ""))
        if DECN.match(s):
            return "NUM", sign * float(s.replace(",", "."))
    else:
        if GROUP3.match(s):
            return "MONEY", sign * float(re.sub(r"[.,]", "", s))
        if GROUP3_DEC.match(s) or DEC2.match(s):
            return "MONEY", sign * float(re.sub(r"[.,]", "", s[:-3]) + "." + s[-2:])
        if DECN.match(s):
            return "NUM", sign * float(s.replace(",", "."))
    return "WORD", None


QTYX = re.compile(r"^(?P<q>\d{1,3}|[IlZz])\s*[xX*]$|^[xX*](?P<q2>\d{1,3})$")
QTY_EA = re.compile(r"^(\d{1,3})(?:EA|FA|E4|PC|PCS)$", re.I)
QTY_UNIT = re.compile(r"^(\d{1,2}|[iIl])(PRS|PORSI|PCS|PC|GLS|GELAS|BTL|CUP|PKT)$", re.I)
QX_PRICE = re.compile(r"^(?P<q>\d{1,3})[xX*](?P<p>\d[\d.,]*)$")
CODE_LIKE = re.compile(r"^[A-Za-z#'\"(]{0,3}[\dOoIl|]{6,}[A-Za-z\-/]{0,3}$")
PERCENT = re.compile(r"^\(?\d+(?:[.,]\d+)?\s*%\)?$")


def classify(tok: Token, style: str) -> Token:
    t = tok.text.strip()
    up = t.upper()
    if t == "@":
        tok.kind, tok.norm = "AT", "@"
        return tok
    if t in ("x", "X", "*"):
        tok.kind, tok.norm = "X", "X"
        return tok
    if PERCENT.match(t):
        tok.kind, tok.norm = "PERCENT", t
        return tok
    u = up.lstrip("/").rstrip(".")
    if u in UNIT_WORDS:
        tok.kind, tok.norm = "UNIT", UNIT_WORDS[u]
        return tok
    m = QTY_UNIT.match(t)
    if m:  # count glued to a serving unit: 1Prs (portion), 2Gls (glass), 3pcs
        q = m.group(1).translate(LOOKALIKE)
        tok.kind, tok.value, tok.norm, tok.corrected = "QTYU", float(q), f"{q} {m.group(2).upper()}", q != m.group(1)
        return tok
    m = QTY_EA.match(t)
    if m:  # 3EA (OCR: 3FA) as in "3EA @ 0.29/EA"
        tok.kind, tok.value, tok.norm = "INT", float(m.group(1)), m.group(1)
        return tok
    m = QTYX.match(t)
    if m:
        q = (m.group("q") or m.group("q2")).translate(LOOKALIKE)
        tok.kind, tok.value = "QTYX", float(q)
        tok.norm = f"{q}X" if m.group("q") else f"X{q}"  # 'X2' = trailing count, not a multiplier
        tok.corrected = q != (m.group("q") or m.group("q2"))
        return tok
    m = QX_PRICE.match(t)
    if m:
        k, v = _num(m.group("p"), style)
        if k in ("MONEY", "INT", "NUM"):
            tok.kind, tok.value, tok.norm = "QTYX", float(m.group("q")), f"{m.group('q')}X {v:g}"
            return tok
    dv = _digits_view(t)
    if dv:
        s, corrected = dv
        neg = t.strip().endswith("-") or t.strip().startswith("-")
        kind, value = _num(s + ("-" if neg else ""), style)
        if kind != "WORD":
            tok.kind, tok.value, tok.corrected = kind, value, corrected
            tok.norm = s if kind == "CODE" else (f"{value:g}" if value is not None else s)
            return tok
    if CODE_LIKE.match(t) and sum(c.isdigit() for c in t) >= 3 and sum(c.isdigit() or c in _LOOK for c in t) >= 6:
        tok.kind, tok.norm = "CODE", re.sub(r"\D", "", t.translate(LOOKALIKE))
        tok.corrected = any(c in _LOOK for c in t if not c.isalpha() or c in "OoIl")
        return tok
    tok.kind, tok.norm = "WORD", up
    return tok


_SPLIT = re.compile(r"(@)|(?<=\d)(/)(?=[A-Za-z])|^(/)(?=[\d.])|^([xX*])(?=\d+[.,]\d)")


def split_word(w: str) -> list[str]:
    """Separate '@' and unit slashes glued to numbers: '@12.000', '0.29/EA', '/0.49', 'X4.0000'."""
    return [p for p in _SPLIT.split(w) if p]


def _joinable(a: Token, b: Token, c: Token | None):
    """Number split over tokens: '81' ',' '000' / '24' '.00' / '35.' '000' / '6' '.' '00O'."""
    da = _digits_view(a.text)
    if not da or not re.fullmatch(r"\d{1,3}[.,]?", da[0]):
        return None
    if b.text in (".", ",") and c is not None:
        dc = _digits_view(c.text) or (
            (c.text.translate(LOOKALIKE), True) if re.fullmatch(r"[0OoQDUu]{3}", c.text) else None)  # '12 , Oou'
        if dc is None and re.fullmatch(r"[0OoQDUu][0OoQDUu][0OoQDUuCcd]", c.text):
            dc = (c.text.translate(LOOKALIKE).translate(_GROUP_EXTRA), True)
        if dc and re.fullmatch(r"\d{2,3}", dc[0]) and not da[0].endswith((".", ",")):
            return 3, da[0] + b.text + dc[0], da[1] or dc[1]
        return None
    db = _digits_view(b.text)
    if not db:
        return None
    if da[0].endswith((".", ",")) and re.fullmatch(r"\d{2,3}", db[0]):
        return 2, da[0] + db[0], da[1] or db[1]
    if re.fullmatch(r"[.,]\d{2,3}", db[0]) and not da[0].endswith((".", ",")):
        return 2, da[0] + db[0], da[1] or db[1]
    return None


def row_tokens(row: dict, style: str, *, tolerant: bool = True, infer_separator: bool = False) -> list[Token]:
    """Tokens of one reconstructed row, left to right. `tolerant=False` is the strict reading (no look-alikes,
    no joining) used by the rule-based baseline."""
    raw = []
    for d in row["detections"]:
        for w in d["text"].split():
            for part in (split_word(w) if tolerant else [w]):
                raw.append(Token(text=part, det=d["id"], pos=0))
    if not tolerant:
        out = []
        for i, t in enumerate(raw):
            t.pos = i
            s = re.sub(r"^\$", "", t.text)
            neg = s.endswith("-")
            s = s.rstrip("-")
            if re.fullmatch(r"\d+[.,]\d{2}", s) or (style == "grouped" and re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+", s)):
                t.kind = "MONEY"
                t.value = (-1 if neg else 1) * (float(s.replace(",", ".")) if style == "decimal" or re.fullmatch(r"\d+[.,]\d{2}", s)
                                                else float(re.sub(r"[.,]", "", s)))
            elif s.isdigit():
                t.kind, t.value = ("CODE", None) if len(s) >= 6 else ("INT", float(s))
            else:
                t.kind = "WORD"
            t.norm = t.text.upper()
            out.append(t)
        return out
    out, i = [], 0
    while i < len(raw):
        j = _joinable(raw[i], raw[i + 1], raw[i + 2] if i + 2 < len(raw) else None) if i + 1 < len(raw) else None
        if j:
            n, s, corr = j
            parts = raw[i:i + n]
            t = Token(text=" ".join(p.text for p in parts), det=parts[0].det, pos=0, parts=[p.text for p in parts])
            kind, value = _num(s, style)
            if kind in ("MONEY", "NUM"):
                t.kind, t.value, t.corrected, t.norm = kind, value, corr, f"{value:g}"
                out.append(t)
                i += n
                continue
        out.append(classify(raw[i], style))
        i += 1
    for p in range(len(out) - 1):  # Indonesian restaurant tax 'PB1' split by OCR: 'PB 1'
        if out[p].kind == "WORD" and out[p].text.upper() == "PB" and out[p + 1].text in ("1", "I", "l"):
            out[p:p + 2] = [Token(text=f"{out[p].text} {out[p + 1].text}", det=out[p].det, pos=0, kind="WORD", norm="PB1")]
            break
    if infer_separator and style == "grouped" and len(out) >= 2:
        a, b = out[-2], out[-1]
        db = re.fullmatch(r"[0OoQDUu]{3}|\d{3}", b.text)
        if a.kind == "INT" and 1 <= len(a.text) <= 3 and a.text.isdigit() and db:
            t = Token(text=f"{a.text} {b.text}", det=a.det, pos=0, kind="MONEY",
                      value=float(int(a.text) * 1000 + int(b.text.translate(LOOKALIKE))),
                      inferred=True, corrected=not b.text.isdigit(), parts=[a.text, b.text])
            t.norm = f"{t.value:g}"
            out[-2:] = [t]
    if infer_separator and style == "decimal" and len(out) >= 2:
        # "... 1 99 [F]": a lost decimal point in the price column
        k = len(out) - 1
        while k > 0 and out[k].kind == "WORD" and len(out[k].text) <= 2 and out[k].text.isalpha():
            k -= 1
        a, b = out[k - 1], out[k]
        if (k >= 1 and a.kind == "INT" and b.kind == "INT" and len(b.text) == 2 and 1 <= len(a.text) <= 3
                and b.text.isdigit() and not (k >= 2 and out[k - 2].kind in ("AT", "X"))
                and not any(t.kind == "MONEY" for t in out[k + 1:])):
            t = Token(text=f"{a.text} {b.text}", det=a.det, pos=0, kind="MONEY", value=float(f"{int(a.value)}.{b.text}"),
                      inferred=True, parts=[a.text, b.text])
            t.norm = f"{t.value:g}"
            out[k - 1:k + 1] = [t]
    for p, t in enumerate(out):
        t.pos = p
    return out


def within_one_edit(a: str, b: str) -> bool:
    """Levenshtein(a, b) <= 1, in linear time."""
    if a == b:
        return True
    la, lb = len(a), len(b)
    if abs(la - lb) > 1:
        return False
    if la > lb:
        a, b, la, lb = b, a, lb, la
    i = 0
    while i < la and a[i] == b[i]:
        i += 1
    return a[i + 1:] == b[i + 1:] if la == lb else a[i:] == b[i + 1:]
