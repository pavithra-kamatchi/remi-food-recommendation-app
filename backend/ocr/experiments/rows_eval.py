"""Evaluate physical row reconstruction on the selected pipeline's predictions (two-pass stage A, all 40 dev).

Ground truth is used HERE only, after reconstruction (ocr/rows.py never sees it). What each dataset supports:
  CORD        every word carries CORD's physical row_id (complete inside the receipt, except separator
              lines and blurred dontcare areas) -> full row-grouping evaluation.
  UniqueData  line-level, PARTIAL (item / date / total / store lines only; an item box may span two printed
              lines; store logos span several) -> only item/date/total lines that are geometrically single
              lines (thickness <= SINGLE_LINE x the median of the lower half of the image's labelled-line
              thicknesses), and only the detections lying in them.
  SROIE       regions without any row information -> no grouping metrics; descriptive statistics only.

Detection -> ground-truth row assignment (evaluation only)
  CORD        predictions outside the receipt or in dontcare areas are set aside (as in the OCR evaluation).
              A prediction covers a word when the intersection is >= half the word (or, for a prediction
              that is a fragment of a word, >= half the prediction). Covered words from exactly one row ->
              assigned; from several rows -> 'gt_ambiguous' (the detection itself spans rows); only
              separator words or none -> 'unassigned'.
  UniqueData  a prediction's centre is assigned to the eligible line (within its extent along the text) whose
              midline is nearest, measured in that line's thickness, if within 0.75 thickness. The
              annotated line boxes of some receipts overlap each other, so two candidates closer than
              AMBIGUOUS_MARGIN -> 'gt_ambiguous'; no line -> 'unassigned' (unannotated text).
Metrics use assigned detections only; the other categories are reported separately.
"""

from __future__ import annotations

import json
import math
import time
from statistics import median

from ocr import rows as R
from ocr.dataprep.common import OCR_DIR
from ocr.evaluation import metrics
from ocr.evaluation.evaluate import cord_split_predictions, prediction_regions
from ocr.evaluation.matching import clip, polygon_area
from ocr.evaluation.text import normalize

from . import config, report
from .runner import EXP_DIR, Runner, dev_samples

SINGLE_LINE = 1.6
AMBIGUOUS_MARGIN = 0.1
ALGORITHMS = {"baseline_fixed": R.baseline, "adaptive": R.reconstruct}


# --- ground-truth assignment ---------------------------------------------------------------------------------------

def _inter(a, b) -> float:
    pts = clip(a, b)
    return polygon_area(pts) if len(pts) >= 3 else 0.0


def cord_assign(record: dict, prediction: dict) -> tuple[dict, dict]:
    """{pred_id: (gt_row_index, position_in_row) | 'gt_ambiguous' | 'unassigned' | 'ignored'}, and GT row info."""
    segs = {s["id"]: s for s in record["layers"]["segments"]["data"]}
    rows = record["layers"]["rows"]["data"]
    seg_row, seg_pos = {}, {}
    for k, r in enumerate(rows):
        for j, sid in enumerate(r["segment_ids"]):
            seg_row[sid], seg_pos[sid] = k, j
    kept, outside, dont = cord_split_predictions(record, prediction_regions(prediction))
    keep_ids = {p.id for p in kept}
    out = {}
    for d in prediction["detections"]:
        pid = f"p{d['index']}"
        if pid not in keep_ids:
            out[pid] = "ignored"
            continue
        pa = polygon_area(d["polygon"])
        covered = []
        for sid, s in segs.items():
            ia = _inter(d["polygon"], s["polygon"])
            if ia > 0 and (ia >= 0.5 * polygon_area(s["polygon"]) or ia >= 0.5 * pa):
                covered.append(sid)
        rws = {seg_row[s] for s in covered if s in seg_row}
        if len(rws) == 1:
            k = rws.pop()
            out[pid] = (k, min(seg_pos[s] for s in covered if seg_row.get(s) == k))
        elif len(rws) > 1:
            out[pid] = "gt_ambiguous"
        else:
            out[pid] = "unassigned"
    info = [{"text": r["text"], "item": any(lbl.startswith("menu.") for lbl in r.get("labels") or [])} for r in rows]
    return out, {"rows": info}


def _thick(p):
    return math.hypot(p[3][0] - p[0][0], p[3][1] - p[0][1])


