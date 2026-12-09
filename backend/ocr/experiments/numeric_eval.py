"""Parser comparison on identical cached OCR: Phase 9, Phase 10 (numeric interpretation, weighed purchases, receipt
arithmetic) and the current parser (handoff: discount semantics, store name, package size, name evidence).

Both parsers read the same reconstructed rows built from the same cached OCR predictions:
  * the 40 development receipts: the selected pipeline's cached predictions (as in parse_eval.py);
  * hand-transcribed development receipts in annotations/manual_dev/ (our own photos, not part of the dataprep
    splits): the prediction cached by `python -m ocr.scan` in results/scans/<name>/<name>.scan.json. No OCR is
    re-run; a manual receipt without a cached scan is skipped with a message.

The Phase 9 and Phase 10 parsers are frozen copies (experiments/legacy/). Regressions are reported against Phase 10,
the baseline the current parser replaces. Ground truth is read only after parsing.

Measures, where the annotations support them (see parse_eval.py for CORD and UniqueData):
  detection P/R/F1; quantity / weight, unit price and line total accuracy (given detection and end to end);
  false products made from continuation rows; numeric corrections that turned out right or wrong; uncertainty
  coverage (how many wrong values and false items are flagged for review, and how many correct ones are flagged
  needlessly); receipt-level review flags; latency; store name (SROIE, UniqueData, manual) and the other annotated
  receipt fields of the manual receipts; product names sent to review when misread vs when read correctly
  (CORD, manual).
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

import numpy as np

from ocr import rows as R
from ocr.dataprep.common import ANN_DIR, OCR_DIR
from ocr.evaluation import metrics
from ocr.evaluation.text import normalize
from ocr.experiments.legacy.phase9_parsing import parse as parse_phase9
from ocr.experiments.legacy.phase10_parsing import parse as parse_phase10
from ocr.parsing import parse
from ocr.parsing.numeric import parse_weight_line

from . import report
from .parse_eval import _hungarian, cord_gt, eval_cord, eval_metadata, eval_uniquedata, gt_amount
from .rows_eval import pipeline_predictions
from .runner import Runner, dev_samples

PARSERS = {"phase9": parse_phase9, "phase10": parse_phase10, "current": parse}
BASE, NEW = "phase10", "current"
NAME_REASONS = ("name_low_ocr_confidence", "name_possible_misread", "no_readable_name")
MANUAL_FIELDS = ("date", "subtotal", "tax", "total", "payment", "change")
MANUAL_DIR = ANN_DIR / "manual_dev"
SCANS = OCR_DIR / "results" / "scans"
QTY_LINE = re.compile(r"^\s*[\d.,\s]+\s*(?:EA\s*)?@", re.I)


def _corrected(field: dict | None) -> bool:
    if not field:
        return False
    return field.get("provenance") == "corrected" or bool(field.get("ocr_corrected") or field.get("separator_inferred"))


def _continuation_row(row: dict) -> bool:
    """A row that describes another product's weight/quantity/unit price ('0.41 lb @ 1.99 /lb', '2 @ 0.49')."""
    return parse_weight_line(row) is not None or bool(QTY_LINE.match(row["text"]))


def extra_measures(result: dict, ev: dict, layout: dict, price_key: str) -> dict:
    """Corrections, uncertainty coverage and continuation-row false items, from a matched evaluation."""
    preds = result["items"]
    rows = {r["row_id"]: r for r in layout["rows"]}
    pairs = ev.get("pairs", [])
    matched = {p["pred"] for p in pairs}
    out = {"corrections": {"correct": 0, "wrong": 0}, "wrong_or_missing_price": 0, "wrong_flagged": 0,
           "wrong_flagged_item_or_receipt": 0,
           "correct_price": 0, "correct_flagged": 0, "false_items": 0, "false_flagged": 0, "continuation_false_items": 0}
    for p in pairs:
        it = preds[p["pred"]]
        for k, o in p["fields"].items():
            fld = {"line_total": it["line_total"], "line_total_derived": it["line_total"],
                   "unit_price": it["unit_price"]}.get(k)
            if _corrected(fld) and o in ("correct", "wrong"):
                out["corrections"][o] += 1
        o = p["fields"].get(price_key)
        if o in ("wrong", "missing"):
            out["wrong_or_missing_price"] += 1
            out["wrong_flagged"] += it["review_required"]
            out["wrong_flagged_item_or_receipt"] += bool(it["review_required"] or result.get("review_required"))
        elif o == "correct":
            out["correct_price"] += 1
            out["correct_flagged"] += it["review_required"]
    for i, it in enumerate(preds):
        if i in matched:
            continue
        out["false_items"] += 1
        out["false_flagged"] += it["status"] == "uncertain" or it["review_required"]
        first = rows.get(it["source"]["row_ids"][0])
        out["continuation_false_items"] += bool(first is not None and _continuation_row(first))
    return out


