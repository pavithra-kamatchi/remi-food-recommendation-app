"""Evaluate receipt parsing (rule-based baseline vs contextual parser) on the 40 development receipts.

Input for both parsers: the selected pipeline's cached predictions (image input + EasyOCR min_size=5,
mag_ratio=1.5 + two-pass stage A), reconstructed with rows.reconstruct. Ground truth is read only after parsing.

What each dataset supports (inspected in its annotation layers):
  CORD        complete item list: printed name, quantity text, unit price text (some), line total text; complete
              receipt fields (subtotal, tax, total, payment). -> item detection, names, quantities, prices,
              metadata.
  UniqueData  item line boxes with the transcribed line only (no separate name, quantity or price), coverage not
              verified on every receipt; total line, store name, date. -> item detection by position (recall;
              precision is a lower bound), and DERIVED fields taken mechanically from the transcription: the line
              total (its last amount that is not a unit price after '@') and an explicit 'N @' quantity.
              No name metrics (the transcription includes codes and prices; deriving a name would mean parsing
              the ground truth with a parser).
  SROIE       no items; store name, date, total. -> metadata only, and qualitative item output.
  Food / non-food: no dataset labels it -> not evaluated.

Matching (one-to-one): a predicted item and an annotated item share evidence when the prediction's detections
cover the annotation's words (CORD: intersection >= half the word or half the detection) or lie inside the
annotated item box (UniqueData: detection centre inside). Pairs are chosen by maximum shared evidence
(Hungarian assignment, scipy), and a pair needs at least one shared word/detection.
"""

from __future__ import annotations

import json
import re
import time

import numpy as np
from scipy.optimize import linear_sum_assignment

from ocr import rows as R
from ocr.dataprep.common import OCR_DIR
from ocr.evaluation import metrics
from ocr.evaluation.evaluate import cord_split_predictions, prediction_regions
from ocr.evaluation.matching import point_in_polygon, polygon_area
from ocr.evaluation.text import normalize
from ocr.parsing import parse, parse_baseline

from . import report
from .rows_eval import _inter, pipeline_predictions
from .runner import Runner, dev_samples

PARSERS = {"baseline_rules": parse_baseline, "contextual": parse}


# --- ground-truth helpers (evaluation only) -------------------------------------------------------------------------

def gt_amount(text: str | None) -> float | None:
    """A printed amount from a ground-truth transcription: '24.000' (IDR) -> 24000, '$8.20' -> 8.2, '2.00-' -> -2."""
    if not text:
        return None
    m = re.findall(r"-?\d[\d.,]*", text)
    if not m:
        return None
    s = m[-1].strip(".,")
    neg = s.startswith("-") or text.strip().endswith("-")
    s = s.lstrip("-")
    if re.search(r"[.,]\d{2}$", s) and not re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+", s):
        v = float(re.sub(r"[.,]", "", s[:-3]) + "." + s[-2:])
    else:
        v = float(re.sub(r"[.,]", "", s))
    return -v if neg else v


def gt_quantity(text: str | None) -> float | None:
    m = re.search(r"\d+(?:[.,]\d+)?", text or "")
    return float(m.group(0).replace(",", ".")) if m else None


def derived_line_total(text_raw: str) -> float | None:
    """Last amount of a transcribed item line that is not a unit price ('@ 0.49', '0.29/EA')."""
    cands = [m for m in re.finditer(r"(?<![\d@])-?\$?(\d+[.,]\d{2})(?!\d)(-?)", text_raw)
             if not re.search(r"@\s*\$?$", text_raw[:m.start()]) and not text_raw[m.end():].lstrip().startswith("/")]
    if not cands:
        return None
    m = cands[-1]
    v = float(m.group(1).replace(",", "."))
    return -v if m.group(2) == "-" or m.group(0).startswith("-") else v


def derived_quantity(text_raw: str) -> float | None:
    m = re.search(r"(?<![\d.])(\d+(?:\.\d+)?)\s*(?:EA|LB|KG)?\s*@", text_raw, re.I)
    return float(m.group(1)) if m else None


