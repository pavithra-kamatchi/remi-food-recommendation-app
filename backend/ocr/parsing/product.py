"""Product-line information the parser preserves for downstream NLP: package size and name evidence.

Neither function changes the printed name. Product-name normalization (spelling repair, canonical ingredients)
belongs to the NLP component; this module only records what was printed, what could be read from it, and how much
the OCR text of the name can be trusted.

Package size (`package_size`)
  The size of ONE package as printed in the description ('64OZ', '12 CT', '2 LB', 'GAL'). It is not the purchased
  quantity (a count or a weighed amount, parser.find_quantity / numeric.parse_weight_line) and not the inventory
  quantity. Read in three tiers, each labelled:
    observed    number + unit as printed ('10 OZ', '12CT');
    corrected   number + a unit whose letters OCR read as look-alike digits ('640Z', '6402' for '64OZ',
                '2 1B' for '2 LB'); the digit-only form is only a candidate, the as-printed number is kept as an
                alternative;
    unit_only   a size word without a usable number ('GAL', 'DZ'), e.g. when the number is implausible for the
                unit ('18 GAL' from a misread '1% GAL').
  Every candidate is checked against a plausible range per unit; rejected candidates are listed with the reason.

Name evidence (`name_evidence`)
  EasyOCR gives one confidence per detected box, shared by every word in it (a misread size digit lowers the
  score of a correctly read name; a confidently misread word keeps a high score), so the box score alone ranks
  names poorly. Each name word is therefore also checked against two independent sources:
    corroborated   the word occurs exactly in the parser's small vocabularies (lexicon.py) or in another line of
                   the same receipt (store brands, repeated product lines);
    possible misread  the word is not corroborated but differs by ONE visually confusable letter from a word that
                   is ('TOMATDES' / TOMATOES, two spellings of one word on the receipt), or has a digit between
                   letters ('M1LK').
  The suggestion is a hint for downstream NLP, never applied here. No product dictionary is added: the vocabularies
  are the parser's existing generic cue lists.
"""

from __future__ import annotations

import re
from collections import Counter
from functools import lru_cache

from .lexicon import DESCRIPTION_WORDS, FOOD, GENERIC_DESCRIPTION, NON_FOOD

# --- package size ---------------------------------------------------------------------------------------------------

UNITS = {"FLOZ": "fl oz", "FL OZ": "fl oz", "OZ": "oz", "LB": "lb", "LBS": "lb", "KG": "kg", "G": "g", "GR": "g",
         "ML": "ml", "LTR": "l", "L": "l", "CT": "count", "CNT": "count", "PK": "pack", "PACK": "pack", "DOZ": "dozen",
         "DZ": "dozen", "MG": "mg", "S": "count", "GAL": "gallon", "QT": "quart", "PT": "pint"}
# OCR reads letters of a unit as look-alike digits/letters: O->0, Z->2, L->1/I, B->8, G->9/6/Q
LOOKALIKE_UNITS = {"0Z": "OZ", "O2": "OZ", "02": "OZ", "1B": "LB", "IB": "LB", "L8": "LB", "1BS": "LBS", "IBS": "LBS",
                   "K9": "KG", "KQ": "KG", "K6": "KG", "6AL": "GAL", "GA1": "GAL", "C7": "CT"}
UNIT_ONLY = {"GAL": "gallon", "GALLON": "gallon", "DZ": "dozen", "DOZ": "dozen", "DOZEN": "dozen", "QT": "quart",
             "PT": "pint"}
MAX_SIZE = {"oz": 400, "fl oz": 400, "lb": 50, "kg": 25, "g": 25000, "mg": 100000, "ml": 10000, "l": 20,
            "gallon": 5, "quart": 10, "pint": 10, "count": 500, "pack": 100, "dozen": 10}
