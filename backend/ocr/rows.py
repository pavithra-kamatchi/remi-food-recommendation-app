"""Physical receipt-row reconstruction from OCR detections (no semantics, no text changes).

    from ocr.rows import reconstruct, baseline
    layout = reconstruct(prediction)     # adaptive geometric grouping (recommended)
    layout = baseline(prediction)        # vertical-centre proximity, fixed pixel tolerance

Both return {"rows": [...], "assignment": {detection_id: row_id}, ...}. Every detection of the input
belongs to exactly one output row; abnormal tall boxes become their own rows of kind "ambiguous". The
input prediction is never modified. Rows are PHYSICAL printed lines: a two-line item description stays
two rows (semantic grouping is a later step). Ground truth is never used here.

Adaptive algorithm (see docs/rows.md for the derivation)
  1. orientation theta: weighted median of rotated boxes' top-edge angles and of centre-to-centre slopes
     between adjacent same-line axis-aligned boxes; all geometry is expressed in the receipt frame
     (u along text lines, v across them).
  2. text height per box, corrected for axis-aligned boxes around tilted text:
         t = (T cos d - W sin d) / cos 2d        (T, W: box thickness and length; d: text tilt in the box)
     H = median t is the unit of every distance (resolution and font-size independent).
  3. ambiguous tall boxes (vertical and t >= TALL_VERTICAL x, or t >= TALL_ANY x, the median t of the
     horizontal boxes) are kept out of rows.
  4. rows are line models v = a + b u. A new row takes the local slope b0 of the text around it (weighted
     median residual angle of the orientation samples within +-LOCAL_WINDOW_H x H, for perspective and curved
     paper); refits by weighted least squares stay within b0 +- tan MAX_RESIDUAL_TILT. Detections, longest
     first, join the best row whose model they fit:
         |v_d - v_hat(u_d)| / mean(h_d, h_row) <= MAX_OFFSET
         band overlap / min(h_d, h_row)       >= MIN_OVERLAP
         max(h) / min(h)                      <= MAX_HEIGHT_RATIO
         horizontal overlap with every member  < MAX_U_OVERLAP of the shorter
     Testing against the whole row (not a nearest neighbour) prevents transitive chaining across rows. A
     detection fitting two rows almost equally (offsets within COMPETING_MARGIN) is a potential bridge: it is
     attached last, to its best row, without refitting the model, and flagged competing_rows.
  5. reading order: rows by v_hat at the receipt's median u (ambiguous boxes by their top), detections
     within a row by u.
"""

from __future__ import annotations

import copy
import math
import time
from statistics import median

SCHEMA = "receipt-rows/1"
TALL_VERTICAL, TALL_ANY = 2.2, 3.5
MAX_OFFSET, MIN_OVERLAP, MAX_HEIGHT_RATIO, MAX_U_OVERLAP = 0.5, 0.5, 2.5, 0.3
COMPETING_MARGIN, MAX_RESIDUAL_TILT_DEG, MAX_ANGLE_DEG = 0.15, 2.0, 20.0
MIN_ANGLE_SAMPLES = 3
LOCAL_WINDOW_H, MAX_LOCAL_TILT_DEG = 6.0, 8.0
BASELINE_TOLERANCE_PX = 10.0
PARAMS = {"tall_vertical": TALL_VERTICAL, "tall_any": TALL_ANY, "max_offset": MAX_OFFSET,
          "min_overlap": MIN_OVERLAP, "max_height_ratio": MAX_HEIGHT_RATIO, "max_u_overlap": MAX_U_OVERLAP,
          "competing_margin": COMPETING_MARGIN, "max_residual_tilt_deg": MAX_RESIDUAL_TILT_DEG,
          "local_window_h": LOCAL_WINDOW_H, "max_local_tilt_deg": MAX_LOCAL_TILT_DEG}


# --- geometry ------------------------------------------------------------------------------------------------------

def _edge(a, b):
    return math.hypot(b[0] - a[0], b[1] - a[1])


def _angle(poly) -> float:
    (x0, y0), (x1, y1) = poly[0], poly[1]
    return math.atan2(y1 - y0, x1 - x0)


def _axis_aligned(p) -> bool:
    return abs(p[0][1] - p[1][1]) <= 1 and abs(p[0][0] - p[3][0]) <= 1


def _aabb(p):
    xs, ys = [q[0] for q in p], [q[1] for q in p]
    return min(xs), max(xs), min(ys), max(ys)