def _same(a, b, grouped: bool) -> bool:
    return a is not None and b is not None and abs(a - b) <= (0.5 if grouped else 0.005)


def _hungarian(score: np.ndarray) -> list[tuple[int, int]]:
    if score.size == 0:
        return []
    r, c = linear_sum_assignment(-score)
    return [(i, j) for i, j in zip(r, c) if score[i, j] > 0]


# --- per dataset ---------------------------------------------------------------------------------------------------

def cord_gt(record, prediction):
    segs = {s["id"]: s for s in record["layers"]["segments"]["data"]}
    kept, _, _ = cord_split_predictions(record, prediction_regions(prediction))
    keep = {p.id for p in kept}
    det_segs = {}
    for d in prediction["detections"]:
        pid = f"p{d['index']}"
        if pid not in keep:
            continue
        pa = polygon_area(d["polygon"])
        det_segs[pid] = {sid for sid, s in segs.items()
                         if (ia := _inter(d["polygon"], s["polygon"])) > 0
                         and (ia >= 0.5 * polygon_area(s["polygon"]) or ia >= 0.5 * pa)}
    items = record["layers"]["items"]["data"]
    field_segs = {sid for f in record["layers"]["fields"]["data"] for sid in f.get("segment_ids") or []}
    return items, det_segs, field_segs


def eval_cord(result, record, prediction) -> dict:
    items, det_segs, field_segs = cord_gt(record, prediction)
    preds = result["items"]
    ps = [set().union(*[det_segs.get(d, set()) for d in p["source"]["detection_ids"]]) for p in preds]
    score = np.array([[len(ps[i] & set(g["segment_ids"])) for g in items] for i in range(len(preds))], dtype=float) \
        if preds and items else np.zeros((len(preds), len(items)))
    pairs = _hungarian(score)
    out = {"gt_items": len(items), "pred_items": len(preds), "pred_confident": sum(p["status"] == "item" for p in preds),
           "matched": len(pairs), "matched_confident": sum(preds[i]["status"] == "item" for i, _ in pairs),
           "fields": {k: {"correct": 0, "wrong": 0, "missing": 0, "undetected": 0, "gt": 0} for k in ("quantity", "unit_price", "line_total")},
           "name_chars": metrics.ErrorCounts(0, 0, 0), "name_chars_e2e": metrics.ErrorCounts(0, 0, 0),
           "name_exact": 0, "unknown": {"quantity_not_observed": 0, "no_price": 0, "food_unknown": 0,
                                        "review_required": 0, "uncertain": 0}}
    matched_gt = {j for _, j in pairs}
    for i, j in pairs:
        p, g = preds[i], items[j]
        ref, hyp = normalize(g["name_raw"] or "", "normalized"), normalize(p["name_raw"], "normalized")
        ec = metrics.char_errors(ref, hyp)
        out["name_chars"] = out["name_chars"] + ec
        out["name_chars_e2e"] = out["name_chars_e2e"] + ec
        out["name_exact"] += ref == hyp
        q_gt, q_p = gt_quantity(g["quantity"]["text"] if g.get("quantity") else None), \
            (p["quantity"]["value"] if p["quantity"]["observed"] else None)
        up_gt, up_p = gt_amount(g.get("unit_price_text")), (p["unit_price"]["value"] if p["unit_price"] else None)
        lt_gt, lt_p = gt_amount(g.get("line_total_text")), (p["line_total"]["value"] if p["line_total"] else None)
        outcome = {}
        for k, a, b in (("quantity", q_gt, q_p), ("unit_price", up_gt, up_p), ("line_total", lt_gt, lt_p)):
            if a is None:
                continue
            f = out["fields"][k]
            f["gt"] += 1
            outcome[k] = "correct" if _same(a, b, k != "quantity") else ("missing" if b is None else "wrong")
            f[outcome[k]] += 1
        out.setdefault("pairs", []).append({"pred": i, "gt": j, "fields": outcome})
        u = out["unknown"]
        u["quantity_not_observed"] += not p["quantity"]["observed"]
        u["no_price"] += p["line_total"] is None
        u["food_unknown"] += p["food"]["class"] == "unknown"
        u["review_required"] += p["review_required"]
        u["uncertain"] += p["status"] == "uncertain"
    for j, g in enumerate(items):  # end-to-end: unmatched annotated items count as entirely missed
        if j not in matched_gt:
            ref = normalize(g["name_raw"] or "", "normalized")
            out["name_chars_e2e"] = out["name_chars_e2e"] + metrics.ErrorCounts(len(ref), len(ref), 0)
            for k, v in (("quantity", gt_quantity(g["quantity"]["text"] if g.get("quantity") else None)),
                         ("unit_price", gt_amount(g.get("unit_price_text"))), ("line_total", gt_amount(g.get("line_total_text")))):
                if v is not None:
                    out["fields"][k]["gt"] += 1
                    out["fields"][k]["undetected"] += 1
    matched_pred = {i for i, _ in pairs}
    fp = [p for i, p in enumerate(preds) if i not in matched_pred]
    out["false_items_on_receipt_fields"] = sum(bool(ps[i] & field_segs) for i, p in enumerate(preds) if i not in matched_pred)
    out["false_items"] = [{"name": p["name_raw"], "status": p["status"], "rows": p["source"]["row_ids"]} for p in fp]
    out["missed_items"] = [items[j]["name_raw"] for j in range(len(items)) if j not in matched_gt]
    out["name_chars"], out["name_chars_e2e"] = out["name_chars"].to_dict(), out["name_chars_e2e"].to_dict()
    return out


