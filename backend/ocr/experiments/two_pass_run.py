"""Two-pass OCR experiment: control (Phase 7A first pass) vs targeted second passes, 12 dev receipts.

Variants: two_pass_A (merged-column recovery) and two_pass_AB (+ short-token re-reading).
First-pass predictions are the cached control; each variant's output is cached under an identity that is the
control's identity plus the two-pass version and configuration. Inference never reads annotations; they are
read afterwards, only for evaluation.
"""

from __future__ import annotations

import json

from ocr.dataprep.common import OCR_DIR
from ocr.evaluation.evaluate import aggregate, evaluate_sample

from . import config, measures, report
from .runner import EXP_DIR, PRED_DIR, Runner

VARIANTS = {"two_pass_A": {"stages": ("A",)}, "two_pass_AB": {"stages": ("A", "B")}}
COLUMNS = {
    "sroie": ["full_text_cer", "e2e_cer", "matched_cer", "coverage", "precision", "short_tokens_coverage",
              "short_tokens_exact_rate", "unmatched_predictions", "column_merges", "detections", "two_pass_suspects",
              "two_pass_columns_split", "two_pass_rereads", "second_pass_mean_s", "latency_total_mean_s"],
    "cord": ["full_text_cer", "e2e_cer", "matched_cer", "coverage", "precision", "short_tokens_coverage",
             "quantities_coverage", "quantities_exact_rate", "unmatched_predictions", "detections",
             "two_pass_suspects", "two_pass_columns_split", "two_pass_rereads", "second_pass_mean_s",
             "latency_total_mean_s"],
    "uniquedata": ["items_e2e_cer", "items_matched_cer", "items_coverage", "other_labelled_e2e_cer",
                   "column_merges", "lines_in_column_merges", "detections", "two_pass_suspects",
                   "two_pass_columns_split", "two_pass_rereads", "second_pass_mean_s", "latency_total_mean_s"],
}


def two_pass_identity(control_ident: dict, cfg: dict) -> dict:
    from ocr import two_pass

    full = {**two_pass.DEFAULTS, **cfg}
    full["stages"] = list(full["stages"])
    return {**control_ident, "two_pass": {"version": two_pass.VERSION, "config": full}}


def predict(runner: Runner, name: str, cfg: dict, sample: dict, control: dict) -> tuple[dict, str]:
    from ocr import preprocess, two_pass

    ident = two_pass_identity(runner.expected(sample, config.SELECTED_OVERRIDES), cfg)
    path = PRED_DIR / name / f"{sample['id']}.{config.key(ident)[:16]}.json"
    if path.exists():
        pred = json.loads(path.read_text())
        if pred.get("experiment", {}).get("identity") == json.loads(json.dumps(ident)):
            runner.reused += 1
            return pred, "cached"
    img = preprocess.load(OCR_DIR / sample["image_file"])
    if img.steps:  # first-pass coordinates are file coordinates; refine assumes the same arrays
        raise RuntimeError(f"{sample['id']}: EXIF-transformed image; not supported by this experiment")
    pred = two_pass.refine(runner.engine, img, control, config.SELECTED_OVERRIDES, cfg)
    pred["experiment"] = {"config": name, "two_pass": cfg, "identity": ident, "key": config.key(ident),
                          "first_pass": control.get("experiment", {}).get("key")}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(pred, indent=1, ensure_ascii=False, default=list) + "\n")
    runner.ran += 1
    return pred, f"ran (second pass {pred['timing']['second_pass_total_seconds']:.1f}s)"


def evaluate(runner: Runner, name: str, cfg: dict, samples, control_preds) -> dict:
    per_image, extra, preds = [], [], {}
    for i, s in enumerate(samples, 1):
        pred, how = predict(runner, name, cfg, s, control_preds[s["id"]])
        record = json.loads((OCR_DIR / s["annotation_file"]).read_text())  # evaluation only, after inference
        ev = evaluate_sample(s["dataset"], record, pred)
        per_image.append(ev)
        extra.append({"id": s["id"], "dataset": s["dataset"], **measures.extra(s["dataset"], record, pred, ev)})
        preds[s["id"]] = pred
        runner.log(f"  [{name}] [{i:2}/{len(samples)}] {s['id']:<24} {how}, {pred['num_detections']} detections, "
                   f"{pred['two_pass']['suspects']} suspects")
    return {"config": name, "overrides": config.SELECTED_OVERRIDES, "per_image": per_image, "extra": extra,
            "aggregate": aggregate(per_image), "aggregate_extra": measures.aggregate_extra(extra), "predictions": preds}


