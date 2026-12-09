"""Baseline experiment: python -m ocr.evaluation run [--split dev] [--visualize ID ...]

  1. Collect the samples of the requested split from the dataset manifests
     (the held-out test split is refused unless --allow-test is given).
  2. For each image, reuse the cached raw prediction in
     results/ocr_baseline/<device>/<id>.json if it was made on the same image
     file (sha256) on the same device; otherwise run the baseline OCREngine,
     created ONCE and reused for every image, and cache its output.
  3. Evaluate each image (evaluate.py), aggregate per dataset, analyse errors.
  4. Write results/baseline_eval/<split>-<device>/:
        per_image.json       every per-image metric, matched group and miss
        aggregate.json       per-dataset aggregate metrics
        aggregate.md         the same as readable tables
        error_analysis.json  failure modes, confusions, examples
     and overlays for --visualize ids in results/visualizations/.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from ocr.dataprep.common import ANN_DIR, OCR_DIR

from .analysis import analyze
from .evaluate import aggregate, evaluate_sample

RESULTS = OCR_DIR / "results"


def load_samples(split: str) -> list[dict]:
    out = []
    for m in sorted(ANN_DIR.glob("receipts/*/manifest.json")):
        ds = m.parent.name
        for s in json.loads(m.read_text())["samples"]:
            if s["split"] == split:
                out.append({**s, "dataset": ds})
    return sorted(out, key=lambda s: (s["dataset"], s["id"]))


def cached_prediction(path: Path, sample: dict, device: str) -> dict | None:
    if not path.exists():
        return None
    try:
        pred = json.loads(path.read_text())
    except json.JSONDecodeError:
        return None
    if pred.get("image", {}).get("sha256") != sample["image_sha256"] or pred.get("engine", {}).get("device") != device:
        return None
    return pred


def run(split: str = "dev", device: str = "cpu", allow_test: bool = False, visualize: list[str] | None = None,
        log=print) -> dict:
    if split == "test" and not allow_test:
        raise SystemExit("refusing to evaluate the held-out test split (pass --allow-test for final evaluation only)")
    samples = load_samples(split)
    if not samples:
        raise SystemExit(f"no '{split}' samples found; run python -m ocr.dataprep all first")
    engine = None
    per_image, reused, ran = [], 0, 0
    pred_dir = RESULTS / "ocr_baseline" / device
    for i, s in enumerate(samples, 1):
        ppath = pred_dir / f"{s['id']}.json"
        pred = cached_prediction(ppath, s, device)
        if pred is None:
            if engine is None:
                from ocr.ocr_engine import OCREngine

                engine = OCREngine(device=device)
                log(f"model loaded in {engine.model_load_seconds:.1f}s on {device}")
            result = engine.predict(OCR_DIR / s["image_file"], image_id=s["id"])
            result.image.update(dataset=s["dataset"], split=s["split"])
            result.save(ppath)
            pred = result.to_dict()
            ran += 1
            how = f"ran ({pred['timing']['inference_seconds']:.1f}s)"
        else:
            reused += 1
            how = "cached"
        record = json.loads((OCR_DIR / s["annotation_file"]).read_text())
        per_image.append(evaluate_sample(s["dataset"], record, pred))
        log(f"[{i:2}/{len(samples)}] {s['id']:<24} {how}, {pred['num_detections']} detections")

    out_dir = RESULTS / "baseline_eval" / f"{split}-{device}"
    out_dir.mkdir(parents=True, exist_ok=True)
    agg = aggregate(per_image)
    meta = {"split": split, "device": device, "images": len(per_image), "predictions_run": ran,
            "predictions_reused": reused, "created": time.strftime("%Y-%m-%d %H:%M:%S"),
            "engine": next((json.loads((pred_dir / f"{s['id']}.json").read_text())["engine"]
                            for s in samples[:1]), None)}
    (out_dir / "per_image.json").write_text(json.dumps({"meta": meta, "images": per_image}, indent=1,
                                                       ensure_ascii=False) + "\n")
    (out_dir / "aggregate.json").write_text(json.dumps({"meta": meta, "datasets": agg}, indent=2) + "\n")
    (out_dir / "error_analysis.json").write_text(json.dumps(analyze(per_image), indent=1, ensure_ascii=False) + "\n")
    (out_dir / "aggregate.md").write_text(markdown_tables(agg, meta))
    log(f"wrote {out_dir}")
    if visualize:
        from ocr.visualize import visualize_file

        for vid in visualize:
            log(f"overlay -> {visualize_file(pred_dir / f'{vid}.json')}")
    return {"meta": meta, "aggregate": agg}


def _f(x, pct=True):
    if x is None:
        return "n/a"
    return f"{100 * x:.1f}%" if pct else f"{x:.2f}"


def markdown_tables(agg: dict, meta: dict) -> str:
    L = [f"# Baseline EasyOCR evaluation ({meta['split']} split, {meta['device']})", "",
         f"{meta['images']} images; predictions run now: {meta['predictions_run']}, "
         f"reused from cache: {meta['predictions_reused']}.", "", "## Full-text (reading-order serialization)", "",
         "| Dataset | Images | CER strict | CER normalized | WER normalized | per-image CER (mean / median, normalized) "
         "| bag-of-words recall / precision |", "| --- | --- | --- | --- | --- | --- | --- |"]
    for ds, a in agg.items():
        ft = a["full_text"]
        if "status" in ft:
            L.append(f"| {ds} | {a['images']} | not evaluated: {ft['reason']} | | | | |")
            continue
        n = ft["normalized"]
        L.append(f"| {ds} | {ft['images_evaluated']} | {_f(ft['strict']['corpus_cer'])} | {_f(n['corpus_cer'])} | "
                 f"{_f(n['corpus_wer'])} | {_f(n['per_image_cer']['mean'])} / {_f(n['per_image_cer']['median'])} | "
                 f"{_f(ft['bag_of_words_normalized']['recall'])} / {_f(ft['bag_of_words_normalized']['precision'])} |")
    L += ["", "## Region level (spatial matching, normalized text)", "",
          "| Dataset / regions | GT regions | Detection coverage (regions / chars) | Precision | Groups 1:1 / split / merge / many "
          "| Recognition CER, matched only | End-to-end CER | Exact group matches |",
          "| --- | --- | --- | --- | --- | --- | --- | --- |"]
    for ds, a in agg.items():
        for sub, r in a["regions"].items():
            d, k = r["detection"], r["detection"]["group_kinds"]
            L.append(f"| {ds} / {sub} | {d['gt_regions']} | {_f(d['coverage'])} / {_f(d['char_coverage'])} | "
                     f"{_f(d['precision']) if r['gt_complete'] else 'n/a (partial GT)'} | "
                     f"{k.get('1:1', 0)} / {k.get('split', 0)} / {k.get('merge', 0)} / {k.get('many', 0)} | "
                     f"{_f(r['recognition_matched_cer'])} | {_f(r['end_to_end_cer'])} | "
                     f"{r['exact_group_matches']}/{r['groups']} |")
    L += ["", "## Confidence and time", "",
          "| Dataset | Detections | Mean confidence | Low confidence (<0.5) | Inference s/image (mean / median) | Total s |",
          "| --- | --- | --- | --- | --- | --- |"]
    for ds, a in agg.items():
        t = a["inference_seconds"]
        L.append(f"| {ds} | {a['detections']} | {_f(a['mean_confidence_per_detection'], False)} | "
                 f"{a['low_confidence']} ({_f(a['low_confidence_proportion'])}) | {t['mean']:.1f} / {t['median']:.1f} | "
                 f"{a['inference_seconds_total']:.0f} |")
    for ds, a in agg.items():
        if "sensitivity_comma_cut" in a:
            x = a["sensitivity_comma_cut"]
            L += ["", f"Sensitivity ({ds}): {x['note']}: full-text CER {_f(x['full_text_corpus_cer_normalized'])}, "
                      f"WER {_f(x['full_text_corpus_wer_normalized'])}; region recognition CER (matched) "
                      f"{_f(x['regions_recognition_matched_cer'])}, end-to-end {_f(x['regions_end_to_end_cer'])}."]
    if any("ignored_predictions" in a for a in agg.values()):
        L += ["", "Predictions set aside (CORD, unannotated areas): " + "; ".join(
            f"{ds}: {a['ignored_predictions']['outside_receipt']} outside the receipt outline, "
            f"{a['ignored_predictions']['in_dontcare']} in dontcare areas"
            for ds, a in agg.items() if "ignored_predictions" in a)]
    return "\n".join(L) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m ocr.evaluation", description=__doc__.split("\n\n")[0])
    ap.add_argument("command", choices=["run"])
    ap.add_argument("--split", default="dev", choices=["dev", "test"])
    ap.add_argument("--device", default="cpu", choices=["cpu", "mps"])
    ap.add_argument("--allow-test", action="store_true")
    ap.add_argument("--visualize", nargs="*", default=[], help="sample ids to draw overlays for")
    a = ap.parse_args(argv)
    run(a.split, a.device, a.allow_test, a.visualize)
    return 0


if __name__ == "__main__":
    sys.exit(main())