def eval_uniquedata(result, record, prediction) -> dict:
    segs = record["layers"]["segments"]["data"]
    by_id = {s["id"]: s for s in segs}
    items = record["layers"]["items"]["data"]
    gt_polys = [[by_id[sid]["polygon"] for sid in it["segment_ids"]] for it in items]
    other = [s for s in segs if s["label"] in ("total", "date_time", "shop")]
    centre = {f"p{d['index']}": (sum(p[0] for p in d["polygon"]) / 4, sum(p[1] for p in d["polygon"]) / 4)
              for d in prediction["detections"]}
    preds = result["items"]

    def inside(pid, polys):
        x, y = centre[pid]
        return any(point_in_polygon(x, y, p) for p in polys)
    score = np.array([[sum(inside(d, gp) for d in p["source"]["detection_ids"]) for gp in gt_polys] for p in preds],
                     dtype=float) if preds and items else np.zeros((len(preds), len(items)))
    pairs = _hungarian(score)
    out = {"gt_items": len(items), "pred_items": len(preds), "pred_confident": sum(p["status"] == "item" for p in preds),
           "matched": len(pairs), "matched_confident": sum(preds[i]["status"] == "item" for i, _ in pairs),
           "fields": {k: {"correct": 0, "wrong": 0, "missing": 0, "undetected": 0, "gt": 0} for k in ("line_total_derived", "quantity_derived")},
           "unknown": {"quantity_not_observed": 0, "no_price": 0, "food_unknown": 0, "review_required": 0, "uncertain": 0}}
    matched_gt = {j for _, j in pairs}
    for i, j in pairs:
        p, g = preds[i], items[j]
        for k, a, b in (("line_total_derived", derived_line_total(g["text_raw"]), p["line_total"]["value"] if p["line_total"] else None),
                        ("quantity_derived", derived_quantity(g["text_raw"]), p["quantity"]["value"] if p["quantity"]["observed"] else None)):
            if a is None:
                continue
            f = out["fields"][k]
            f["gt"] += 1
            o = "correct" if _same(a, b, False) else ("missing" if b is None else "wrong")
            f[o] += 1
            out.setdefault("pairs_fields", {}).setdefault(i, {})[k] = o
        u = out["unknown"]
        u["quantity_not_observed"] += not p["quantity"]["observed"]
        u["no_price"] += p["line_total"] is None
        u["food_unknown"] += p["food"]["class"] == "unknown"
        u["review_required"] += p["review_required"]
        u["uncertain"] += p["status"] == "uncertain"
    for j, g in enumerate(items):
        if j not in matched_gt:
            for k, v in (("line_total_derived", derived_line_total(g["text_raw"])), ("quantity_derived", derived_quantity(g["text_raw"]))):
                if v is not None:
                    out["fields"][k]["gt"] += 1
                    out["fields"][k]["undetected"] += 1
    out["pairs"] = [{"pred": i, "gt": j, "fields": out.get("pairs_fields", {}).get(i, {})} for i, j in pairs]
    out.pop("pairs_fields", None)
    matched_pred = {i for i, _ in pairs}
    fp = [(i, p) for i, p in enumerate(preds) if i not in matched_pred]
    out["false_items_on_receipt_fields"] = sum(any(inside(d, [s["polygon"] for s in other]) for d in p["source"]["detection_ids"])
                                               for _, p in fp)
    out["false_items"] = [{"name": p["name_raw"], "status": p["status"], "rows": p["source"]["row_ids"]} for _, p in fp]
    out["missed_items"] = [items[j]["text_raw"] for j in range(len(items)) if j not in matched_gt]
    return out


