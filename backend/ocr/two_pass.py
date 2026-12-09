"""Two-pass OCR: keep the first pass, re-run EasyOCR only on suspicious regions, accept replacements on evidence.

Inference only uses the first-pass prediction and the image pixels. Ground-truth annotations are NEVER read
here (they are used only by the evaluation, afterwards).

  Stage A, merged columns (priority)
    1. suspects: first-pass boxes that are VERTICAL (thicker than long; no receipt line is) and at least
       SUSPECT_FACTOR x the median thickness of the image's horizontal first-pass boxes
    2. crop the suspect (padded) and re-run detection+recognition at the same scale with stricter linking
       (link_threshold 0.6); if a column-like box remains, one fallback (low_text 0.5 + link 0.6)
    3. candidates: crop detections whose centre lies inside the suspect, mapped back by the crop offset
    4. accept only if: >= 2 boxes, none column-like (< LINE_FACTOR x median line); they cover >= half the
       suspect's height; more characters than the suspect; mean confidence >= the suspect's
    5. drop candidates overlapping a kept first-pass box (reliable detections win)
  Stage B, short tokens (optional)
    detected tokens of <= 3 characters with confidence < 0.7: padded crop, magnified 2x, re-read; replaced
    only if confidence rises by >= 0.15, the new box overlaps the old one and the text has a similar length

Every output detection records its provenance (`source`, what it replaced, the crop and the parameters).
"""

from __future__ import annotations

import math
import time
from statistics import median

import numpy as np

VERSION = "two-pass/1"

SUSPECT_FACTOR = 3.0
LINE_FACTOR = 2.0
STAGE_A_ATTEMPTS = ({"link_threshold": 0.6}, {"link_threshold": 0.6, "low_text": 0.5})
SHORT_MAX_CHARS, SHORT_MAX_CONF, SHORT_MIN_GAIN, SHORT_ZOOM = 3, 0.7, 0.15, 2.0
DEFAULTS = {"stages": ("A",), "suspect_factor": SUSPECT_FACTOR, "line_factor": LINE_FACTOR,
            "attempts": [dict(a) for a in STAGE_A_ATTEMPTS], "short": {"max_chars": SHORT_MAX_CHARS,
            "max_conf": SHORT_MAX_CONF, "min_gain": SHORT_MIN_GAIN, "zoom": SHORT_ZOOM}}


# --- geometry ------------------------------------------------------------------------------------------------------

def _edge(a, b) -> float:
    return math.hypot(b[0] - a[0], b[1] - a[1])


def thickness(poly) -> float:
    return _edge(poly[0], poly[3])


def length(poly) -> float:
    return _edge(poly[0], poly[1])


def bbox(poly):
    xs, ys = [p[0] for p in poly], [p[1] for p in poly]
    return min(xs), min(ys), max(xs), max(ys)


def center(poly):
    x0, y0, x1, y1 = bbox(poly)
    return (x0 + x1) / 2, (y0 + y1) / 2


def overlap_ratio(a, b) -> float:
    """Intersection over the smaller area (axis-aligned bounding boxes; cheap and adequate for de-duplication)."""
    ax0, ay0, ax1, ay1 = bbox(a)
    bx0, by0, bx1, by1 = bbox(b)
    iw, ih = min(ax1, bx1) - max(ax0, bx0), min(ay1, by1) - max(ay0, by0)
    if iw <= 0 or ih <= 0:
        return 0.0
    small = min((ax1 - ax0) * (ay1 - ay0), (bx1 - bx0) * (by1 - by0))
    return iw * ih / small if small > 0 else 0.0


def line_thickness(dets) -> float | None:
    """Median thickness of horizontal first-pass boxes: the image's typical text-line height (no ground truth)."""
    hs = [thickness(d["polygon"]) for d in dets if length(d["polygon"]) >= thickness(d["polygon"])]
    return median(hs) if hs else None


def is_column(poly, ref: float, factor: float) -> bool:
    t = thickness(poly)
    return t > length(poly) and t >= factor * ref


def suspects(dets, factor: float = SUSPECT_FACTOR) -> list[int]:
    ref = line_thickness(dets)
    if not ref:
        return []
    return [i for i, d in enumerate(dets) if is_column(d["polygon"], ref, factor)]


def _chars(text: str) -> int:
    return len("".join(text.split()))


# --- the engine call on a crop -----------------------------------------------------------------------------------