def orientation_samples(polys) -> list[tuple[float, float, float, float]]:
    """Evidence of the text-line direction, as (angle, weight, x, y) with (x, y) where it was measured:
      * rotated ("free") boxes: the angle of their top edge, weight = edge length;
      * axis-aligned boxes (EasyOCR's usual output, whose edges say nothing about tilt): the slope between
        the centres of a box and its nearest right-hand neighbour on the same line (vertical overlap >= half
        the smaller box, heights within 1.5x, gap <= 3 heights), weight = centre distance."""
    samples, boxes = [], []
    for p in polys:
        if not _axis_aligned(p):
            if _edge(p[0], p[1]) >= 2 * _edge(p[0], p[3]) > 0:
                cx, cy = sum(q[0] for q in p) / 4, sum(q[1] for q in p) / 4
                samples.append((_angle(p), _edge(p[0], p[1]), cx, cy))
        else:
            boxes.append(_aabb(p))
    if boxes:
        hs = median(b[3] - b[2] for b in boxes)
        for a in boxes:
            ha, best = a[3] - a[2], None
            for b in boxes:
                hb = b[3] - b[2]
                if b is a or b[0] < a[1] - 0.3 * hs or b[0] - a[1] > 3 * hs or min(ha, hb) <= 0:
                    continue
                if max(ha, hb) > 1.5 * min(ha, hb):
                    continue
                if min(a[3], b[3]) - max(a[2], b[2]) < 0.5 * min(ha, hb):
                    continue
                if best is None or b[0] < best[0]:
                    best = b
            if best is not None:
                dx = (best[0] + best[1] - a[0] - a[1]) / 2
                dy = (best[2] + best[3] - a[2] - a[3]) / 2
                if dx > 0:
                    samples.append((math.atan2(dy, dx), math.hypot(dx, dy),
                                    (a[0] + a[1] + best[0] + best[1]) / 4, (a[2] + a[3] + best[2] + best[3]) / 4))
    return samples


def _weighted_median(pairs) -> float:
    pairs = sorted(pairs)
    total, acc = sum(w for _, w in pairs), 0.0
    for a, w in pairs:
        acc += w
        if acc >= total / 2:
            return a
    return pairs[-1][0]


def estimate_angle(polys, samples=None) -> float:
    """Global text-line orientation (radians): weighted median of orientation_samples. Fewer than
    MIN_ANGLE_SAMPLES samples -> 0 (not enough evidence). Clipped to +-MAX_ANGLE_DEG."""
    samples = orientation_samples(polys) if samples is None else samples
    if len(samples) < MIN_ANGLE_SAMPLES:
        return 0.0
    lim = math.radians(MAX_ANGLE_DEG)
    return max(-lim, min(lim, _weighted_median([(a, w) for a, w, _, _ in samples])))


def local_slopes(samples, theta, H, window, max_tilt_deg):
    """Residual line slope (dv/du in the receipt frame) as a function of v: the weighted median residual angle
    of the samples within +-window*H of v (>= MIN_ANGLE_SAMPLES of them, else 0), capped at max_tilt_deg.
    Captures perspective and curved paper, where the tilt changes down the receipt."""
    pts = sorted((to_frame((x, y), theta)[1], a - theta, w) for a, w, x, y in samples)
    cap = math.tan(math.radians(max_tilt_deg))

    def at(v):
        near = [(r, w) for pv, r, w in pts if abs(pv - v) <= window * H]
        if H is None or len(near) < MIN_ANGLE_SAMPLES:
            return 0.0
        return max(-cap, min(cap, math.tan(_weighted_median(near))))
    return at


def to_frame(pt, theta):
    c, s = math.cos(theta), math.sin(theta)
    return pt[0] * c + pt[1] * s, -pt[0] * s + pt[1] * c


def from_frame(u, v, theta):
    c, s = math.cos(theta), math.sin(theta)
    return [u * c - v * s, u * s + v * c]


def text_height(poly, theta) -> float:
    """Height of the text inside a box, undoing the inflation of an axis-aligned box around tilted text."""
    T, W = _edge(poly[0], poly[3]), _edge(poly[0], poly[1])
    if not _axis_aligned(poly):
        return T  # a rotated box hugs its text: its thickness is already the text height
    d = abs(theta)  # text tilt inside an axis-aligned box
    if d < math.radians(0.5) or d > math.radians(30):
        return T
    t = (T * math.cos(d) - W * math.sin(d)) / math.cos(2 * d)
    return max(0.3 * T, min(T, t))


class _Box:
    __slots__ = ("i", "id", "det", "u0", "u1", "uc", "vc", "h", "T", "W", "tall")

    def __init__(self, i, det, theta):
        self.i, self.det, self.id = i, det, f"p{det.get('index', i)}"
        uv = [to_frame(p, theta) for p in det["polygon"]]
        self.u0, self.u1 = min(u for u, _ in uv), max(u for u, _ in uv)
        self.uc = (self.u0 + self.u1) / 2
        self.vc = (min(v for _, v in uv) + max(v for _, v in uv)) / 2
        self.T, self.W = _edge(det["polygon"][0], det["polygon"][3]), _edge(det["polygon"][0], det["polygon"][1])
        self.h = text_height(det["polygon"], theta)
        self.tall = False