_NUM = r"(?<![\w.,%])([1-9]\d{0,3}(?:[.,]\d+)?|0[.,]\d+)"
_OBSERVED = re.compile(_NUM + r"\s*(FL\s?OZ|OZ|LBS?|KG|GR?|ML|LTR|L|CT|PK|PACK|DOZ|DZ|CNT|MG|GAL|QT|PT|S)\b", re.I)
_LOOKALIKE_LETTERS = re.compile(_NUM + r"\s*(0Z|O2|1BS|IBS|1B|IB|L8|K9|KQ|K6|6AL|GA1|C7)\b", re.I)
_LOOKALIKE_DIGITS = re.compile(r"(?<![\w.,%])([1-9]\d{0,2})(02)\b")  # '6402' <- '64OZ': attached, digits only


def _plausible(value: float, unit: str) -> str | None:
    if value <= 0:
        return "zero size"
    if value > MAX_SIZE.get(unit, float("inf")):
        return f"{value:g} {unit} is not a plausible package size"
    return None


def package_size(description: str, detection_id: str | None = None) -> tuple[dict | None, list[dict]]:
    """(package size or None, rejected candidates) from the raw OCR description of a product line."""
    rejected: list[dict] = []
    cands = []
    for m in _OBSERVED.finditer(description):
        unit = m.group(2).upper().replace(" ", "")
        if unit == "S" and not re.search(r"\d+\s*'?S\b", m.group(0)):
            continue
        cands.append((m, UNITS[unit], [], "observed"))
    for m in _LOOKALIKE_LETTERS.finditer(description):
        u = LOOKALIKE_UNITS[m.group(2).upper()]
        cands.append((m, UNITS[u], [f"unit '{m.group(2)}' read as '{u}'"], "corrected"))
    last_word = description.split()[-1] if description.split() else ""
    for m in _LOOKALIKE_DIGITS.finditer(description):
        if m.group(0) == last_word:  # only the last word of the description: elsewhere it is more likely a number
            cands.append((m, "oz", [f"'{m.group(2)}' after the number read as 'OZ'"], "candidate"))
    for m, unit, ops, prov in sorted(cands, key=lambda c: ("observed", "corrected", "candidate").index(c[3])):
        value = float(m.group(1).replace(",", "."))
        why = _plausible(value, unit)
        if why:
            rejected.append({"text": m.group(0).strip(), "reason": why})
            continue
        out = {"value": value, "unit": unit, "text": m.group(0).strip(), "detection_id": detection_id,
               "provenance": "observed" if prov == "observed" else "corrected", "corrections": ops,
               "status": "observed" if prov == "observed" else "corrected" if prov == "corrected" else "candidate"}
        if prov == "candidate":
            out["alternatives"] = [{"reading": f"the number {m.group(0)}", "value": None}]
        return out, rejected
    words = [w.upper().strip(".,") for w in description.split()]
    unit_word = next((w for w in reversed(words) if w in UNIT_ONLY), None)
    if unit_word:
        return {"value": None, "unit": UNIT_ONLY[unit_word], "text": unit_word, "detection_id": detection_id,
                "provenance": "observed", "corrections": [], "status": "unit_only"}, rejected
    return None, rejected


# --- name evidence --------------------------------------------------------------------------------------------------

# pairs of capital letters (and digits) that receipt OCR confuses; a one-letter difference outside these is more
# likely a different word ('CHEESE' / 'CHEESY') than a misread
_CONFUSABLE = {frozenset(p) for p in ("MH", "MN", "MW", "MA", "NH", "HK", "OD", "OQ", "OC", "OU", "IL", "IT", "IJ",
                                      "EF", "EB", "BR", "GC", "UV", "VY", "AR", "PR", "CE", "KX", "TY", "FP", "DB",
                                      "O0", "I1", "L1", "B8", "S5", "G6", "Z2", "A4")}
_VOCAB = frozenset(FOOD | NON_FOOD | GENERIC_DESCRIPTION | DESCRIPTION_WORDS)
MIN_SUBST_LEN = 4  # one confusable substitution: 'MIIK' / MILK
MIN_INDEL_LEN = 6  # one extra or missing letter inside the word (never first/last: plurals 'APPLES' / APPLE)


