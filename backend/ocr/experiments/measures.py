"""Measures added for the detection experiments, computed from the UNCHANGED evaluation output.

The main metrics (CER/WER, coverage, matched-only and end-to-end region CER) come from
ocr.evaluation exactly as in the baseline evaluation. These add views on the same matching:

  short tokens   GT regions whose normalized text, without spaces, is ONE character
                 (complete-GT datasets: SROIE, CORD). Detected = not in the evaluation's missed
                 list (i.e. it belongs to some matched group); exact = in a 1:1 group with CER 0.
  quantities     CORD regions labelled *cnt (menu.cnt, menu.sub.cnt, total.menuqty_cnt,
                 total.menutype_cnt). SROIE has no field labels; UniqueData transcribes whole item
                 lines, so quantities cannot be isolated there.
  column merges  a VERTICAL predicted box (thicker than it is long; no text line is) at least
                 TALL_FACTOR times as thick as the image's median ground-truth line, running fully
                 across >= 2 ground-truth lines: one detection down a column of prices or tax
                 flags. Thickness is the polygon's left edge (p0 -> p3), length its top edge
                 (p0 -> p1); both are correct for rotated boxes. (EasyOCR boxes carry margins and
                 receipt lines are tightly spaced, so a looser rule flags ordinary one-line boxes.)
"""

from __future__ import annotations

import math
from statistics import median

from ocr.evaluation.matching import clip, polygon_area
from ocr.evaluation.text import normalize

TALL_FACTOR = 3.0
QUANTITY_LABELS = ("menu.cnt", "menu.sub.cnt", "total.menuqty_cnt", "total.menutype_cnt")


def _edge(a, b) -> float:
    return math.hypot(b[0] - a[0], b[1] - a[1])


def thickness(poly) -> float:
    return _edge(poly[0], poly[3])


def length(poly) -> float:
    return _edge(poly[0], poly[1])


def is_short(text: str) -> bool:
    return len(normalize(text, "normalized").replace(" ", "")) == 1


def _region_outcomes(segments: list[dict], evaluated: dict, keep) -> dict:
    """detected / exact counts for the GT segments selected by keep(segment)."""
    missed = {m["id"] for m in evaluated["missed"]}
    exact_ids = {g["gt_ids"][0] for g in evaluated["groups"] if g["kind"] == "1:1" and g["cer"] == 0}
    sel = [s for s in segments if keep(s)]
    return {"total": len(sel), "detected": sum(s["id"] not in missed for s in sel),
            "exact_1to1": sum(s["id"] in exact_ids for s in sel)}


def lines_crossed(pred_poly, gt_polys) -> int:
    """GT lines the prediction runs fully across (intersection >= half of its width x the line's thickness)."""
    w = length(pred_poly)
    n = 0
    for g in gt_polys:
        need = 0.5 * min(polygon_area(pred_poly), w * thickness(g))
        inter = clip(pred_poly, g)
        if need > 0 and len(inter) >= 3 and polygon_area(inter) >= need:
            n += 1
    return n


def multi_line(prediction: dict, segments: list[dict], kept_ids: set[str] | None = None) -> dict:
    """Tall detections that span several ground-truth lines."""
    if not segments:
        return {"tall_detections": 0, "gt_lines_in_tall": 0, "examples": []}
    ref = median(thickness(s["polygon"]) for s in segments)
    gt_polys = [s["polygon"] for s in segments]
    tall, lines, ex = 0, 0, []
    for d in prediction["detections"]:
        if kept_ids is not None and f"p{d['index']}" not in kept_ids:
            continue
        t = thickness(d["polygon"])
        if t < TALL_FACTOR * ref or t <= length(d["polygon"]):
            continue
        n = lines_crossed(d["polygon"], gt_polys)
        if n >= 2:
            tall += 1
            lines += n
            ex.append({"text": d["text"], "confidence": d["confidence"], "lines_crossed": n,
                       "thickness_vs_median_line": thickness(d["polygon"]) / ref})
    return {"tall_detections": tall, "gt_lines_in_tall": lines, "examples": ex}