def eval_manual(result: dict, record: dict) -> dict:
    """Hand-transcribed receipt: complete items with name, purchased weight, unit price, line total, food label.
    Matching by shared OCR detections (the transcription maps every detection id to its correct text)."""
    grow = {r["id"]: r for r in record["layers"]["rows"]["data"]}
    items = record["layers"]["items"]["data"]
    gdets = [{d for rid in g["row_ids"] for d in grow[rid].get("detections", {})} for g in items]
    detail_rows = {rid for rid, r in grow.items() if r["role"] == "item_detail"}
    preds = result["items"]
    score = np.array([[len(set(p["source"]["detection_ids"]) & gd) for gd in gdets] for p in preds], float) \
        if preds and items else np.zeros((len(preds), len(items)))
    pairs = _hungarian(score)
    keys = ("weight", "unit_price", "line_total")
    out = {"gt_items": len(items), "pred_items": len(preds), "pred_confident": sum(p["status"] == "item" for p in preds),
           "matched": len(pairs), "matched_confident": sum(preds[i]["status"] == "item" for i, _ in pairs),
           "fields": {k: {"correct": 0, "wrong": 0, "missing": 0, "undetected": 0, "gt": 0} for k in keys},
           "name_exact": 0, "name_chars": metrics.ErrorCounts(0, 0, 0), "food": {"correct": 0, "wrong": 0, "unknown": 0, "n": 0},
           "pairs": [], "detail": []}
    matched_gt = {j for _, j in pairs}
    for i, j in pairs:
        p, g = preds[i], items[j]
        ref, hyp = normalize(g["name_raw"], "normalized"), normalize(p["name_raw"], "normalized")
        out["name_exact"] += ref == hyp
        out["name_chars"] = out["name_chars"] + metrics.char_errors(ref, hyp)
        q = g["quantity"]
        gw = q["value"] if q.get("explicit") else None
        pw = p["quantity"]["value"] if p["quantity"]["observed"] and p["quantity"]["unit"] == q.get("unit") else None
        vals = {"weight": (gw, pw, 0.0005),
                "unit_price": (gt_amount(g.get("unit_price_text")), p["unit_price"]["value"] if p["unit_price"] else None, 0.005),
                "line_total": (gt_amount(g.get("line_total_text")), p["line_total"]["value"] if p["line_total"] else None, 0.005)}
        outcome = {}
        for k, (a, b, tol) in vals.items():
            if a is None:
                continue
            f = out["fields"][k]
            f["gt"] += 1
            outcome[k] = "correct" if b is not None and abs(a - b) <= tol else ("missing" if b is None else "wrong")
            f[outcome[k]] += 1
        out["pairs"].append({"pred": i, "gt": j, "fields": outcome})
        if g.get("is_food") is not None:
            fd = out["food"]
            fd["n"] += 1
            c = p["food"]["class"]
            fd["unknown" if c == "unknown" else "correct" if (c == "food") == g["is_food"] else "wrong"] += 1
        out["detail"].append({"gt": g["name_raw"], "gt_total": vals["line_total"][0], "pred": p["name_raw"],
                              "status": p["status"], "review": p["review_reasons"], "outcome": outcome,
                              "line_total": p["line_total"]["value"] if p["line_total"] else None,
                              "weight": p["quantity"]["value"] if p["quantity"]["observed"] else None})
    for j, g in enumerate(items):
        if j not in matched_gt:
            for k, a in (("weight", g["quantity"]["value"] if g["quantity"].get("explicit") else None),
                         ("unit_price", gt_amount(g.get("unit_price_text"))), ("line_total", gt_amount(g.get("line_total_text")))):
                if a is not None:
                    out["fields"][k]["gt"] += 1
                    out["fields"][k]["undetected"] += 1
    matched_pred = {i for i, _ in pairs}
    out["false_items"] = [{"name": p["name_raw"], "status": p["status"], "rows": p["source"]["row_ids"]}
                          for i, p in enumerate(preds) if i not in matched_pred]
    out["continuation_false_items_gt"] = sum(1 for i, p in enumerate(preds) if i not in matched_pred
                                             and set(p["source"]["row_ids"]) <= detail_rows)
    out["missed_items"] = [items[j]["name_raw"] for j in range(len(items)) if j not in matched_gt]
    out["name_chars"] = out["name_chars"].to_dict()
    return out