def eval_metadata(result, record, dataset) -> dict:
    """Receipt fields from the contextual parser (the baseline extracts none)."""
    meta = result.get("metadata") or {}
    fields = {f["key"]: f for f in (record["layers"].get("fields") or {}).get("data", [])}
    out = {}
    grouped = result["number_style"] == "grouped"
    gt_total = fields.get("total") or fields.get("total_line")
    if gt_total:
        v = gt_amount(gt_total["text"])
        out["total"] = _same(v, meta.get("total", {}).get("value"), grouped) if v is not None else None
    if dataset == "cord":
        for k in ("subtotal", "tax"):
            if k in fields:
                out[k] = _same(gt_amount(fields[k]["text"]), meta.get(k, {}).get("value"), True)
    if dataset == "sroie" and "date" in fields:
        norm = lambda s: re.sub(r"[^0-9A-Z]", "", (s or "").upper())  # noqa: E731
        out["date"] = norm(fields["date"]["text"]) == norm(meta.get("date", {}).get("text"))
    if "store_name" in fields:
        ref = normalize(fields["store_name"]["text"], "normalized")
        hyp = normalize(meta.get("store_name", {}).get("text", ""), "normalized")
        out["store_name_chars"] = metrics.char_errors(ref, hyp).to_dict()
    return out


# --- driver --------------------------------------------------------------------------------------------------------

def _sum_fields(rows, key):
    acc = {}
    for r in rows:
        for k, v in r[key].items():
            a = acc.setdefault(k, {kk: 0 for kk in v})
            for kk, x in v.items():
                a[kk] += x
    return acc


def _rate(a, b):
    return a / b if b else None


def summarize(rows: list[dict]) -> dict:
    s = {k: sum(r[k] for r in rows) for k in ("gt_items", "pred_items", "pred_confident", "matched", "matched_confident",
                                             "false_items_on_receipt_fields")}
    p, rc = _rate(s["matched"], s["pred_items"]), _rate(s["matched"], s["gt_items"])
    s.update(precision=p, recall=rc, f1=None if not p or not rc else 2 * p * rc / (p + rc),
             precision_confident=_rate(s["matched_confident"], s["pred_confident"]),
             recall_confident=_rate(s["matched_confident"], s["gt_items"]))
    s["fields"] = {k: {**v, "accuracy_given_detected": _rate(v["correct"], v["gt"] - v["undetected"]),
                       "end_to_end": _rate(v["correct"], v["gt"])} for k, v in _sum_fields(rows, "fields").items()}
    s["unknown"] = {k: sum(r["unknown"][k] for r in rows) for k in rows[0]["unknown"]} if rows else {}
    if "name_chars" in rows[0]:
        nc = [metrics.ErrorCounts(r["name_chars"]["distance"], r["name_chars"]["ref_len"], r["name_chars"]["hyp_len"]) for r in rows]
        ne = [metrics.ErrorCounts(r["name_chars_e2e"]["distance"], r["name_chars_e2e"]["ref_len"], r["name_chars_e2e"]["hyp_len"]) for r in rows]
        s["name_cer_given_detected"] = sum(nc, metrics.ErrorCounts(0, 0, 0)).rate
        s["name_cer_end_to_end"] = sum(ne, metrics.ErrorCounts(0, 0, 0)).rate
        s["name_exact_given_detected"] = _rate(sum(r["name_exact"] for r in rows), s["matched"])
        s["name_exact_end_to_end"] = _rate(sum(r["name_exact"] for r in rows), s["gt_items"])
    return s


