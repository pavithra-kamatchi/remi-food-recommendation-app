"""Phase 7B: preprocessing experiments on top of the selected Phase 7A detection configuration.

Control   = min_size=5 + mag_ratio=1.5, file-path input, NO preprocessing (Phase 7A cache reused).
Variants  = the same detection configuration on arrays from ocr.preprocess:
  array_identity      decoded by ocr.preprocess, no preprocessing: must reproduce the control
                      exactly (checks the array route; not a candidate)
  clahe, adaptive_threshold, deskew   one method each, initial parameters (no grid search)
Polygons are mapped back to file coordinates before evaluation (runner._predict_preprocessed).
"""

from __future__ import annotations

import json
from pathlib import Path

from PIL import Image as PILImage, ImageDraw

from . import config, report
from .runner import EXP_DIR, Runner

COLUMNS = {
    "sroie": ["full_text_cer", "full_text_wer", "e2e_cer", "matched_cer", "coverage", "precision",
              "short_tokens_coverage", "unmatched_predictions", "detections", "deskew_applied",
              "preprocess_mean_s", "latency_total_mean_s"],
    "cord": ["full_text_cer", "full_text_wer", "e2e_cer", "matched_cer", "coverage", "precision",
             "short_tokens_coverage", "quantities_coverage", "quantities_exact_rate", "unmatched_predictions",
             "detections", "deskew_applied", "preprocess_mean_s", "latency_total_mean_s"],
    "uniquedata": ["items_e2e_cer", "items_matched_cer", "items_coverage", "other_labelled_e2e_cer",
                   "column_merges", "lines_in_column_merges", "detections", "deskew_applied", "preprocess_mean_s",
                   "latency_total_mean_s"],
}


def run(runner: Runner, samples: list[dict], methods, out_dir: Path, visual_ids, column_ids) -> dict:
    results = {"control": runner.evaluate(config.SELECTED, config.SELECTED_OVERRIDES, samples)}
    for m in methods:
        runner.log(f"preprocessing: {m}")
        method = "none" if m == "array_identity" else m
        results[m] = runner.evaluate(f"pre_{m}", config.SELECTED_OVERRIDES, samples, {"method": method})
    # the array route must reproduce the control exactly
    parity = None
    if "array_identity" in results:
        same = [s["id"] for s in samples if results["array_identity"]["predictions"][s["id"]]["detections"]
                == [{**d, "polygon_processed": d["polygon"]} for d in results["control"]["predictions"][s["id"]]["detections"]]]
        parity = {"identical": len(same), "images": len(samples),
                  "different": [s["id"] for s in samples if s["id"] not in same]}
    summaries = {n: report.summary(r) for n, r in results.items()}
    per_img = {n: report.per_image_rows(r, column_ids) for n, r in results.items()}
    cands = {n: s for n, s in summaries.items() if n != "array_identity"}
    assessment = report.assess(cands, ref="control", latency_key="latency_total_mean_s")
    deskew = {s["id"]: next((st for st in results["deskew"]["predictions"][s["id"]]["preprocessing"]["steps"]
                             if st["op"] == "deskew"), None) for s in samples} if "deskew" in results else {}
    notes = [f"{len(samples)} development images: " + ", ".join(s["id"] for s in samples),
             f"control = {config.SELECTED} ({config.SELECTED_OVERRIDES}), file-path input, no preprocessing; "
             f"its predictions and timings are the cached Phase 7A ones",
             "latency_total_mean_s = OCR inference + decoding/preprocessing (for the control, decoding is inside "
             "inference); single runs, differences under ~20% are noise"]
    if parity:
        notes.append(f"array route check (array_identity vs control): {parity['identical']}/{parity['images']} images "
                     f"with identical detections" + (f"; different: {parity['different']}" if parity["different"] else ""))
    md = report.comparison_markdown(summaries, "Preprocessing on the selected detection configuration", per_img, notes,
                                    ref="control", columns=COLUMNS)
    if deskew:
        md += "\n## Deskew decisions\n\n| Image | Angle (deg) | Applied | Profile gain | Reason |\n| --- | --- | --- | --- | --- |\n"
        md += "\n".join(f"| {i} | {d['angle']:+.1f} | {d['apply']} | {d.get('gain', float('nan')):.3f} | {d['reason']} |"
                        for i, d in deskew.items() if d) + "\n"
    md += "\n## Selection rule outcome (relative to the control)\n\n" + "\n".join(
        f"- **{n}**: items e2e change {None if a['items_e2e_change_pp'] is None else round(a['items_e2e_change_pp'], 2)} pp; "
        f"short-token/quantity coverage change {[round(x, 2) for x in a['short_coverage_change_pp']]} pp; "
        f"regressions {a['regressions'] or 'none'}; total latency x"
        f"{', '.join(f'{k} {v:.2f}' for k, v in a['latency_ratio'].items())} -> "
        f"{'PROMISING' if a['promising'] else 'not promising'}" for n, a in assessment.items()) + "\n"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "comparison.md").write_text(md)
    report.write_json(out_dir / "comparison.json", {"summaries": summaries, "column_merge_images": per_img,
                                                     "assessment": assessment, "array_route_parity": parity,
                                                     "deskew": deskew, "notes": notes})
    for n, r in results.items():
        report.write_json(out_dir / n / "per_image.json", r["per_image"])
        report.write_json(out_dir / n / "extra.json", r["extra"])
        report.write_json(out_dir / n / "aggregate.json", {"aggregate": r["aggregate"],
                                                            "aggregate_extra": r["aggregate_extra"]})
    for s in samples:
        if visual_ids is None or s["id"] in visual_ids:
            for m in methods:
                if m != "array_identity":
                    before_after(results, s, m, out_dir / "visualizations")
    print(md)
    return {"summaries": summaries, "assessment": assessment, "parity": parity}