def _rate(a, b):
    return a / b if b else None


def store_value(meta: dict) -> str:
    st = (meta or {}).get("store_name") or {}
    return st.get("value") or st.get("text") or ""


def store_measure(result: dict, record: dict) -> dict | None:
    """Store name against the annotation: exact after normalisation, and character errors."""
    gt = next((f["text"] for f in (record["layers"].get("fields") or {}).get("data", []) or [] if f["key"] == "store_name"), None)
    if gt is None:
        return None
    ref, hyp = normalize(gt, "normalized"), normalize(store_value(result.get("metadata")), "normalized")
    ec = metrics.char_errors(ref, hyp)
    return {"exact": ref == hyp, "found": bool(hyp), "errors": ec.distance, "ref_len": ec.ref_len}


def manual_fields(result: dict, record: dict) -> dict:
    """Annotated receipt fields of a hand-transcribed receipt: right / wrong / missing per field."""
    meta = result.get("metadata") or {}
    out = {}
    for f in record["layers"]["fields"]["data"]:
        k = f["key"]
        if k in ("subtotal", "tax", "total", "payment", "change"):
            v = (meta.get(k) or {}).get("value")
            out[k] = "missing" if v is None else "correct" if abs(v - gt_amount(f["text"])) < 0.005 else "wrong"
        elif k == "date":
            v = (meta.get("date") or {}).get("text")
            out[k] = "missing" if v is None else "correct" if re.sub(r"\D", "", v) == re.sub(r"\D", "", f["text"]) else "wrong"
        elif k == "savings_reported":  # informational: must not be subtracted from the total
            applied = [a for a in (result.get("consistency") or {}).get("adjustments", [])
                       if abs(abs(a["value"]) - gt_amount(f["text"])) < 0.005 and a.get("semantics", "adjustment") != "informational"]
            out[k] = "wrong" if applied else "correct"
    return out


def name_review(result: dict, pairs: list[dict], gt_names: list[str]) -> dict:
    """Matched items: is the printed name read exactly, and is the item sent to review for its name?"""
    out = {"names_correct": 0, "names_wrong": 0, "wrong_name_flagged": 0, "correct_name_flagged": 0}
    for p in pairs:
        it = result["items"][p["pred"]]
        ok = normalize(gt_names[p["gt"]] or "", "normalized") == normalize(it["name_raw"], "normalized")
        flagged = any(r in it["review_reasons"] for r in NAME_REASONS)
        out["names_correct" if ok else "names_wrong"] += 1
        out["correct_name_flagged" if ok else "wrong_name_flagged"] += flagged
    return out


def _agg(rows: list[dict], with_fields: tuple) -> dict:
    ev = [r["eval"] for r in rows]
    ex = [r["extra"] for r in rows]
    s = {k: sum(e[k] for e in ev) for k in ("gt_items", "pred_items", "pred_confident", "matched", "matched_confident")}
    p, rc = _rate(s["matched"], s["pred_items"]), _rate(s["matched"], s["gt_items"])
    s.update(precision=p, recall=rc, f1=None if not p or not rc else 2 * p * rc / (p + rc))
    s["fields"] = {}
    for k in with_fields:
        acc = {kk: sum(e["fields"][k][kk] for e in ev if k in e["fields"]) for kk in ("correct", "wrong", "missing", "undetected", "gt")}
        acc["given_detected"] = _rate(acc["correct"], acc["gt"] - acc["undetected"])
        acc["end_to_end"] = _rate(acc["correct"], acc["gt"])
        s["fields"][k] = acc
    s["extra"] = {k: sum(x[k] for x in ex) for k in ex[0] if k != "corrections"} if ex else {}
    if ex:
        s["extra"]["corrections"] = {kk: sum(x["corrections"][kk] for x in ex) for kk in ("correct", "wrong")}
    s["receipt_review"] = sum(bool(r["result"].get("review_required")) for r in rows)
    s["receipts"] = len(rows)
    s["latency_ms_mean"] = 1000 * sum(r["seconds"] for r in rows) / len(rows)
    s["latency_ms_max"] = 1000 * max(r["seconds"] for r in rows)
    s["items_review"] = sum(r["result"]["num_review"] for r in rows)
    return s