class _Row:
    def __init__(self, box, prior=0.0):
        self.members = [box]
        self.prior = prior  # local slope of the text lines around the seed (dv/du)
        self.b = prior
        self.a = box.vc - prior * box.uc
        self.h = box.h

    def v_at(self, u):
        return self.a + self.b * u

    def refit(self, max_slope):
        m = self.members
        self.h = median(x.h for x in m)
        if len(m) == 1:
            self.b = self.prior
            self.a = m[0].vc - self.prior * m[0].uc
            return
        w = [x.u1 - x.u0 + 1e-6 for x in m]
        sw = sum(w)
        mu = sum(wi * x.uc for wi, x in zip(w, m)) / sw
        mv = sum(wi * x.vc for wi, x in zip(w, m)) / sw
        suu = sum(wi * (x.uc - mu) ** 2 for wi, x in zip(w, m))
        b = sum(wi * (x.uc - mu) * (x.vc - mv) for wi, x in zip(w, m)) / suu if suu > 1e-9 else 0.0
        self.b = max(self.prior - max_slope, min(self.prior + max_slope, b))
        self.a = mv - self.b * mu


def _u_overlap(a, b) -> float:
    inter = min(a.u1, b.u1) - max(a.u0, b.u0)
    return max(0.0, inter) / max(1e-9, min(a.u1 - a.u0, b.u1 - b.u0))


def _fit(box, row, p) -> float | None:
    """Normalized offset of `box` from `row`'s line model, or None if it is not compatible."""
    hb, hr = box.h, row.h
    if max(hb, hr) / max(1e-9, min(hb, hr)) > p["max_height_ratio"]:
        return None
    vhat = row.v_at(box.uc)
    off = abs(box.vc - vhat) / ((hb + hr) / 2)
    if off > p["max_offset"]:
        return None
    ov = min(box.vc + hb / 2, vhat + hr / 2) - max(box.vc - hb / 2, vhat - hr / 2)
    if ov / min(hb, hr) < p["min_overlap"]:
        return None
    if any(_u_overlap(box, m) > p["max_u_overlap"] for m in row.members):
        return None
    return off


# --- output --------------------------------------------------------------------------------------------------------

def _row_record(kind, members, theta, flags_by_box, order_v):
    members = sorted(members, key=lambda x: (x.u0, x.u1, x.i))
    v0 = min(x.vc - x.h / 2 for x in members) if kind == "row" else min(to_frame(p, theta)[1] for x in members for p in x.det["polygon"])
    v1 = max(x.vc + x.h / 2 for x in members) if kind == "row" else max(to_frame(p, theta)[1] for x in members for p in x.det["polygon"])
    u0, u1 = min(x.u0 for x in members), max(x.u1 for x in members)
    poly = [from_frame(u0, v0, theta), from_frame(u1, v0, theta), from_frame(u1, v1, theta), from_frame(u0, v1, theta)]
    flags = sorted({f for x in members for f in flags_by_box.get(x.id, ())})
    if kind == "ambiguous":
        flags = sorted(set(flags) | {"tall_box"})
    if len(members) > 1 and max(x.h for x in members) / max(1e-9, min(x.h for x in members)) > 2.0:
        flags = sorted(set(flags) | {"mixed_heights"})
    dets = [{"id": x.id, "text": x.det["text"], "confidence": x.det.get("confidence"),
             "source": x.det.get("source", "pass1"), "pass1_index": x.det.get("pass1_index", x.det.get("index")),
             "replaces": x.det.get("replaces"), "polygon": x.det["polygon"]} for x in members]
    confs = [d["confidence"] for d in dets if d["confidence"] is not None]
    return {"kind": kind, "text": " ".join(d["text"] for d in dets), "detection_ids": [d["id"] for d in dets],
            "detections": dets, "polygon": poly, "confidences": confs,
            "mean_confidence": sum(confs) / len(confs) if confs else None,
            "sources": sorted({d["source"] for d in dets}), "flags": flags, "_order": order_v}


def _finish(rows, prediction, algorithm, params, theta, H, t0):
    rows.sort(key=lambda r: r.pop("_order"))
    assignment, order = {}, 0
    for k, r in enumerate(rows):
        r["row_id"], r["reading_order"] = f"r{k}", k
        for d in r["detections"]:
            if d["id"] in assignment:
                raise AssertionError(f"detection {d['id']} assigned twice")
            assignment[d["id"]] = r["row_id"]
            d["reading_order"] = order
            order += 1
    ids = [f"p{d.get('index', i)}" for i, d in enumerate(prediction["detections"])]
    missing = set(ids) - set(assignment)
    if missing:
        raise AssertionError(f"detections not accounted for: {sorted(missing)}")
    return {"schema": SCHEMA, "algorithm": algorithm, "params": params, "image": prediction.get("image", {}).get("id"),
            "angle_deg": math.degrees(theta), "median_text_height": H, "num_detections": len(ids),
            "num_rows": sum(r["kind"] == "row" for r in rows), "num_ambiguous": sum(r["kind"] == "ambiguous" for r in rows),
            "rows": [{"row_id": r.pop("row_id"), "reading_order": r.pop("reading_order"), **r} for r in rows],
            "assignment": assignment, "seconds": time.perf_counter() - t0}


