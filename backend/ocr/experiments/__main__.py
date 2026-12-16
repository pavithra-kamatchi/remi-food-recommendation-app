"""Detection-parameter experiments (development split only).

  python -m ocr.experiments subset [--configs NAME ...] [--combine A B ...]
        run each configuration on the fixed 12-receipt subset; write comparison tables,
        per-config results and side-by-side overlays to results/detection_experiments/subset/
  python -m ocr.experiments full --config NAME | --combine A B ...
        run baseline and one configuration on all 40 development receipts
        (results/detection_experiments/full-dev/)
  python -m ocr.experiments diagnose
        CRAFT score-map diagnostic for the column-merge images (detector only)
  python -m ocr.experiments preprocess [--methods M ...] [--full]
        Phase 7B: CLAHE / adaptive threshold / deskew on top of min_size=5 + mag_ratio=1.5
        (results/detection_experiments/preprocess-*/)
  python -m ocr.experiments two-pass
        targeted second pass (merged-column recovery, short-token re-reads) vs the selected configuration
  python -m ocr.experiments rows
        Phase 8: physical row reconstruction (fixed-tolerance baseline vs adaptive) on the selected
        pipeline's predictions for all 40 dev receipts (results/detection_experiments/rows-full-dev/)
  python -m ocr.experiments numeric
        Frozen Phase 9 and Phase 10 parsers vs the current parser on the same rows (regressions vs Phase 10):
        40 dev receipts + hand-transcribed manual receipts (docs/numeric.md, docs/handoff.md)
        (results/detection_experiments/numeric-dev/)
  python -m ocr.experiments parse
        Phase 9: receipt parsing (rule-based baseline vs contextual parser) on the same reconstructed rows
        (results/detection_experiments/parse-full-dev/)
  python -m ocr.experiments repro
        re-run the baseline (no cache) on the subset and check it reproduces the cached
        predictions exactly; also gives same-session baseline latencies

Every prediction is cached under results/detection_experiments/predictions/<config>/ keyed
by image, device, library versions, model hashes and the complete parameters (runner.py).
"""

from __future__ import annotations

import argparse
import json
import sys

from . import config, report
from .runner import EXP_DIR, Runner, dev_samples


def _configs(names, combine) -> dict[str, dict]:
    out = {"baseline": {}}
    for n in names or []:
        if n not in config.CONFIGS:
            raise SystemExit(f"unknown config {n!r}; known: {', '.join(config.CONFIGS)}")
        out[n] = config.CONFIGS[n]
    if combine:
        merged = {}
        for n in combine:
            for k, v in config.CONFIGS[n].items():
                if k in merged and merged[k] != v:
                    raise SystemExit(f"{n} conflicts with an earlier config on {k}")
                merged[k] = v
        out["+".join(combine)] = merged
    for o in out.values():
        config.validate(o)
    return out


def _evaluate_all(runner: Runner, cfgs: dict, samples: list[dict]) -> dict:
    results = {}
    for name, o in cfgs.items():
        runner.log(f"{name}: {o or 'EasyOCR defaults'}")
        results[name] = runner.evaluate(name, o, samples)
    return results


def _same_session_baseline_latency(summaries: dict, results: dict, samples) -> str | None:
    """Replace the baseline's latency by the same-session re-run (python -m ocr.experiments repro) if it covers
    every sample: the cached Phase 6 timings were measured under different machine load."""
    path = EXP_DIR / "baseline_repro.json"
    if not path.exists():
        return None
    rr = {r["id"]: r for r in json.loads(path.read_text())}
    if not all(s["id"] in rr and rr[s["id"]]["identical_detections"] for s in samples):
        return None
    for ds, row in summaries["baseline"].items():
        xs = [rr[s["id"]]["rerun_seconds"] for s in samples if s["dataset"] == ds]
        row["latency_cached_s"] = row["latency_mean_s"]
        row["latency_mean_s"] = sum(xs) / len(xs)
    return ("baseline latency is the same-session re-run of the unchanged baseline (identical detections), "
            "not the cached Phase 6 timings, which were measured under heavier machine load")