def manual_cases() -> list[tuple[str, dict, dict]]:
    out = []
    for p in sorted(MANUAL_DIR.glob("*.json")) if MANUAL_DIR.exists() else []:
        rec = json.loads(p.read_text())
        stem = Path(rec["source"]["original_id"]).stem
        scan = SCANS / stem / f"{stem}.scan.json"
        if not scan.is_file():
            print(f"skipping {p.name}: no cached scan at {scan} (run python -m ocr.scan on the photo first)")
            continue
        out.append((stem, rec, json.loads(scan.read_text())["prediction"]))
    return out


def run(out_dir: Path) -> dict:
    samples = dev_samples(None)
    runner = Runner("cpu")
    preds = pipeline_predictions(runner, samples)
    cases = [(s["id"], s["dataset"], json.loads((OCR_DIR / s["annotation_file"]).read_text()), preds[s["id"]]) for s in samples]
    cases += [(stem, "manual", rec, pred) for stem, rec, pred in manual_cases()]
    per = {n: {} for n in PARSERS}
    for cid, ds, record, pred in cases:
        layout = R.reconstruct(pred)
        frozen = json.dumps(layout, sort_keys=True, default=str)
        for name, fn in PARSERS.items():
            secs = float("inf")
            for _ in range(3):  # fastest of three runs: one-off pauses (garbage collection) are not parser cost
                t0 = time.perf_counter()
                res = fn(layout)
                secs = min(secs, time.perf_counter() - t0)
            row = {"dataset": ds, "seconds": secs, "result": res}
            row["store"] = store_measure(res, record)
            if ds in ("cord", "uniquedata", "sroie"):
                row["meta_total"] = eval_metadata(res, record, ds).get("total")
            elif ds == "manual":
                gt_total = next((gt_amount(f["text"]) for f in record["layers"]["fields"]["data"] if f["key"] == "total"), None)
                row["meta_total"] = gt_total is not None and abs(gt_total - ((res["metadata"].get("total") or {}).get("value") or -1)) < 0.005
                row["fields"] = manual_fields(res, record)
            if ds == "cord":
                row["eval"] = eval_cord(res, record, pred)
                row["extra"] = extra_measures(res, row["eval"], layout, "line_total")
                row["extra"].update(name_review(res, row["eval"]["pairs"], [g["name_raw"] for g in cord_gt(record, pred)[0]]))
            elif ds == "uniquedata":
                row["eval"] = eval_uniquedata(res, record, pred)
                row["extra"] = extra_measures(res, row["eval"], layout, "line_total_derived")
            elif ds == "manual":
                row["eval"] = eval_manual(res, record)
                row["extra"] = extra_measures(res, row["eval"], layout, "line_total")
                row["extra"].update(name_review(res, row["eval"]["pairs"], [g["name_raw"] for g in record["layers"]["items"]["data"]]))
            per[name][cid] = row
        assert json.dumps(layout, sort_keys=True, default=str) == frozen, "layout was modified by a parser"
    fields = {"cord": ("quantity", "unit_price", "line_total"), "uniquedata": ("line_total_derived", "quantity_derived"),
              "manual": ("weight", "unit_price", "line_total")}
    summary = {}
    for name, rr in per.items():
        summary[name] = {}
        for ds in ("cord", "uniquedata", "sroie", "manual"):
            rows = [r for r in rr.values() if r["dataset"] == ds]
            if not rows:
                continue
            if ds == "sroie":
                summary[name][ds] = {"receipts": len(rows), "items_emitted": sum(len(r["result"]["items"]) for r in rows),
                                     "items_review": sum(r["result"]["num_review"] for r in rows),
                                     "receipt_review": sum(bool(r["result"].get("review_required")) for r in rows),
                                     "continuation_items": sum(_continuation_row(next(x for x in R.reconstruct(preds[k])["rows"] if x["row_id"] == it["source"]["row_ids"][0]))
                                                               for k, r in rr.items() if r["dataset"] == "sroie" for it in r["result"]["items"]),
                                     "latency_ms_mean": 1000 * sum(r["seconds"] for r in rows) / len(rows),
                                     "latency_ms_max": 1000 * max(r["seconds"] for r in rows)}
                continue
            summary[name][ds] = _agg(rows, fields[ds])
            if ds == "manual":
                summary[name][ds]["name_exact"] = sum(r["eval"]["name_exact"] for r in rows)
                summary[name][ds]["food"] = {k: sum(r["eval"]["food"][k] for r in rows) for k in ("correct", "wrong", "unknown", "n")}
                summary[name][ds]["continuation_false_items_gt"] = sum(r["eval"]["continuation_false_items_gt"] for r in rows)
    for name, rr in per.items():
        for ds in summary[name]:
            vals = [r["meta_total"] for r in rr.values() if r["dataset"] == ds and r.get("meta_total") is not None]
            summary[name][ds]["meta_total"] = {"correct": sum(vals), "n": len(vals)}
            st = [r["store"] for r in rr.values() if r["dataset"] == ds and r.get("store")]
            if st:
                summary[name][ds]["store_name"] = {"exact": sum(x["exact"] for x in st), "found": sum(x["found"] for x in st),
                                                   "n": len(st), "cer": _rate(sum(x["errors"] for x in st), sum(x["ref_len"] for x in st))}
            if ds == "manual":
                acc = {}
                for r in rr.values():
                    for k, o in (r.get("fields") or {}).items():
                        acc.setdefault(k, {"correct": 0, "wrong": 0, "missing": 0})[o] += 1
                summary[name][ds]["receipt_fields"] = acc
    regress = regressions(per)
    md = markdown(summary, regress, per)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "comparison.md").write_text(md)
    report.write_json(out_dir / "comparison.json", {"summary": summary, "regressions": regress})
    for name, rr in per.items():
        report.write_json(out_dir / name / "per_receipt.json",
                          {k: {kk: vv for kk, vv in v.items() if kk != "result"} for k, v in rr.items()})
        report.write_json(out_dir / name / "parsed.json", {k: v["result"] for k, v in rr.items()})
    print(md)
    print(f"predictions run: {runner.ran}, reused: {runner.reused}; manual receipts: {sum(c[1] == 'manual' for c in cases)}")
    return summary