def _crop(img, x0, y0, x1, y1):
    W, H = img.size
    x0, y0 = max(0, int(math.floor(x0))), max(0, int(math.floor(y0)))
    x1, y1 = min(W, int(math.ceil(x1))), min(H, int(math.ceil(y1)))
    return x0, y0, x1, y1, np.ascontiguousarray(img.rgb[y0:y1, x0:x1]), np.ascontiguousarray(img.grey[y0:y1, x0:x1])


def ocr_crop(engine, img, box, params: dict, zoom: float = 1.0) -> tuple[list[dict], float, list[int]]:
    """OCR one crop of the (processed) image; detections are returned in the image's coordinates."""
    import cv2

    x0, y0, x1, y1, rgb, grey = _crop(img, *box)
    if rgb.shape[0] < 4 or rgb.shape[1] < 4:
        return [], 0.0, [x0, y0, x1, y1]
    if zoom != 1.0:
        size = (max(1, round(rgb.shape[1] * zoom)), max(1, round(rgb.shape[0] * zoom)))
        rgb = cv2.resize(rgb, size, interpolation=cv2.INTER_CUBIC)
        grey = cv2.resize(grey, size, interpolation=cv2.INTER_CUBIC)
    r = engine.predict_arrays(rgb, grey, {"id": "crop", "path": img.info.get("path")}, readtext_params=params)
    out = []
    for d in r.to_dict()["detections"]:
        out.append({"polygon": [[x / zoom + x0, y / zoom + y0] for x, y in d["polygon"]], "text": d["text"],
                    "confidence": d["confidence"]})
    return out, r.timing["inference_seconds"], [x0, y0, x1, y1]


# --- stage A -------------------------------------------------------------------------------------------------------

def recover_column(engine, img, det: dict, ref: float, base_params: dict, cfg: dict) -> dict:
    """Try to split one suspected column merge. Returns a decision record (accepted candidates or reasons)."""
    x0, y0, x1, y1 = bbox(det["polygon"])
    pad_y, pad_x = 0.5 * ref, 1.0 * ref
    box = (x0 - pad_x, y0 - pad_y, x1 + pad_x, y1 + pad_y)
    tries, seconds = [], 0.0
    for attempt in cfg["attempts"]:
        params = {**base_params, **attempt}
        found, s, crop_box = ocr_crop(engine, img, box, params)
        seconds += s
        inside = [c for c in found if x0 <= center(c["polygon"])[0] <= x1 and y0 <= center(c["polygon"])[1] <= y1]
        reasons = []
        if len(inside) < 2:
            reasons.append(f"{len(inside)} box(es) inside the suspect (need >= 2)")
        if any(is_column(c["polygon"], ref, cfg["line_factor"]) for c in inside):
            reasons.append("a column-like box remains")
        span = sum(max(0.0, min(bbox(c["polygon"])[3], y1) - max(bbox(c["polygon"])[1], y0)) for c in inside)
        if span < 0.5 * (y1 - y0):
            reasons.append(f"candidates cover {span / max(1e-9, y1 - y0):.0%} of its height (need >= 50%)")
        if sum(_chars(c["text"]) for c in inside) <= _chars(det["text"]):
            reasons.append("no more characters than the suspect")
        mc = sum(c["confidence"] for c in inside) / len(inside) if inside else 0.0
        if mc < det["confidence"]:
            reasons.append(f"mean confidence {mc:.2f} < suspect's {det['confidence']:.2f}")
        tries.append({"params": attempt, "crop": crop_box, "candidates": len(inside), "mean_confidence": mc,
                      "rejected_because": reasons})
        if not reasons:
            return {"accepted": True, "candidates": inside, "params": params, "crop": crop_box, "tries": tries,
                    "seconds": seconds}
        if "a column-like box remains" not in reasons:
            break  # the fallback only targets merges that survive the first attempt
    return {"accepted": False, "tries": tries, "seconds": seconds}


# --- stage B -------------------------------------------------------------------------------------------------------