def _internal_indel(longer: str, shorter: str) -> bool:
    return any(longer[:i] + longer[i + 1:] == shorter for i in range(1, len(longer) - 1))


@lru_cache(maxsize=4)
def _by_length(vocab: frozenset) -> dict[int, list[str]]:
    out: dict[int, list[str]] = {}
    for v in sorted(vocab):
        out.setdefault(len(v), []).append(v)
    return out


def _confusable_neighbour(word: str, vocab, indels: bool = False) -> str | None:
    """A word of `vocab` one OCR error away from `word`: a confusable-letter substitution, or (indels) one letter
    inserted or dropped inside the word."""
    idx = _by_length(vocab) if isinstance(vocab, frozenset) else _by_length.__wrapped__(vocab)
    lens = (len(word), len(word) - 1, len(word) + 1) if indels else (len(word),)
    for v in (v for n in lens for v in idx.get(n, ())):
        if v == word:
            continue
        if len(v) == len(word) >= MIN_SUBST_LEN:
            diff = [(a, b) for a, b in zip(word, v) if a != b]
            if len(diff) == 1 and frozenset(diff[0]) in _CONFUSABLE:
                return v
        elif indels and abs(len(v) - len(word)) == 1 and max(len(v), len(word)) >= MIN_INDEL_LEN:
            if _internal_indel(word, v) if len(word) > len(v) else _internal_indel(v, word):
                return v
    return None


@lru_cache(maxsize=4096)
def _vocab_neighbour(word: str) -> str | None:
    return _confusable_neighbour(word, _VOCAB, indels=True)


def receipt_words(rows_text: list[str]) -> Counter:
    """How many lines of the receipt contain each word (letters only, upper case, 3+ letters)."""
    c = Counter()
    for t in rows_text:
        c.update({w for w in re.findall(r"[A-Z]{3,}", t.upper())})
    return c


def name_evidence(words: list[tuple[str, str]], ocr_conf: float | None, row_text: str, vocab_counts: Counter) -> dict:
    """Evidence about the OCR text of one product name. words: (text, detection id) of the name words."""
    own = receipt_words([row_text])
    elsewhere = {w for w, n in vocab_counts.items() if n - own.get(w, 0) >= 1}
    out_words, misreads = [], []
    parts = [(p, text, det) for text, det in words for p in re.split(r"[^A-Za-z0-9]+", text) if p]
    for part, text, det in parts:  # 'A-AVOCADOS' is checked as 'A' and 'AVOCADOS'
        w = part.upper()
        if sum(c.isalpha() for c in w) < 3:
            continue
        rec = {"text": part, "detection_id": det}
        if re.fullmatch(r"[A-Z]{2,}\d[A-Z]+|[A-Z]+\d[A-Z]{2,}", w) and part == text:  # 'M1LK'; not codes/sizes
            rec["evidence"] = "none"
            misreads.append({"word": part, "why": "digit between letters", "suggestion": None})
        elif w in _VOCAB:
            rec["evidence"] = "vocabulary"
        elif w in elsewhere:
            rec["evidence"] = "receipt"
        else:
            rec["evidence"] = "none"
            hint = _vocab_neighbour(w)
            src = "vocabulary"
            if hint is None:
                hint, src = _confusable_neighbour(w, elsewhere), "receipt"
            if hint is not None:
                misreads.append({"word": part, "suggestion": hint, "source": src,
                                 "why": ("one OCR error from a vocabulary word" if src == "vocabulary" else
                                         "another line of this receipt spells it with one confusable letter different")})
        out_words.append(rec)
    known = [r for r in out_words if r["evidence"] != "none"]
    return {"ocr_confidence": ocr_conf, "words": out_words, "possible_misreads": misreads,
            "corroborated": bool(out_words) and len(known) == len(out_words)}