def regressions(per: dict) -> list[dict]:
    """Annotated values the baseline (BASE) got right and the current parser (NEW) gets wrong or loses: item fields,
    detected items, receipt totals, store names, manual receipt fields."""
    out = []
    for cid, new in per[NEW].items():
        old = per[BASE][cid]
        if old.get("meta_total") and not new.get("meta_total"):
            out.append({"receipt": cid, "gt_item": "-", "what": "receipt total: correct -> not correct"})
        if (old.get("store") or {}).get("exact") and not (new.get("store") or {}).get("exact"):
            out.append({"receipt": cid, "gt_item": "-", "what": "store name: exact -> not exact"})
        for k, o in (old.get("fields") or {}).items():
            if o == "correct" and new["fields"].get(k) != "correct":
                out.append({"receipt": cid, "gt_item": "-", "what": f"{k}: correct -> {new['fields'].get(k)}"})
        if "eval" not in new:
            continue
        og = {p["gt"]: p for p in old["eval"].get("pairs", [])}
        ng = {p["gt"]: p for p in new["eval"].get("pairs", [])}
        for j, p in og.items():
            if j not in ng:
                out.append({"receipt": cid, "gt_item": j, "what": "item no longer detected"})
                continue
            for k, o in p["fields"].items():
                if o == "correct" and ng[j]["fields"].get(k) != "correct":
                    out.append({"receipt": cid, "gt_item": j, "what": f"{k}: correct -> {ng[j]['fields'].get(k)}",
                                "old": _val(old["result"]["items"][p["pred"]], k),
                                "new": _val(new["result"]["items"][ng[j]["pred"]], k)})
    return out