def _local(pt, poly):
    """Point in a line polygon's own frame: (u along p0->p1, v along the normal), plus the line's length."""
    (x0, y0), (x1, y1) = poly[0], poly[1]
    L = math.hypot(x1 - x0, y1 - y0) or 1e-9
    ux, uy = (x1 - x0) / L, (y1 - y0) / L
    dx, dy = pt[0] - x0, pt[1] - y0
    return dx * ux + dy * uy, -dx * uy + dy * ux, L


def single_line_reference(thicknesses) -> float:
    """Median of the lower half of the labelled-line thicknesses. The plain median is not enough: on a receipt
    where most item boxes also cover a 'qty @ price' line (uniquedata-09) it falls between the one-line and
    two-line modes and lets two-line boxes through."""
    t = sorted(thicknesses)
    return median(t[: (len(t) + 1) // 2])


def uniquedata_assign(record: dict, prediction: dict) -> tuple[dict, dict]:
    segs = [s for s in record["layers"]["segments"]["data"] if s["label"] in ("item", "total", "date_time")]
    if not segs:
        return {f"p{d['index']}": "unassigned" for d in prediction["detections"]}, {"rows": []}
    ref = single_line_reference([_thick(s["polygon"]) for s in segs])
    lines = [s for s in segs if _thick(s["polygon"]) <= SINGLE_LINE * ref]
    # GT reading order: by centre across the median GT line direction (evaluation-only geometry)
    ang = median(math.atan2(s["polygon"][1][1] - s["polygon"][0][1], s["polygon"][1][0] - s["polygon"][0][0]) for s in lines)
    def vpos(s):
        cx = sum(p[0] for p in s["polygon"]) / 4
        cy = sum(p[1] for p in s["polygon"]) / 4
        return -cx * math.sin(ang) + cy * math.cos(ang)
    lines.sort(key=vpos)
    out = {}
    for d in prediction["detections"]:
        cx = sum(p[0] for p in d["polygon"]) / 4
        cy = sum(p[1] for p in d["polygon"]) / 4
        hits = []
        for k, s in enumerate(lines):
            u, v, L = _local((cx, cy), s["polygon"])
            t = _thick(s["polygon"])
            dist = abs(v - t / 2) / t  # distance from the line's midline, in line thicknesses
            if 0 <= u <= L and dist <= 0.75:
                hits.append((dist, k, u))
        hits.sort()
        pid = f"p{d['index']}"
        if not hits:
            out[pid] = "unassigned"
        elif len(hits) > 1 and hits[1][0] - hits[0][0] < AMBIGUOUS_MARGIN:
            out[pid] = "gt_ambiguous"
        else:
            out[pid] = (hits[0][1], hits[0][2])
    info = [{"text": s["text"], "item": s["label"] == "item", "label": s["label"]} for s in lines]
    return out, {"rows": info, "excluded_multiline": len(segs) - len(lines)}


# --- metrics -------------------------------------------------------------------------------------------------------

def evaluate_layout(layout: dict, assign: dict, gt: dict) -> dict:
    seq = R.reading_sequence(layout)
    pos = {pid: k for k, pid in enumerate(seq)}
    prow = layout["assignment"]
    kind = {d["id"]: r["kind"] for r in layout["rows"] for d in r["detections"]}
    A = {pid: a for pid, a in assign.items() if isinstance(a, tuple)}
    ids = sorted(A, key=lambda x: int(x[1:]))
    tp = fp = fn = 0
    inter_ok = inter_n = intra_ok = intra_n = same_ok = same_n = 0
    for i in range(len(ids)):
        for j in range(i + 1, len(ids)):
            a, b = ids[i], ids[j]
            same_gt, same_pred = A[a][0] == A[b][0], prow[a] == prow[b]
            tp += same_gt and same_pred
            fp += same_pred and not same_gt
            fn += same_gt and not same_pred
            if not same_gt:
                inter_n += 1
                inter_ok += (pos[a] < pos[b]) == (A[a][0] < A[b][0])
            elif A[a][1] != A[b][1]:
                ok = (pos[a] < pos[b]) == (A[a][1] < A[b][1])
                intra_n += 1
                intra_ok += ok
                if same_pred:  # order inside one reconstructed row, separate from the effect of splits
                    same_n += 1
                    same_ok += ok
    by_pred, by_gt = {}, {}
    for pid in ids:
        by_pred.setdefault(prow[pid], set()).add(A[pid][0])
        by_gt.setdefault(A[pid][0], set()).add(prow[pid])
    merged = [r for r, g in by_pred.items() if len(g) > 1]
    gt_multi = [g for g in by_gt if sum(1 for pid in ids if A[pid][0] == g) >= 2]
    split = [g for g in gt_multi if len(by_gt[g]) > 1]
    rows_by_id = {r["row_id"]: r for r in layout["rows"]}
    frag_items = [g for g in gt_multi if gt["rows"][g]["item"]]
    rebuilt = [g for g in frag_items if len(by_gt[g]) == 1 and len(by_pred[next(iter(by_gt[g]))]) == 1]
    # item-row text: the predicted row holding most of the line's assigned detections vs the GT line text
    cer = metrics.ErrorCounts(0, 0, 0)
    for g, info in enumerate(gt["rows"]):
        if not info["item"] or g not in by_gt:
            continue
        members = [pid for pid in ids if A[pid][0] == g]
        best = max(by_gt[g], key=lambda r: (sum(prow[p] == r for p in members), -rows_by_id[r]["reading_order"]))
        cer = cer + metrics.char_errors(normalize(info["text"], "normalized"), normalize(rows_by_id[best]["text"], "normalized"))
    counts = {"assigned": len(ids), **{c: sum(1 for a in assign.values() if a == c)
                                       for c in ("gt_ambiguous", "unassigned", "ignored")},
              "assigned_flagged_tall": sum(kind[p] == "ambiguous" for p in ids),
              "gt_ambiguous_flagged_tall": sum(kind[p] == "ambiguous" for p, a in assign.items() if a == "gt_ambiguous")}
    return {"tp": tp, "fp": fp, "fn": fn, "inter_ok": inter_ok, "inter_n": inter_n, "intra_ok": intra_ok,
            "intra_n": intra_n, "same_row_ok": same_ok, "same_row_n": same_n, "merged_rows": len(merged), "gt_rows_with_2plus": len(gt_multi), "split_rows": len(split),
            "fragmented_item_lines": len(frag_items), "rebuilt_item_lines": len(rebuilt),
            "item_row_chars": cer.to_dict(), "counts": counts}


def _rate(a, b):
    return a / b if b else None


def summarize(rows: list[dict]) -> dict:
    s = {k: sum(r[k] for r in rows) for k in ("tp", "fp", "fn", "inter_ok", "inter_n", "intra_ok", "intra_n",
                                             "same_row_ok", "same_row_n",
                                             "merged_rows", "gt_rows_with_2plus", "split_rows",
                                             "fragmented_item_lines", "rebuilt_item_lines")}
    c = {k: sum(r["counts"][k] for r in rows) for k in rows[0]["counts"]} if rows else {}
    p, rcl = _rate(s["tp"], s["tp"] + s["fp"]), _rate(s["tp"], s["tp"] + s["fn"])
    cer = metrics.ErrorCounts(0, 0, 0)
    for r in rows:
        x = r["item_row_chars"]
        cer = cer + metrics.ErrorCounts(x["distance"], x["ref_len"], x["hyp_len"])
    return {**s, "precision": p, "recall": rcl, "f1": None if not p or not rcl else 2 * p * rcl / (p + rcl),
            "reading_order_inter_row": _rate(s["inter_ok"], s["inter_n"]),
            "reading_order_within_row": _rate(s["intra_ok"], s["intra_n"]),
            "reading_order_within_predicted_row": _rate(s["same_row_ok"], s["same_row_n"]),
            "reading_order_all": _rate(s["inter_ok"] + s["intra_ok"], s["inter_n"] + s["intra_n"]),
            "split_rate": _rate(s["split_rows"], s["gt_rows_with_2plus"]),
            "item_lines_rebuilt_rate": _rate(s["rebuilt_item_lines"], s["fragmented_item_lines"]),
            "item_row_text_cer": cer.rate, "counts": c}


# --- driver --------------------------------------------------------------------------------------------------------

def pipeline_predictions(runner: Runner, samples) -> dict:
    """The selected pipeline's predictions (two-pass stage A), from cache where available."""
    from . import two_pass_run

    out = {}
    for s in samples:
        ctrl, _ = runner.predict(config.SELECTED, config.SELECTED_OVERRIDES, s)
        out[s["id"]], how = two_pass_run.predict(runner, "two_pass_A", two_pass_run.VARIANTS["two_pass_A"], s, ctrl)
    return out


def run(out_dir, visual_ids) -> dict:
    samples = dev_samples(None)
    runner = Runner("cpu")
    preds = pipeline_predictions(runner, samples)
    results = {a: {"per_image": {}, "layouts": {}} for a in ALGORITHMS}
    for s in samples:
        pred = preds[s["id"]]
        frozen = json.dumps(pred, sort_keys=True, default=str)
        record = json.loads((OCR_DIR / s["annotation_file"]).read_text())
        for name, fn in ALGORITHMS.items():
            t0 = time.perf_counter()
            layout = fn(pred)
            secs = time.perf_counter() - t0
            results[name]["layouts"][s["id"]] = layout
            row = {"dataset": s["dataset"], "seconds": secs, "rows": layout["num_rows"],
                   "ambiguous": layout["num_ambiguous"], "detections": layout["num_detections"],
                   "angle_deg": layout["angle_deg"],
                   "flags": sum(len(r["flags"]) for r in layout["rows"])}
            if s["dataset"] in ("cord", "uniquedata"):  # ground truth read only now, after reconstruction
                assign, gt = (cord_assign if s["dataset"] == "cord" else uniquedata_assign)(record, pred)
                row["eval"] = evaluate_layout(layout, assign, gt)
            results[name]["per_image"][s["id"]] = row
        assert json.dumps(pred, sort_keys=True, default=str) == frozen, "raw prediction was modified"
    summary = {}
    for name, r in results.items():
        summary[name] = {}
        for ds in ("cord", "uniquedata", "sroie"):
            rows = [x for x in r["per_image"].values() if x["dataset"] == ds]
            d = {"images": len(rows), "detections": sum(x["detections"] for x in rows),
                 "rows": sum(x["rows"] for x in rows), "ambiguous_rows": sum(x["ambiguous"] for x in rows),
                 "latency_ms_mean": 1000 * sum(x["seconds"] for x in rows) / len(rows),
                 "latency_ms_max": 1000 * max(x["seconds"] for x in rows)}
            ev = [x["eval"] for x in rows if "eval" in x]
            if ev:
                d.update(summarize(ev))
            summary[name][ds] = d
    md = markdown(summary)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "comparison.md").write_text(md)
    report.write_json(out_dir / "comparison.json", summary)
    for name, r in results.items():
        report.write_json(out_dir / name / "per_image.json", r["per_image"])
        report.write_json(out_dir / name / "layouts.json", r["layouts"])
    for s in samples:
        if s["id"] in visual_ids:
            draw_comparison(preds[s["id"]], {n: r["layouts"][s["id"]] for n, r in results.items()},
                            out_dir / "visualizations" / f"{s['id']}.jpg")
    print(md)
    print(f"predictions run: {runner.ran}, reused: {runner.reused}")
    return summary


def _p(x):
    return "n/a" if x is None else f"{100 * x:.1f}%"


def markdown(summary: dict) -> str:
    L = ["# Physical row reconstruction: baseline vs adaptive (40 dev receipts, two-pass stage A predictions)", ""]
    for ds in ("cord", "uniquedata"):
        L += [f"## {ds}", "", "| Metric | " + " | ".join(summary) + " |", "|---" * (len(summary) + 1) + "|"]
        rowsdef = [("pairwise precision", "precision", _p), ("pairwise recall", "recall", _p), ("pairwise F1", "f1", _p),
                   ("merged rows (pred rows mixing GT rows)", "merged_rows", str),
                   ("split rows / GT rows with >= 2 assigned detections", None, None),
                   ("reading order: between rows", "reading_order_inter_row", _p),
                   ("reading order: within GT rows", "reading_order_within_row", _p),
                   ("  of which, pairs in one predicted row", None, None),
                   ("fragmented item lines rebuilt exactly", None, None),
                   ("item-row text CER (row vs GT line)", "item_row_text_cer", _p),
                   ("rows / ambiguous (tall) rows", None, None), ("latency ms/receipt (mean / max)", None, None)]
        for label, key, f in rowsdef:
            vals = []
            for a in summary:
                s = summary[a][ds]
                if label.startswith("split"):
                    vals.append(f"{s['split_rows']} / {s['gt_rows_with_2plus']} ({_p(s['split_rate'])})")
                elif label.startswith("fragmented"):
                    vals.append(f"{s['rebuilt_item_lines']} / {s['fragmented_item_lines']} ({_p(s['item_lines_rebuilt_rate'])})")
                elif label.startswith("  of which"):
                    vals.append(f"{s['same_row_ok']} / {s['same_row_n']} ({_p(s['reading_order_within_predicted_row'])})")
                elif label.startswith("rows /"):
                    vals.append(f"{s['rows']} / {s['ambiguous_rows']}")
                elif label.startswith("latency"):
                    vals.append(f"{s['latency_ms_mean']:.1f} / {s['latency_ms_max']:.1f}")
                else:
                    vals.append(f(s.get(key)))
            L.append(f"| {label} | " + " | ".join(vals) + " |")
        c = summary["adaptive"][ds]["counts"]
        L += ["", f"Detections: {summary['adaptive'][ds]['detections']}; assigned to one GT row {c['assigned']}; "
                  f"spanning several GT rows (gt_ambiguous) {c['gt_ambiguous']}; unassigned {c['unassigned']}; "
                  f"set aside (outside receipt / dontcare) {c['ignored']}. Adaptive flagged as tall: "
                  f"{c['assigned_flagged_tall']} of the assigned, {c['gt_ambiguous_flagged_tall']} of the gt_ambiguous.", ""]
    L += ["## sroie (no row ground truth: descriptive only)", "", "| | " + " | ".join(summary) + " |", "|---" * (len(summary) + 1) + "|"]
    for label, k in (("detections", "detections"), ("rows", "rows"), ("ambiguous rows", "ambiguous_rows")):
        L.append(f"| {label} | " + " | ".join(str(summary[a]["sroie"][k]) for a in summary) + " |")
    L.append("| latency ms/receipt (mean) | " + " | ".join(f"{summary[a]['sroie']['latency_ms_mean']:.1f}" for a in summary) + " |")
    return "\n".join(L) + "\n"


# --- visualization -------------------------------------------------------------------------------------------------

PALETTE = [(0, 114, 178), (230, 159, 0), (0, 158, 115), (204, 121, 167), (86, 180, 233), (213, 94, 0), (120, 120, 120)]


def draw_layout(pred: dict, layout: dict, title: str, max_side: int = 900):
    from PIL import Image, ImageDraw, ImageFont

    from ocr.visualize import _content_box

    with Image.open(pred["image"]["path"]) as im:
        im = im.convert("RGB")
    x0, y0, x1, y1 = _content_box(pred, None, im.width, im.height)
    im = im.crop((x0, y0, x1, y1))
    sc = min(1.0, max_side / max(im.size))
    im = im.resize((round(im.width * sc), round(im.height * sc)))
    ov = Image.new("RGBA", im.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    f = ImageFont.load_default(size=max(10, im.height // 70))
    tf = lambda pts: [((x - x0) * sc, (y - y0) * sc) for x, y in pts]  # noqa: E731
    for r in layout["rows"]:
        if r["kind"] == "ambiguous":
            d.polygon(tf(r["polygon"]), outline=(220, 30, 30, 255), width=3)
            continue
        col = PALETTE[r["reading_order"] % len(PALETTE)]
        d.polygon(tf(r["polygon"]), fill=col + (60,), outline=col + (255,), width=2)
        for det in r["detections"]:
            d.polygon(tf(det["polygon"]), outline=col + (200,), width=1)
        px, py = tf([r["polygon"][0]])[0]
        d.text((max(0, px - 4), py), str(r["reading_order"]), fill=col + (255,), font=f, anchor="ra")
    img = Image.alpha_composite(im.convert("RGBA"), ov).convert("RGB")
    head = Image.new("RGB", (img.width, f.size + 12), "white")
    ImageDraw.Draw(head).text((6, 5), title, fill="black", font=f)
    out = Image.new("RGB", (img.width, img.height + head.height), "white")
    out.paste(head, (0, 0))
    out.paste(img, (0, head.height))
    return out


def draw_comparison(pred, layouts: dict, path):
    from PIL import Image

    panels = [draw_layout(pred, l, f"{n}: {l['num_rows']} rows, {l['num_ambiguous']} ambiguous (red)")
              for n, l in layouts.items()]
    out = Image.new("RGB", (sum(p.width for p in panels) + 8 * (len(panels) - 1), max(p.height for p in panels)), (200, 200, 200))
    x = 0
    for p in panels:
        out.paste(p, (x, 0))
        x += p.width + 8
    path.parent.mkdir(parents=True, exist_ok=True)
    out.save(path, quality=88)
