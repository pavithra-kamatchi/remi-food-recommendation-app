"""Error analysis over evaluated images: detection, segmentation and recognition failure modes.

Every matched group (ground truth vs prediction, see matching.py) with an error
is put in the FIRST category that explains it (texts compared strictly first):
  case_only         equal after upper-casing
  whitespace_only   equal after removing all spaces (normalized level)
  confusable_only   equal after mapping look-alike characters to one form
                    (O/0/Q/D, I/l/1/|/!/], S/5/$, B/8, Z/2, G/6, ...)
  punctuation_only  equal after removing punctuation (normalized level)
  other             a genuine misread (or wrong segmentation contents)
Character confusions are counted from the alignment of normalized group texts.
"""

from __future__ import annotations

import re
import string
from collections import Counter, defaultdict

from .metrics import align

CONFUSABLE = str.maketrans({
    "0": "O", "Q": "O", "D": "O", "1": "I", "L": "I", "|": "I", "!": "I", "]": "I", "[": "I", "J": "I",
    "5": "S", "$": "S", "8": "B", "2": "Z", "6": "G", "9": "G", "U": "V", ",": ".", ";": ":",
})
_PUNCT = re.compile("[" + re.escape(string.punctuation) + "]")


def classify(gt_strict: str, pred_strict: str, gt_norm: str, pred_norm: str) -> str:
    if gt_strict == pred_strict:
        return "exact"
    if gt_norm == pred_norm:
        return "case_only"
    g, p = gt_norm.replace(" ", ""), pred_norm.replace(" ", "")
    if g == p:
        return "whitespace_only"
    if g.translate(CONFUSABLE) == p.translate(CONFUSABLE):
        return "confusable_only"
    if _PUNCT.sub("", g) == _PUNCT.sub("", p):
        return "punctuation_only"
    return "other"


def confidence_bin(c: float | None) -> str:
    if c is None:
        return "none"
    return "high (>=0.8)" if c >= 0.8 else "medium (0.5-0.8)" if c >= 0.5 else "low (<0.5)"


def analyze(per_image: list[dict], examples: int = 8) -> dict:
    out = {}
    for ds in sorted({r["dataset"] for r in per_image}):
        rows = [r for r in per_image if r["dataset"] == ds and "status" not in r["regions"]]
        for sub in sorted({k for r in rows for k in r["regions"]}):
            groups, missed, unmatched = [], [], []
            for r in rows:
                x = r["regions"].get(sub)
                if not x:
                    continue
                groups += [{**g, "image": r["id"]} for g in x["groups"]]
                missed += [{**m, "image": r["id"]} for m in x["missed"]]
                unmatched += [{**u, "image": r["id"]} for u in x["unmatched"]]
            cats, conf_s = Counter(), defaultdict(lambda: {"groups": 0, "exact": 0, "dist": 0, "ref": 0})
            confusions = Counter()
            ops = Counter()
            by_cat_examples = defaultdict(list)
            for g in groups:
                cat = classify(g["gt_text_strict"], g["pred_text_strict"], g["gt_text"], g["pred_text"])
                cats[cat] += 1
                if g["kind"] == "1:1":
                    b = conf_s[confidence_bin(g["mean_confidence"])]
                    b["groups"] += 1
                    b["exact"] += g["cer"] == 0
                    b["dist"] += g["char_distance"]
                    b["ref"] += len(g["gt_text"])
                if g["cer"]:
                    for op, a, h in align(g["gt_text"], g["pred_text"]):
                        if op != "=":
                            ops[op] += 1
                        if op == "S":
                            confusions[f"{a}->{h}"] += 1
                if cat != "exact" and len(by_cat_examples[cat]) < examples:
                    by_cat_examples[cat].append({"image": g["image"], "kind": g["kind"], "gt": g["gt_text_strict"],
                                                 "pred": g["pred_text_strict"], "cer": g["cer"],
                                                 "confidence": g["mean_confidence"]})
            missed_labels = Counter(m["label"] or "(none)" for m in missed)
            missed_len = Counter("1 char" if len(m["text"].strip()) <= 1 else "2-3 chars" if len(m["text"].strip()) <= 3
                                 else "4+ chars" for m in missed)
            seg = Counter(g["kind"] for g in groups)
            out[f"{ds}/{sub}"] = {
                "groups": len(groups),
                "group_error_categories": dict(cats.most_common()),
                "edit_operations": dict(ops),
                "top_substitutions": confusions.most_common(20),
                "confidence_vs_correctness_1to1": {
                    k: {**v, "exact_rate": v["exact"] / v["groups"] if v["groups"] else None,
                        "cer": v["dist"] / v["ref"] if v["ref"] else None} for k, v in sorted(conf_s.items())},
                "segmentation": dict(seg),
                "segmentation_examples": [{"image": g["image"], "kind": g["kind"], "gt": g["gt_text_strict"],
                                           "pred": g["pred_text_strict"]}
                                          for g in groups if g["kind"] != "1:1"][:examples],
                "missed": {"count": len(missed), "by_label": dict(missed_labels.most_common()),
                           "by_length": dict(missed_len), "examples": missed[:examples]},
                "unmatched_predictions": {"count": len(unmatched), "examples": unmatched[:examples]},
                "examples_by_category": dict(by_cat_examples),
            }
    return out