# --- the two algorithms ------------------------------------------------------------------------------------------

def reconstruct(prediction: dict, **overrides) -> dict:
    """Adaptive geometric row grouping (module docstring)."""
    t0 = time.perf_counter()
    p = {**PARAMS, **overrides}
    dets = copy.deepcopy(prediction["detections"])  # the raw prediction stays untouched
    if not dets:
        return _finish([], prediction, "adaptive", p, 0.0, None, t0)
    samples = orientation_samples([d["polygon"] for d in dets])
    theta = estimate_angle(None, samples)
    boxes = [_Box(i, d, theta) for i, d in enumerate(dets)]
    horiz = [b.h for b in boxes if b.W >= b.T]
    ref = median(horiz) if horiz else median(b.h for b in boxes)
    for b in boxes:  # tilt-corrected height, so a long line box around tilted text is not "tall"
        b.tall = (b.T > b.W and b.h >= p["tall_vertical"] * ref) or b.h >= p["tall_any"] * ref
    normal = [b for b in boxes if not b.tall]
    H = median(b.h for b in normal) if normal else None
    max_slope = math.tan(math.radians(p["max_residual_tilt_deg"]))
    slope_at = local_slopes(samples, theta, H, p["local_window_h"], p["max_local_tilt_deg"])
    rows: list[_Row] = []
    flags: dict[str, set] = {}
    deferred = []
    for b in sorted(normal, key=lambda x: (-(x.u1 - x.u0), x.vc, x.u0, x.i)):
        fits = sorted((f, k) for k, r in enumerate(rows) if (f := _fit(b, r, p)) is not None)
        if not fits:
            rows.append(_Row(b, slope_at(b.vc)))
            continue
        if len(fits) > 1 and fits[1][0] - fits[0][0] < p["competing_margin"]:
            deferred.append(b)  # fits two rows about equally: a potential bridge; must not steer either model
            continue
        best = rows[fits[0][1]]
        best.members.append(b)
        best.refit(max_slope)
    for b in deferred:  # attach to the best row under the final models, without refitting; keep the flag
        flags.setdefault(b.id, set()).add("competing_rows")
        fits = sorted((f, k) for k, r in enumerate(rows) if (f := _fit(b, r, p)) is not None)
        if fits:
            rows[fits[0][1]].members.append(b)
        else:
            rows.append(_Row(b, slope_at(b.vc)))
    u_mid = median(b.uc for b in boxes)
    out = [_row_record("row", r.members, theta, flags, (r.v_at(u_mid), min(m.u0 for m in r.members), min(m.i for m in r.members)))
           for r in rows]
    for b in boxes:
        if b.tall:
            vtop = min(to_frame(pt, theta)[1] for pt in b.det["polygon"])
            out.append(_row_record("ambiguous", [b], theta, flags, (vtop, b.u0, b.i)))
    return _finish(out, prediction, "adaptive", p, theta, H, t0)


def baseline(prediction: dict, tolerance_px: float = BASELINE_TOLERANCE_PX) -> dict:
    """Sort by vertical centre; a detection joins the current row if its centre is within `tolerance_px`
    of the row's mean centre, else it starts a new row. No orientation, scale or tall-box handling."""
    t0 = time.perf_counter()
    dets = copy.deepcopy(prediction["detections"])
    boxes = [_Box(i, d, 0.0) for i, d in enumerate(dets)]
    rows, cur = [], []
    for b in sorted(boxes, key=lambda x: (x.vc, x.u0, x.i)):
        if cur and abs(b.vc - sum(x.vc for x in cur) / len(cur)) > tolerance_px:
            rows.append(cur)
            cur = []
        cur.append(b)
    if cur:
        rows.append(cur)
    out = [_row_record("row", r, 0.0, {}, (sum(x.vc for x in r) / len(r), min(x.u0 for x in r), min(x.i for x in r)))
           for r in rows]
    return _finish(out, prediction, "baseline_fixed", {"tolerance_px": tolerance_px}, 0.0,
                   median(b.h for b in boxes) if boxes else None, t0)


def reading_sequence(layout: dict) -> list[str]:
    """Detection ids in reconstructed reading order."""
    return [d["id"] for r in layout["rows"] for d in r["detections"]]