def _write(out_dir, results: dict, samples, title: str, visual_ids, column_ids):
    summaries = {n: report.summary(r) for n, r in results.items()}
    lat_note = _same_session_baseline_latency(summaries, results, samples)
    per_img = {n: report.per_image_rows(r, column_ids) for n, r in results.items()}
    assessment = report.assess(summaries) if len(results) > 1 else {}
    scale_notes = []
    for n, o in ((n, o) for n, r in results.items() for o in [r["overrides"]] if "mag_ratio" in o or "canvas_size" in o):
        capped = []
        for s in samples:
            p = results["baseline"]["predictions"][s["id"]]["image"]
            b = config.detector_scale(p["width"], p["height"])
            e = config.detector_scale(p["width"], p["height"], o.get("mag_ratio", 1.0), o.get("canvas_size", 2560))
            if abs(e - b) < 1e-9:
                capped.append(f"{s['id']} ({b:.2f})")
        scale_notes.append(f"{n}: the CRAFT input scale is unchanged (capped by canvas_size) for "
                           f"{len(capped)}/{len(samples)} images: {', '.join(capped) or 'none'}")
    notes = [f"{len(samples)} development images: " + ", ".join(s["id"] for s in samples)] + scale_notes
    notes.append(lat_note or "latency: baseline timings are the cached Phase 6 ones (no same-session re-run)")
    notes.append("latency is wall-clock CPU time per image from single runs; differences under ~20% are within "
                 "run-to-run noise on this machine")
    md = report.config_table(results) + "\n\n" + report.comparison_markdown(summaries, title, per_img, notes)
    md += "\n## Selection rule outcome\n\n" + "\n".join(
        f"- **{n}**: items e2e change {a['items_e2e_change_pp'] if a['items_e2e_change_pp'] is None else round(a['items_e2e_change_pp'], 2)} pp; "
        f"short-token/quantity coverage change {[round(x, 2) for x in a['short_coverage_change_pp']]} pp; "
        f"regressions {a['regressions'] or 'none'}; latency x{', '.join(f'{k} {v:.2f}' for k, v in a['latency_ratio'].items())}"
        f" -> {'PROMISING' if a['promising'] else 'not promising'}" for n, a in assessment.items()) + "\n"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "comparison.md").write_text(md)
    report.write_json(out_dir / "comparison.json", {"summaries": summaries, "column_merge_images": per_img,
                                                     "assessment": assessment, "notes": notes})
    for n, r in results.items():
        report.write_json(out_dir / n / "per_image.json", r["per_image"])
        report.write_json(out_dir / n / "extra.json", r["extra"])
        report.write_json(out_dir / n / "aggregate.json", {"aggregate": r["aggregate"],
                                                            "aggregate_extra": r["aggregate_extra"]})
    _visualize(out_dir / "visualizations", results, samples, visual_ids, column_ids)
    print(md)
    return summaries, assessment


