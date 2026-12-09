"""Edit distance, CER/WER and confidence statistics. Pure Python, no dependencies.

Levenshtein distance between sequences a (reference) and b (hypothesis): the
minimum number of single-element substitutions, deletions and insertions that
turn a into b. Dynamic programming: D[i][j] = distance between a[:i] and b[:j],

    D[i][0] = i,  D[0][j] = j
    D[i][j] = min(D[i-1][j] + 1,                          # delete a[i-1]
                  D[i][j-1] + 1,                          # insert b[j-1]
                  D[i-1][j-1] + (a[i-1] != b[j-1]))       # match or substitute

computed row by row in O(len(a) * len(b)) time and O(len(b)) memory.
Elements are characters for CER and whitespace-separated words for WER:

    CER = char_edit_distance(ref, hyp) / len(ref)
    WER = word_edit_distance(ref, hyp) / number of reference words

Both can exceed 1.0 (many insertions). Corpus-level rates divide the summed
distances by the summed reference lengths (long receipts weigh more);
per-image rates are averaged separately (every receipt weighs the same).
A reference of length 0 has no defined rate (None); an empty hypothesis
against a non-empty reference gives exactly 1.0.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from statistics import mean, median
from typing import Sequence


def levenshtein(a: Sequence, b: Sequence) -> int:
    if len(a) < len(b):  # keep the row as short as possible; distance is symmetric
        a, b = b, a
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (x != y)))
        prev = cur
    return prev[-1]


def align(ref: Sequence, hyp: Sequence) -> list[tuple[str, object, object]]:
    """Full edit script: [(op, ref_elem, hyp_elem)], op in {"=", "S", "D", "I"}.

    Uses the full matrix: meant for short strings (region texts), not whole receipts.
    """
    n, m = len(ref), len(hyp)
    D = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n + 1):
        D[i][0] = i
    for j in range(m + 1):
        D[0][j] = j
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            D[i][j] = min(D[i - 1][j] + 1, D[i][j - 1] + 1, D[i - 1][j - 1] + (ref[i - 1] != hyp[j - 1]))
    ops, i, j = [], n, m
    while i or j:
        if i and j and D[i][j] == D[i - 1][j - 1] + (ref[i - 1] != hyp[j - 1]):
            ops.append(("=" if ref[i - 1] == hyp[j - 1] else "S", ref[i - 1], hyp[j - 1]))
            i, j = i - 1, j - 1
        elif i and D[i][j] == D[i - 1][j] + 1:
            ops.append(("D", ref[i - 1], None))
            i -= 1
        else:
            ops.append(("I", None, hyp[j - 1]))
            j -= 1
    return ops[::-1]


@dataclass
class ErrorCounts:
    """Edit distance plus reference length: the additive unit for corpus-level rates."""

    distance: int
    ref_len: int
    hyp_len: int

    @property
    def rate(self) -> float | None:
        return None if self.ref_len == 0 else self.distance / self.ref_len

    def __add__(self, other: "ErrorCounts") -> "ErrorCounts":
        return ErrorCounts(self.distance + other.distance, self.ref_len + other.ref_len, self.hyp_len + other.hyp_len)

    def to_dict(self) -> dict:
        return {**asdict(self), "rate": self.rate}


def words(s: str) -> list[str]:
    return s.split()


def char_errors(ref: str, hyp: str) -> ErrorCounts:
    return ErrorCounts(levenshtein(ref, hyp), len(ref), len(hyp))


def word_errors(ref: str, hyp: str) -> ErrorCounts:
    r, h = words(ref), words(hyp)
    return ErrorCounts(levenshtein(r, h), len(r), len(h))


def cer(ref: str, hyp: str) -> float | None:
    return char_errors(ref, hyp).rate


def wer(ref: str, hyp: str) -> float | None:
    return word_errors(ref, hyp).rate


def corpus_rate(counts: list[ErrorCounts]) -> float | None:
    total = sum(counts, ErrorCounts(0, 0, 0))
    return total.rate


def bag_of_words(ref: str, hyp: str) -> dict:
    """Order-independent word overlap (multiset), to separate reading-order effects from misreads."""
    from collections import Counter

    r, h = Counter(words(ref)), Counter(words(hyp))
    common = sum((r & h).values())
    nr, nh = sum(r.values()), sum(h.values())
    return {"matched": common, "ref_words": nr, "hyp_words": nh,
            "recall": None if nr == 0 else common / nr, "precision": None if nh == 0 else common / nh}


def summarize(values: list[float | None]) -> dict:
    """mean/median/min/max of the defined values; how many were undefined."""
    v = [x for x in values if x is not None]
    if not v:
        return {"n": 0, "undefined": len(values), "mean": None, "median": None, "min": None, "max": None}
    return {"n": len(v), "undefined": len(values) - len(v), "mean": mean(v), "median": median(v),
            "min": min(v), "max": max(v)}


LOW_CONFIDENCE = 0.5


def confidence_stats(confidences: list[float], low: float = LOW_CONFIDENCE) -> dict:
    n = len(confidences)
    n_low = sum(c < low for c in confidences)
    return {"detections": n, "mean_confidence": mean(confidences) if n else None,
            "low_confidence_threshold": low, "low_confidence": n_low,
            "low_confidence_proportion": n_low / n if n else None}