def run(out_dir) -> dict:
    samples = dev_samples(None)
    runner = Runner("cpu")
    preds = pipeline_predictions(runner, samples)
    per = {n: {} for n in PARSERS}
    for s in samples:
        pred = preds[s["id"]]
        layout = R.reconstruct(pred)
        frozen = json.dumps(layout, sort_keys=True, default=str)
        record = json.loads((OCR_DIR / s["annotation_file"]).read_text())
        for name, fn in PARSERS.items():
            t0 = time.perf_counter()
            res = fn(layout)
            secs = time.perf_counter() - t0
            row = {"dataset": s["dataset"], "seconds": secs, "rows_seconds": layout["seconds"], "result": res}
            if s["dataset"] == "cord":  # ground truth read only now, after parsing
                row["items_eval"] = eval_cord(res, record, pred)
            elif s["dataset"] == "uniquedata":
                row["items_eval"] = eval_uniquedata(res, record, pred)
            if name == "contextual":
                row["metadata_eval"] = eval_metadata(res, record, s["dataset"])
            per[name][s["id"]] = row
        assert json.dumps(layout, sort_keys=True, default=str) == frozen, "layout was modified by a parser"
    summary = {}
    for name, rr in per.items():
        summary[name] = {}
        for ds in ("cord", "uniquedata", "sroie"):
            rows = [r for r in rr.values() if r["dataset"] == ds]
            d = {"receipts": len(rows), "latency_ms_mean": 1000 * sum(r["seconds"] for r in rows) / len(rows),
                 "latency_ms_max": 1000 * max(r["seconds"] for r in rows),
                 "items_emitted": sum(len(r["result"]["items"]) for r in rows),
                 "items_confident": sum(r["result"]["num_items"] for r in rows),
                 "items_review": sum(r["result"]["num_review"] for r in rows)}
            ev = [r["items_eval"] for r in rows if "items_eval" in r]
            if ev:
                d["items"] = summarize(ev)
            md = [r["metadata_eval"] for r in rows if "metadata_eval" in r]
            if md:
                meta = {}
                for k in ("total", "subtotal", "tax", "date"):
                    vals = [m[k] for m in md if m.get(k) is not None]
                    if vals:
                        meta[k] = {"correct": sum(vals), "n": len(vals)}
                sc = [m["store_name_chars"] for m in md if "store_name_chars" in m]
                if sc:
                    meta["store_name_cer"] = sum(x["distance"] for x in sc) / max(1, sum(x["ref_len"] for x in sc))
                d["metadata"] = meta
            summary[name][ds] = d
    md = markdown(summary)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "comparison.md").write_text(md)
    report.write_json(out_dir / "comparison.json", summary)
    for name, rr in per.items():
        report.write_json(out_dir / name / "per_receipt.json",
                          {k: {kk: vv for kk, vv in v.items() if kk != "result"} for k, v in rr.items()})
        report.write_json(out_dir / name / "parsed.json", {k: v["result"] for k, v in rr.items()})
    print(md)
    print(f"predictions run: {runner.ran}, reused: {runner.reused}")
    return summary


def _p(x):
    return "n/a" if x is None else f"{100 * x:.1f}%"