def reread_short(engine, img, det: dict, ref: float, base_params: dict, cfg: dict) -> dict:
    x0, y0, x1, y1 = bbox(det["polygon"])
    pad = 0.6 * ref
    found, s, crop_box = ocr_crop(engine, img, (x0 - pad, y0 - pad, x1 + pad, y1 + pad), base_params, cfg["zoom"])
    best = max(found, key=lambda c: overlap_ratio(c["polygon"], det["polygon"]), default=None)
    rec = {"seconds": s, "crop": crop_box, "zoom": cfg["zoom"], "accepted": False}
    if best is None or overlap_ratio(best["polygon"], det["polygon"]) < 0.5:
        return {**rec, "reason": "no re-read box overlapping the token"}
    n_old, n_new = _chars(det["text"]), _chars(best["text"])
    if n_new == 0 or n_new > 2 * n_old + 1:
        return {**rec, "reason": f"text length changed {n_old} -> {n_new}"}
    if best["confidence"] < det["confidence"] + cfg["min_gain"]:
        return {**rec, "reason": f"confidence {det['confidence']:.2f} -> {best['confidence']:.2f} (gain < {cfg['min_gain']})"}
    return {**rec, "accepted": True, "text": best["text"], "confidence": best["confidence"]}


# --- driver --------------------------------------------------------------------------------------------------------

def refine(engine, img, first_pass: dict, base_params: dict, cfg: dict | None = None) -> dict:
    """Second pass on a first-pass prediction made on the SAME arrays as `img` (no preprocessing, so processed
    coordinates are file coordinates). Returns a new prediction dict; the input is not modified."""
    cfg = {**DEFAULTS, **(cfg or {})}
    t0 = time.perf_counter()
    dets = [dict(d) for d in first_pass["detections"]]
    ref = line_thickness(dets)
    out_dets, decisions, ocr_seconds = [], [], 0.0
    replaced: dict[int, list[dict]] = {}
    if "A" in cfg["stages"] and ref:
        for i in suspects(dets, cfg["suspect_factor"]):
            dec = recover_column(engine, img, dets[i], ref, base_params, cfg)
            ocr_seconds += dec["seconds"]
            decisions.append({"stage": "A", "pass1_index": dets[i]["index"], "text": dets[i]["text"],
                              "confidence": dets[i]["confidence"], **{k: v for k, v in dec.items() if k != "candidates"}})
            if dec["accepted"]:
                replaced[i] = [{**c, "source": "pass2", "replaces": dets[i]["index"], "crop": dec["crop"],
                                "params": dec["params"]} for c in dec["candidates"]]
    kept = [d for i, d in enumerate(dets) if i not in replaced]
    for d in kept:
        d.setdefault("source", "pass1")
    new = []
    for i, cands in replaced.items():
        for c in cands:
            if any(overlap_ratio(c["polygon"], k["polygon"]) >= 0.5 for k in kept):
                decisions.append({"stage": "A", "dropped_duplicate": c["text"], "pass1_index": dets[i]["index"]})
                continue
            new.append(c)
    if "B" in cfg["stages"] and ref:
        for d in kept:
            if _chars(d["text"]) <= cfg["short"]["max_chars"] and d["confidence"] < cfg["short"]["max_conf"]:
                dec = reread_short(engine, img, d, ref, base_params, cfg["short"])
                ocr_seconds += dec["seconds"]
                decisions.append({"stage": "B", "pass1_index": d["index"], "old_text": d["text"],
                                  "old_confidence": d["confidence"], **dec})
                if dec["accepted"]:
                    d.update(text=dec["text"], confidence=dec["confidence"], source="pass2_reread",
                             reread={"old_text": decisions[-1]["old_text"], "old_confidence": decisions[-1]["old_confidence"],
                                     "crop": dec["crop"], "zoom": dec["zoom"]})
    final = kept + new
    final.sort(key=lambda d: (center(d["polygon"])[1], center(d["polygon"])[0]))
    for j, d in enumerate(final):
        if "index" in d:
            d["pass1_index"] = d["index"]
        d["index"] = j
    pred = {k: v for k, v in first_pass.items() if k not in ("detections", "num_detections", "experiment")}
    pred["detections"], pred["num_detections"] = final, len(final)
    pred["timing"] = {**first_pass["timing"], "second_pass_seconds": ocr_seconds,
                      "second_pass_total_seconds": time.perf_counter() - t0}
    pred["two_pass"] = {"version": VERSION, "config": cfg, "line_thickness": ref, "decisions": decisions,
                        "suspects": sum(1 for d in decisions if d["stage"] == "A" and "accepted" in d),
                        "accepted": sum(1 for d in decisions if d.get("accepted"))}
    return pred