def _caption(img: PILImage.Image, text: str) -> PILImage.Image:
    from .report import _font

    f = _font(max(12, img.width // 40))
    out = PILImage.new("RGB", (img.width, img.height + f.size + 14), "white")
    ImageDraw.Draw(out).text((6, 6), text, fill="black", font=f)
    out.paste(img, (0, f.size + 14))
    return out


def before_after(results: dict, sample: dict, method: str, vdir: Path, side: int = 900) -> Path:
    """Control on the original | method's detections on its PROCESSED image | the same mapped onto the original."""
    from ocr import preprocess
    from ocr.visualize import find_annotation, render

    ctrl = results["control"]["predictions"][sample["id"]]
    pred = results[method]["predictions"][sample["id"]]
    gt = find_annotation(ctrl)
    spec = pred["preprocessing"]["spec"]
    img = preprocess.run(pred["image"]["path"], spec["method"], spec["params"])  # regenerate (not cached)
    proc = {"image": {"path": pred["image"]["path"], "width": img.size[0], "height": img.size[1]},
            "detections": [{**d, "polygon": d["polygon_processed"]} for d in pred["detections"]]}

    def e2e(r):
        ev = next(x for x in r["per_image"] if x["id"] == sample["id"])["regions"]
        sub = ev.get("items") or ev.get("all")
        return 100 * sub["end_to_end"]["chars"]["rate"]

    panels = [
        _caption(render(ctrl, gt, show_text=False, max_side=side), f"control: {ctrl['num_detections']} det, e2e CER {e2e(results['control']):.1f}%"),
        _caption(render(proc, None, show_text=False, max_side=side, image=PILImage.fromarray(img.rgb)),
                 f"{method}: processed image ({img.size[0]}x{img.size[1]})"),
        _caption(render(pred, gt, show_text=False, max_side=side),
                 f"{method} mapped back: {pred['num_detections']} det, e2e CER {e2e(results[method]):.1f}%"),
    ]
    h = max(p.height for p in panels)
    panels = [p if p.height == h else p.resize((round(p.width * h / p.height), h)) for p in panels]
    out = PILImage.new("RGB", (sum(p.width for p in panels) + 16, h), (200, 200, 200))
    x = 0
    for p in panels:
        out.paste(p, (x, 0))
        x += p.width + 8
    vdir.mkdir(parents=True, exist_ok=True)
    path = vdir / f"{sample['id']}.{method}.jpg"
    out.save(path, quality=85)
    return path


def load_json(p: Path):
    return json.loads(p.read_text())