def markdown(summary: dict) -> str:
    names = list(summary)
    L = ["# Receipt parsing: rule-based baseline vs contextual parser (40 dev receipts)", ""]

    def table(title, rows):
        nonlocal L
        L += [f"## {title}", "", "| Measure | " + " | ".join(names) + " |", "|---" * (len(names) + 1) + "|"]
        for label, fn in rows:
            L.append(f"| {label} | " + " | ".join(fn(summary[n]) for n in names) + " |")
        L.append("")

    def it(ds, k):
        return lambda s: _p(s[ds]["items"][k])

    def fld(ds, k, which):
        def f(s):
            v = s[ds]["items"]["fields"].get(k)
            if not v:
                return "n/a"
            return f"{v['correct']}/{v['gt']} e2e ({_p(v['end_to_end'])}); wrong {v['wrong']}, not extracted {v['missing']}, item missed {v['undetected']}" \
                if which == "e2e" else _p(v["accuracy_given_detected"])
        return f

    for ds, extra in (("cord", True), ("uniquedata", False)):
        rows = [("annotated items", lambda s, ds=ds: str(s[ds]["items"]["gt_items"])),
                ("items emitted (confident + uncertain)", lambda s, ds=ds: f"{s[ds]['items']['pred_items']} ({s[ds]['items']['pred_confident']} + {s[ds]['items']['pred_items'] - s[ds]['items']['pred_confident']})"),
                ("detection precision" + (" (lower bound)" if ds == "uniquedata" else ""), it(ds, "precision")),
                ("detection recall", it(ds, "recall")), ("detection F1", it(ds, "f1")),
                ("precision / recall, confident items only", lambda s, ds=ds: f"{_p(s[ds]['items']['precision_confident'])} / {_p(s[ds]['items']['recall_confident'])}"),
                ("missed items", lambda s, ds=ds: str(s[ds]["items"]["gt_items"] - s[ds]["items"]["matched"])),
                ("emitted items not matching an annotated item", lambda s, ds=ds: str(s[ds]["items"]["pred_items"] - s[ds]["items"]["matched"])),
                ("  of which on annotated receipt fields (total, tax, payment, store...)", lambda s, ds=ds: str(s[ds]["items"]["false_items_on_receipt_fields"]))]
        if extra:
            rows += [("name CER, given detected", it(ds, "name_cer_given_detected")),
                     ("name CER, end-to-end", it(ds, "name_cer_end_to_end")),
                     ("exact name, given detected", it(ds, "name_exact_given_detected")),
                     ("exact name, end-to-end", it(ds, "name_exact_end_to_end"))]
        for k in (("quantity", "unit_price", "line_total") if extra else ("line_total_derived", "quantity_derived")):
            rows += [(f"{k}: accuracy given detected", fld(ds, k, "cond")), (f"{k}: end-to-end", fld(ds, k, "e2e"))]
        rows += [("matched items: quantity not printed / no price / food unknown",
                  lambda s, ds=ds: "{quantity_not_observed} / {no_price} / {food_unknown}".format(**s[ds]["items"]["unknown"])),
                 ("matched items: uncertain / review required",
                  lambda s, ds=ds: "{uncertain} / {review_required}".format(**s[ds]["items"]["unknown"])),
                 ("parse latency ms/receipt (mean / max)", lambda s, ds=ds: f"{s[ds]['latency_ms_mean']:.1f} / {s[ds]['latency_ms_max']:.1f}")]
        table(f"{ds} items", rows)
    table("sroie (no item annotations)", [
        ("items emitted (confident + uncertain)", lambda s: f"{s['sroie']['items_emitted']} ({s['sroie']['items_confident']} + {s['sroie']['items_emitted'] - s['sroie']['items_confident']})"),
        ("parse latency ms/receipt (mean / max)", lambda s: f"{s['sroie']['latency_ms_mean']:.1f} / {s['sroie']['latency_ms_max']:.1f}")])
    L += ["## Receipt metadata (contextual parser only; the baseline extracts none)", "",
          "| Dataset | total | subtotal | tax | date | store name CER |", "|---|---|---|---|---|---|"]
    for ds in ("cord", "uniquedata", "sroie"):
        m = summary["contextual"][ds].get("metadata", {})
        cell = lambda k: f"{m[k]['correct']}/{m[k]['n']}" if k in m else "n/a"  # noqa: E731
        L.append(f"| {ds} | {cell('total')} | {cell('subtotal')} | {cell('tax')} | {cell('date')} | "
                 f"{_p(m.get('store_name_cer'))} |")
    return "\n".join(L) + "\n"