def extra(dataset: str, record: dict, prediction: dict, evaluated: dict) -> dict:
    """Experiment-specific measures for one image (`evaluated` = ocr.evaluation.evaluate_sample output)."""
    segs = record["layers"]["segments"]["data"]
    out: dict = {"detections": prediction["num_detections"],
                 "preprocess_seconds": prediction["timing"].get("decode_and_preprocess_seconds", 0.0),
                 "second_pass_seconds": prediction["timing"].get("second_pass_total_seconds", 0.0)}
    if "two_pass" in prediction:
        tp = prediction["two_pass"]
        out["two_pass"] = {"suspects": tp["suspects"],
                           "columns_split": sum(1 for d in tp["decisions"] if d["stage"] == "A" and d.get("accepted")),
                           "rereads": sum(1 for d in tp["decisions"] if d["stage"] == "B" and d.get("accepted")),
                           "pass2_boxes": sum(1 for d in prediction["detections"] if d.get("source") == "pass2")}
    steps = (prediction.get("preprocessing") or {}).get("steps") or []
    desk = [st for st in steps if st.get("op") == "deskew"]
    if desk:
        out["deskew"] = {k: desk[0].get(k) for k in ("angle", "apply", "reason", "gain")}
    if dataset in ("sroie", "cord"):
        r = evaluated["regions"]["all"]
        out["short_tokens"] = _region_outcomes(segs, r, lambda s: is_short(s["text"]))
        out["unmatched_predictions"] = r["detection"]["pred_regions_unmatched"]
        out["unmatched_chars"] = r["detection"]["pred_chars_unmatched"]
        kept = None
        if dataset == "cord":
            out["quantities"] = _region_outcomes(segs, r, lambda s: s.get("label") in QUANTITY_LABELS)
            kept = {g for grp in r["groups"] for g in grp["pred_ids"]} | {u["id"] for u in r["unmatched"]}
        out["multi_line"] = multi_line(prediction, segs, kept)
    elif dataset == "uniquedata":
        out["multi_line"] = multi_line(prediction, segs)
    return out


def _sum(rows: list[dict], key: str) -> dict | None:
    xs = [r[key] for r in rows if key in r]
    if not xs:
        return None
    t = {k: sum(x[k] for x in xs) for k in ("total", "detected", "exact_1to1")}
    t["coverage"] = t["detected"] / t["total"] if t["total"] else None
    t["exact_rate"] = t["exact_1to1"] / t["total"] if t["total"] else None
    return t


def aggregate_extra(per_image_extra: list[dict]) -> dict:
    """Per dataset sums of the measures above (rows carry 'dataset')."""
    out = {}
    for ds in sorted({r["dataset"] for r in per_image_extra}):
        rows = [r for r in per_image_extra if r["dataset"] == ds]
        a: dict = {"detections": sum(r["detections"] for r in rows),
                   "preprocess_seconds_mean": sum(r.get("preprocess_seconds", 0.0) for r in rows) / len(rows),
                   "second_pass_seconds_mean": sum(r.get("second_pass_seconds", 0.0) for r in rows) / len(rows)}
        if any("two_pass" in r for r in rows):
            a["two_pass"] = {k: sum(r.get("two_pass", {}).get(k, 0) for r in rows)
                             for k in ("suspects", "columns_split", "rereads", "pass2_boxes")}
        if any("deskew" in r for r in rows):
            a["deskew_applied"] = sum(bool(r.get("deskew", {}).get("apply")) for r in rows)
        for k in ("short_tokens", "quantities"):
            s = _sum(rows, k)
            if s:
                a[k] = s
        if any("unmatched_predictions" in r for r in rows):
            a["unmatched_predictions"] = sum(r.get("unmatched_predictions", 0) for r in rows)
            a["unmatched_chars"] = sum(r.get("unmatched_chars", 0) for r in rows)
        a["tall_detections"] = sum(r["multi_line"]["tall_detections"] for r in rows)
        a["gt_lines_in_tall"] = sum(r["multi_line"]["gt_lines_in_tall"] for r in rows)
        out[ds] = a
    return out