def run(runner: Runner, samples, out_dir, column_ids) -> dict:
    results = {"control": runner.evaluate(config.SELECTED, config.SELECTED_OVERRIDES, samples)}
    for name, cfg in VARIANTS.items():
        runner.log(f"{name}: {cfg}")
        results[name] = evaluate(runner, name, cfg, samples, results["control"]["predictions"])
    summaries = {n: report.summary(r) for n, r in results.items()}
    per_img = {n: report.per_image_rows(r, column_ids) for n, r in results.items()}
    assessment = report.assess(summaries, ref="control", latency_key="latency_total_mean_s")
    notes = [f"{len(samples)} development images: " + ", ".join(s["id"] for s in samples),
             f"control = first pass only ({config.SELECTED}); its predictions and timings are the cached Phase 7A ones",
             "latency_total_mean_s = first-pass inference + second pass (crop OCR and bookkeeping)",
             "suspects are found from first-pass boxes only; annotations are read only for evaluation"]
    md = report.comparison_markdown(summaries, "Two-pass OCR vs the optimized first pass", per_img, notes,
                                    ref="control", columns=COLUMNS)
    md += "\n## Stage A decisions\n\n| Image | Suspect text (conf) | Outcome | Tries |\n| --- | --- | --- | --- |\n"
    for name in VARIANTS:
        if name != "two_pass_A":
            continue
        for s in samples:
            for d in results[name]["predictions"][s["id"]]["two_pass"]["decisions"]:
                if d["stage"] != "A" or "accepted" not in d:
                    continue
                tries = "; ".join(f"{t['params']}: {t['candidates']} cand., conf {t['mean_confidence']:.2f}"
                                  + (f" -> {', '.join(t['rejected_because'])}" if t["rejected_because"] else " -> ok")
                                  for t in d["tries"])
                md += f"| {s['id']} | `{d['text']}` ({d['confidence']:.2f}) | {'split' if d['accepted'] else 'kept'} | {tries} |\n"
    md += "\n## Selection rule outcome (relative to the control)\n\n" + "\n".join(
        f"- **{n}**: items e2e change {None if a['items_e2e_change_pp'] is None else round(a['items_e2e_change_pp'], 2)} pp; "
        f"short-token/quantity coverage change {[round(x, 2) for x in a['short_coverage_change_pp']]} pp; "
        f"regressions {a['regressions'] or 'none'}; total latency x"
        f"{', '.join(f'{k} {v:.2f}' for k, v in a['latency_ratio'].items())} -> "
        f"{'PROMISING' if a['promising'] else 'not promising'}" for n, a in assessment.items()) + "\n"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "comparison.md").write_text(md)
    report.write_json(out_dir / "comparison.json", {"summaries": summaries, "column_merge_images": per_img,
                                                     "assessment": assessment, "notes": notes})
    for n, r in results.items():
        report.write_json(out_dir / n / "per_image.json", r["per_image"])
        report.write_json(out_dir / n / "extra.json", r["extra"])
    _visualize(results, samples, out_dir / "visualizations", column_ids)
    print(md)
    return {"summaries": summaries, "assessment": assessment}


def _visualize(results, samples, vdir, column_ids):
    from ocr.visualize import find_annotation

    for s in samples:
        preds = {n: r["predictions"][s["id"]] for n, r in results.items()}
        if not any(p["two_pass"]["suspects"] or any(d.get("source") == "pass2_reread" for d in p["detections"])
                   for n, p in preds.items() if n != "control"):
            continue
        gt = find_annotation(preds["control"])
        caps = {}
        for n, r in results.items():
            ev = next(x for x in r["per_image"] if x["id"] == s["id"])["regions"]
            sub = ev.get("items") or ev.get("all")
            caps[n] = f"e2e CER {100 * sub['end_to_end']['chars']['rate']:.1f}%"
        p0 = preds["control"]["image"]
        boxes = [b for b in (report.column_box(p, gt) for p in preds.values()) if b] if s["id"] in column_ids else []
        box = (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)) \
            if boxes else report.union_box(list(preds.values()), gt, p0["width"], p0["height"])
        vdir.mkdir(parents=True, exist_ok=True)
        report.side_by_side(preds, gt, box, show_text=bool(boxes), panel_side=800, captions=caps).save(
            vdir / f"{s['id']}.jpg", quality=88)