def _visualize(vdir, results, samples, ids, column_ids):
    from ocr.visualize import find_annotation

    for s in samples:
        if ids is not None and s["id"] not in ids:
            continue
        preds = {n: r["predictions"][s["id"]] for n, r in results.items()}
        gt = find_annotation(preds["baseline"])
        p0 = preds["baseline"]["image"]
        box = report.union_box(list(preds.values()), gt, p0["width"], p0["height"])
        caps = {}
        for n, r in results.items():
            e = next(x for x in r["per_image"] if x["id"] == s["id"])["regions"]
            sub = e.get("items") or e.get("all")
            caps[n] = f"e2e CER {100 * sub['end_to_end']['chars']['rate']:.1f}%"
        img = report.side_by_side(preds, gt, box, show_text=False, panel_side=900, captions=caps)
        vdir.mkdir(parents=True, exist_ok=True)
        img.save(vdir / f"{s['id']}.jpg", quality=85)
        if s["id"] in column_ids:
            boxes = [b for b in (report.column_box(p, gt) for p in preds.values()) if b]
            cb = (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes),
                  max(b[3] for b in boxes)) if boxes else None
            if cb:
                report.side_by_side(preds, gt, cb, show_text=True, panel_side=700, captions=caps).save(
                    vdir / f"{s['id']}.columns.jpg", quality=88)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m ocr.experiments", description="Detection-parameter experiments")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a1 = sub.add_parser("subset")
    a1.add_argument("--configs", nargs="*", default=[n for n in config.CONFIGS if n != "baseline"])
    a1.add_argument("--combine", nargs="*")
    a2 = sub.add_parser("full")
    a2.add_argument("--config")
    a2.add_argument("--combine", nargs="*")
    sub.add_parser("diagnose")
    a4 = sub.add_parser("preprocess", help="Phase 7B: preprocessing on the selected detection configuration")
    a4.add_argument("--methods", nargs="*", default=list(config.PREPROCESSING))
    a4.add_argument("--full", action="store_true", help="all 40 dev receipts instead of the 12-receipt subset")
    a5 = sub.add_parser("two-pass", help="targeted second pass on the selected configuration (12 dev receipts)")
    a5.add_argument("--full", action="store_true", help="all 40 dev receipts (first pass reused from Phase 7A)")
    sub.add_parser("rows", help="Phase 8: row reconstruction on the two-pass (stage A) predictions, 40 dev receipts")
    sub.add_parser("parse", help="Phase 9: item parsing, baseline vs contextual, 40 dev receipts")
    sub.add_parser("numeric", help="Phase 9, Phase 10 and current parser on identical cached OCR, dev + manual receipts")
    a3 = sub.add_parser("repro")
    a3.add_argument("--all", action="store_true", help="all 40 dev receipts instead of the subset")
    for p in (a1, a2):
        p.add_argument("--device", default="cpu", choices=["cpu", "mps"])
    a = ap.parse_args(argv)

    if a.cmd == "subset":
        samples = dev_samples(list(config.SUBSET))
        runner = Runner(a.device)
        results = _evaluate_all(runner, _configs(a.configs, a.combine), samples)
        _write(EXP_DIR / f"subset-{a.device}", results, samples, "Detection parameters: 12-receipt dev subset",
               None, config.COLUMN_MERGE_IMAGES)
        print(f"predictions run: {runner.ran}, reused: {runner.reused}")
    elif a.cmd == "full":
        if bool(a.config) == bool(a.combine):
            ap.error("give exactly one of --config or --combine")
        samples = dev_samples(None)
        runner = Runner(a.device)
        results = _evaluate_all(runner, _configs([a.config] if a.config else [], a.combine), samples)
        col_ids = [s["id"] for s in samples if s["dataset"] == "uniquedata"]
        _write(EXP_DIR / f"full-dev-{a.device}", results, samples, "Detection parameters: all 40 dev receipts",
               list(config.SUBSET) + col_ids, col_ids)
        print(f"predictions run: {runner.ran}, reused: {runner.reused}")
    elif a.cmd == "preprocess":
        from . import preprocessing

        samples = dev_samples(None if a.full else list(config.SUBSET))
        runner = Runner("cpu")
        cols = [s["id"] for s in samples if s["dataset"] == "uniquedata"]
        preprocessing.run(runner, samples, a.methods, EXP_DIR / f"preprocess-{'full-dev' if a.full else 'subset'}-cpu",
                          None, cols)
        print(f"predictions run: {runner.ran}, reused: {runner.reused}")
    elif a.cmd == "two-pass":
        from . import two_pass_run

        samples = dev_samples(None if a.full else list(config.SUBSET))
        runner = Runner("cpu")
        two_pass_run.run(runner, samples, EXP_DIR / f"two-pass-{'full-dev' if a.full else 'subset'}-cpu",
                         [s["id"] for s in samples if s["dataset"] == "uniquedata"])
        print(f"predictions run: {runner.ran}, reused: {runner.reused}")
    elif a.cmd == "rows":
        from . import rows_eval

        rows_eval.run(EXP_DIR / "rows-full-dev", {s["id"] for s in dev_samples(None)})
    elif a.cmd == "numeric":
        from . import numeric_eval

        numeric_eval.run(EXP_DIR / "numeric-dev")
    elif a.cmd == "parse":
        from . import parse_eval

        parse_eval.run(EXP_DIR / "parse-full-dev")
    elif a.cmd == "diagnose":
        from . import diagnose

        runner = Runner("cpu")
        samples = dev_samples(list(config.COLUMN_MERGE_IMAGES) + ["uniquedata-01"])
        d = diagnose.run(runner.engine.reader.detector, samples)
        report.write_json(EXP_DIR / "diagnose_craft_maps.json", d)
        md = diagnose.markdown(d)
        (EXP_DIR / "diagnose_craft_maps.md").write_text(md)
        print(md)
    elif a.cmd == "repro":
        runner = Runner("cpu")
        path = EXP_DIR / "baseline_repro.json"
        old = {r["id"]: r for r in json.loads(path.read_text())} if path.exists() else {}
        rows = []
        for s in dev_samples(None if a.all else list(config.SUBSET)):
            cached = json.loads((runner.baseline_dir / f"{s['id']}.json").read_text())
            new = runner.engine.predict(__import__("ocr.dataprep.common", fromlist=["OCR_DIR"]).OCR_DIR / s["image_file"],
                                        image_id=s["id"]).to_dict()
            same = new["detections"] == cached["detections"]
            rows.append({"id": s["id"], "identical_detections": same, "cached_seconds": cached["timing"]["inference_seconds"],
                         "rerun_seconds": new["timing"]["inference_seconds"]})
            print(f"{s['id']:<24} identical={same} cached {rows[-1]['cached_seconds']:.1f}s rerun {rows[-1]['rerun_seconds']:.1f}s")
        report.write_json(path, list({**old, **{r["id"]: r for r in rows}}.values()))
        print(f"{sum(r['identical_detections'] for r in rows)}/{len(rows)} identical")
    return 0


if __name__ == "__main__":
    sys.exit(main())