def _val(it, k):
    if k.startswith("line_total"):
        return it["line_total"] and it["line_total"]["value"]
    if k == "unit_price":
        return it["unit_price"] and it["unit_price"]["value"]
    return it["quantity"]["value"]


def _p(x):
    return "n/a" if x is None else f"{100 * x:.1f}%"


def markdown(summary: dict, regress: list, per: dict) -> str:
    names = list(PARSERS)
    L = ["# Parser comparison: Phase 9, Phase 10 and current (handoff) parser", "",
         "Same cached OCR predictions and reconstructed rows for every parser. Regressions are against Phase 10.", ""]

    def table(ds, title):
        nonlocal L
        S = {n: summary[n][ds] for n in names}
        L += [f"## {title}", "", "| Measure | " + " | ".join(names) + " |", "|---" * (len(names) + 1) + "|"]
        rows = [("receipts", lambda s: str(s["receipts"])),
                ("annotated items", lambda s: str(s["gt_items"])),
                ("items emitted (confident + uncertain)", lambda s: f"{s['pred_items']} ({s['pred_confident']} + {s['pred_items'] - s['pred_confident']})"),
                ("detection precision / recall / F1", lambda s: f"{_p(s['precision'])} / {_p(s['recall'])} / {_p(s['f1'])}"),
                ("false items / of which continuation rows", lambda s: f"{s['extra']['false_items']} / {s['extra']['continuation_false_items']}")]
        for k in summary[names[0]][ds]["fields"]:
            rows.append((f"{k}: correct end to end (given detected)",
                         lambda s, k=k: f"{s['fields'][k]['correct']}/{s['fields'][k]['gt']} ({_p(s['fields'][k]['given_detected'])}); "
                                        f"wrong {s['fields'][k]['wrong']}, not extracted {s['fields'][k]['missing']}, item missed {s['fields'][k]['undetected']}"))
        rows += [("numeric corrections: right / wrong", lambda s: f"{s['extra']['corrections']['correct']} / {s['extra']['corrections']['wrong']}"),
                 ("wrong or missing price: item flagged for review", lambda s: f"{s['extra']['wrong_flagged']}/{s['extra']['wrong_or_missing_price']} ({_p(_rate(s['extra']['wrong_flagged'], s['extra']['wrong_or_missing_price']))})"),
                 ("wrong or missing price: item or its receipt flagged", lambda s: f"{s['extra']['wrong_flagged_item_or_receipt']}/{s['extra']['wrong_or_missing_price']} ({_p(_rate(s['extra']['wrong_flagged_item_or_receipt'], s['extra']['wrong_or_missing_price']))})"),
                 ("false items flagged (uncertain or review)", lambda s: f"{s['extra']['false_flagged']}/{s['extra']['false_items']} ({_p(_rate(s['extra']['false_flagged'], s['extra']['false_items']))})"),
                 ("correct price flagged anyway (review burden)", lambda s: f"{s['extra']['correct_flagged']}/{s['extra']['correct_price']} ({_p(_rate(s['extra']['correct_flagged'], s['extra']['correct_price']))})"),
                 ("receipts flagged for review (receipt level)", lambda s: f"{s['receipt_review']}/{s['receipts']}"),
                 ("receipt total correct (annotated total)", lambda s: f"{s['meta_total']['correct']}/{s['meta_total']['n']}"),
                 ("misread names sent to review (name reasons)", lambda s: f"{s['extra']['wrong_name_flagged']}/{s['extra']['names_wrong']}" if "names_wrong" in s["extra"] else "n/a"),
                 ("correctly read names sent to review (name reasons)", lambda s: f"{s['extra']['correct_name_flagged']}/{s['extra']['names_correct']}" if "names_correct" in s["extra"] else "n/a"),
                 ("store name exact / found (annotated)", lambda s: f"{s['store_name']['exact']}/{s['store_name']['n']} / {s['store_name']['found']}; CER {_p(s['store_name']['cer'])}" if "store_name" in s else "n/a"),
                 ("parse latency ms (mean / max)", lambda s: f"{s['latency_ms_mean']:.1f} / {s['latency_ms_max']:.1f}")]
        if ds == "manual":
            rows += [("exact names", lambda s: f"{s['name_exact']}/{s['matched']}"),
                     ("false items made of continuation rows (transcription roles)", lambda s: str(s["continuation_false_items_gt"])),
                     ("food label: right / wrong / unknown (of labelled)", lambda s: f"{s['food']['correct']} / {s['food']['wrong']} / {s['food']['unknown']} (of {s['food']['n']})")]
        for label, fn in rows:
            L.append(f"| {label} | " + " | ".join(fn(S[n]) for n in names) + " |")
        L.append("")

    table("cord", "CORD (15 dev receipts)")
    table("uniquedata", "UniqueData (10 dev receipts; precision is a lower bound; fields derived from transcriptions)")
    if "sroie" in summary[names[0]]:
        L += ["## SROIE (15 dev receipts, no item annotations)", "", "| Measure | " + " | ".join(names) + " |", "|---" * (len(names) + 1) + "|"]
        L.append("| receipt total correct (annotated total) | " + " | ".join(
            f"{summary[n]['sroie']['meta_total']['correct']}/{summary[n]['sroie']['meta_total']['n']}" for n in names) + " |")
        L.append("| store name exact / found (annotated); CER | " + " | ".join(
            f"{summary[n]['sroie']['store_name']['exact']}/{summary[n]['sroie']['store_name']['n']} / {summary[n]['sroie']['store_name']['found']}; {_p(summary[n]['sroie']['store_name']['cer'])}" for n in names) + " |")
        for label, k in (("items emitted", "items_emitted"), ("items flagged for review", "items_review"),
                         ("items whose first row is a quantity/weight line", "continuation_items"),
                         ("receipts flagged for review", "receipt_review")):
            L.append(f"| {label} | " + " | ".join(str(summary[n]["sroie"][k]) for n in names) + " |")
        L.append("| parse latency ms (mean / max) | " + " | ".join(
            f"{summary[n]['sroie']['latency_ms_mean']:.1f} / {summary[n]['sroie']['latency_ms_max']:.1f}" for n in names) + " |")
        L.append("")
    if "manual" in summary[names[0]]:
        table("manual", "Manually tested receipts (hand transcription; development examples)")
        keys = sorted({k for n in names for k in summary[n]["manual"].get("receipt_fields", {})})
        L += ["Receipt fields of the manual receipts (correct / wrong / missing; 'savings_reported' = the informational "
              "savings line is not subtracted from the total):", "",
              "| field | " + " | ".join(names) + " |", "|---" * (len(names) + 1) + "|"]
        for k in keys:
            L.append(f"| {k} | " + " | ".join(
                "{correct} / {wrong} / {missing}".format(**summary[n]["manual"]["receipt_fields"].get(k, {"correct": 0, "wrong": 0, "missing": 0}))
                for n in names) + " |")
        L.append("")
        for cid, r in per[NEW].items():
            if r["dataset"] != "manual":
                continue
            L += [f"### {cid}: line totals and weights per annotated item", "",
                  f"| annotated item # | {BASE} total / weight | {NEW} total / weight | {NEW} review reasons |",
                  "|---|---|---|---|"]
            old = {(d["gt"], d["gt_total"]): d for d in per[BASE][cid]["eval"]["detail"]}
            for k, d in enumerate(r["eval"]["detail"]):  # item names and prices of our receipts are not reproduced
                ok = lambda x: "missed" if x is None else ", ".join(f"{f} {o}" for f, o in x["outcome"].items())  # noqa: E731
                L.append(f"| {k} | {ok(old.get((d['gt'], d['gt_total'])))} | {ok(d)} | {', '.join(d['review']) or '-'} |")
            L.append("")
    L += [f"## Regressions (annotated values right with {BASE}, not right with {NEW})", ""]
    L += [f"- {x['receipt']} item {x['gt_item']}: {x['what']}" + (f" ({BASE} {x.get('old')}, {NEW} {x.get('new')})" if "old" in x else "")
          for x in regress] or ["None."]
    return "\n".join(L) + "\n"
