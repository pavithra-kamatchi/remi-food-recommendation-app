"""Comparison tables, pre-registered selection rule, and comparative visualizations."""

from __future__ import annotations

import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from . import config

# --- selection rule (fixed before any experiment was run; see docs/detection_experiments.md) ------------------
PRIMARY_MIN_GAIN_PP = 1.0   # UniqueData item end-to-end CER must fall by >= 1 percentage point, or
SHORT_MIN_GAIN_PP = 2.0     # short-token (or CORD quantity) detection coverage must rise by >= 2 points,
TOLERANCE_PP = 1.0          # while no guarded metric gets worse by more than 1 point,
LATENCY_FLAG = 1.5          # and a mean latency above 1.5x the baseline is reported as a cost.


def summary(result: dict) -> dict:
    """Flat per-dataset metrics of one configuration (rates as fractions)."""
    agg, ext = result["aggregate"], result["aggregate_extra"]
    out = {}
    for ds, a in agg.items():
        e = ext.get(ds, {})
        row = {"images": a["images"], "detections": a["detections"],
               "latency_mean_s": a["inference_seconds"]["mean"], "latency_total_s": a["inference_seconds_total"],
               "column_merges": e.get("tall_detections"), "lines_in_column_merges": e.get("gt_lines_in_tall"),
               "preprocess_mean_s": e.get("preprocess_seconds_mean", 0.0),
               "second_pass_mean_s": e.get("second_pass_seconds_mean", 0.0),
               "latency_total_mean_s": a["inference_seconds"]["mean"] + e.get("preprocess_seconds_mean", 0.0)
               + e.get("second_pass_seconds_mean", 0.0)}
        if "two_pass" in e:
            row.update({f"two_pass_{k}": v for k, v in e["two_pass"].items()})
        if "deskew_applied" in e:
            row["deskew_applied"] = e["deskew_applied"]
        ft = a["full_text"]
        if "status" not in ft:
            row.update(full_text_cer=ft["normalized"]["corpus_cer"], full_text_wer=ft["normalized"]["corpus_wer"],
                       full_text_cer_strict=ft["strict"]["corpus_cer"])
        for sub, r in a["regions"].items():
            p = "" if sub == "all" else f"{sub}_"
            d = r["detection"]
            row.update({f"{p}e2e_cer": r["end_to_end_cer"], f"{p}matched_cer": r["recognition_matched_cer"],
                        f"{p}coverage": d["coverage"], f"{p}char_coverage": d["char_coverage"]})
            if r["gt_complete"]:
                row[f"{p}precision"] = d["precision"]
        for k in ("short_tokens", "quantities"):
            if k in e:
                row[f"{k}_coverage"] = e[k]["coverage"]
                row[f"{k}_detected"] = f"{e[k]['detected']}/{e[k]['total']}"
                row[f"{k}_exact_rate"] = e[k]["exact_rate"]
        if "unmatched_predictions" in e:
            row["unmatched_predictions"] = e["unmatched_predictions"]
        if "sensitivity_comma_cut" in a:
            row["full_text_cer_comma_cut"] = a["sensitivity_comma_cut"]["full_text_corpus_cer_normalized"]
        out[ds] = row
    return out


def per_image_rows(result: dict, ids) -> dict:
    """Item end-to-end CER and column merges for chosen images (the column-merge failures)."""
    ev = {r["id"]: r for r in result["per_image"]}
    ex = {r["id"]: r for r in result["extra"]}
    out = {}
    for i in ids:
        if i not in ev:
            continue
        it = ev[i]["regions"]["items"]
        out[i] = {"items_e2e_cer": it["end_to_end"]["chars"]["rate"],
                  "items_coverage": it["detection"]["coverage"],
                  "detections": ex[i]["detections"],
                  "column_merges": ex[i]["multi_line"]["tall_detections"],
                  "lines_in_column_merges": ex[i]["multi_line"]["gt_lines_in_tall"],
                  "merge_texts": [m["text"] for m in ex[i]["multi_line"]["examples"]]}
    return out


# metric -> (higher is better, shown as percent)
METRICS = {
    "full_text_cer": (False, True), "full_text_wer": (False, True), "full_text_cer_comma_cut": (False, True),
    "e2e_cer": (False, True), "matched_cer": (False, True), "coverage": (True, True),
    "char_coverage": (True, True), "precision": (True, True), "short_tokens_coverage": (True, True),
    "short_tokens_exact_rate": (True, True), "quantities_coverage": (True, True),
    "quantities_exact_rate": (True, True), "unmatched_predictions": (False, False),
    "items_e2e_cer": (False, True), "items_matched_cer": (False, True), "items_coverage": (True, True),
    "other_labelled_e2e_cer": (False, True), "other_labelled_coverage": (True, True),
    "column_merges": (False, False), "lines_in_column_merges": (False, False), "detections": (None, False),
    "latency_mean_s": (False, False), "latency_total_mean_s": (False, False), "preprocess_mean_s": (False, False),
    "deskew_applied": (None, False), "second_pass_mean_s": (False, False),
    "two_pass_suspects": (None, False), "two_pass_columns_split": (None, False), "two_pass_rereads": (None, False),
    "two_pass_pass2_boxes": (None, False),
}
TABLE_COLUMNS = {
    "sroie": ["full_text_cer", "full_text_wer", "full_text_cer_comma_cut", "e2e_cer", "matched_cer", "coverage",
              "char_coverage", "precision", "short_tokens_coverage", "unmatched_predictions", "column_merges",
              "detections", "latency_mean_s"],
    "cord": ["full_text_cer", "full_text_wer", "e2e_cer", "matched_cer", "coverage", "char_coverage", "precision",
             "short_tokens_coverage", "quantities_coverage", "quantities_exact_rate", "unmatched_predictions",
             "column_merges", "detections", "latency_mean_s"],
    "uniquedata": ["items_e2e_cer", "items_matched_cer", "items_coverage", "other_labelled_e2e_cer",
                   "other_labelled_coverage", "column_merges", "lines_in_column_merges", "detections",
                   "latency_mean_s"],
}


def _fmt(v, pct):
    if v is None:
        return "n/a"
    if isinstance(v, str):
        return v
    return f"{100 * v:.1f}%" if pct else (f"{v:.1f}" if isinstance(v, float) else str(v))


def _delta(v, b, pct):
    if v is None or b is None or isinstance(v, str):
        return ""
    d = v - b
    if pct:
        return f" ({'+' if d >= 0 else '−'}{abs(100 * d):.1f})"
    return f" ({'+' if d >= 0 else '−'}{abs(d):.1f})" if isinstance(d, float) else f" ({d:+d})"


def comparison_markdown(summaries: dict[str, dict], title: str, per_image: dict[str, dict] | None = None,
                        notes: list[str] | None = None, ref: str = "baseline", columns: dict | None = None) -> str:
    base = summaries[ref]
    L = [f"# {title}", "", f"Absolute value, with the change from `{ref}` in brackets "
         "(percentage points for rates). Rates are corpus-level (summed over images), text normalized.", ""]
    for n in notes or []:
        L.append(f"- {n}")
    for ds, cols in (columns or TABLE_COLUMNS).items():
        if ds not in base:
            continue
        L += ["", f"## {ds}", "", "| Config | " + " | ".join(cols) + " |", "|" + " --- |" * (len(cols) + 1)]
        for name, s in summaries.items():
            r = s[ds]
            L.append(f"| {name} | " + " | ".join(
                _fmt(r.get(c), METRICS[c][1]) + ("" if name == ref else _delta(r.get(c), base[ds].get(c), METRICS[c][1]))
                for c in cols) + " |")
    if per_image:
        L += ["", "## Column-merge images (UniqueData items)", "",
              "| Image | Config | Item e2e CER | Item coverage | Column merges | GT lines inside them | Their texts |",
              "| --- | --- | --- | --- | --- | --- | --- |"]
        ids = sorted({i for v in per_image.values() for i in v})
        for i in ids:
            b = per_image[ref].get(i, {})
            for name, rows in per_image.items():
                r = rows.get(i)
                if not r:
                    continue
                d = "" if name == ref else _delta(r["items_e2e_cer"], b.get("items_e2e_cer"), True)
                L.append(f"| {i} | {name} | {_fmt(r['items_e2e_cer'], True)}{d} | {_fmt(r['items_coverage'], True)} | "
                         f"{r['column_merges']} | {r['lines_in_column_merges']} | "
                         f"{', '.join('`' + t + '`' for t in r['merge_texts']) or '-'} |")
    return "\n".join(L) + "\n"


# --- selection -----------------------------------------------------------------------------------------------------

GUARDED = {"sroie": ["full_text_cer", "e2e_cer"], "cord": ["full_text_cer", "e2e_cer"],
           "uniquedata": ["other_labelled_e2e_cer"]}


def assess(summaries: dict[str, dict], ref: str = "baseline", latency_key: str = "latency_mean_s") -> dict:
    """Apply the pre-registered rule to every configuration other than `ref`."""
    base = summaries[ref]
    out = {}
    for name, s in summaries.items():
        if name == ref:
            continue
        pp = lambda ds, k: None if s[ds].get(k) is None or base[ds].get(k) is None else 100 * (s[ds][k] - base[ds][k])  # noqa: E731
        items = pp("uniquedata", "items_e2e_cer")
        short = [x for x in (pp("sroie", "short_tokens_coverage"), pp("cord", "short_tokens_coverage"),
                             pp("cord", "quantities_coverage")) if x is not None]
        regress = {f"{ds}.{k}": round(pp(ds, k), 2) for ds, ks in GUARDED.items() for k in ks
                   if pp(ds, k) is not None and pp(ds, k) > TOLERANCE_PP}
        if items is not None and items > TOLERANCE_PP:
            regress["uniquedata.items_e2e_cer"] = round(items, 2)
        if any(x < -TOLERANCE_PP for x in short):
            regress["short_token_coverage"] = [round(x, 2) for x in short]
        gain_items = items is not None and items <= -PRIMARY_MIN_GAIN_PP
        gain_short = any(x >= SHORT_MIN_GAIN_PP for x in short)
        lat = {ds: s[ds][latency_key] / base[ds][latency_key] for ds in s if base[ds].get(latency_key)}
        out[name] = {"items_e2e_change_pp": items, "short_coverage_change_pp": short,
                     "improves_items": gain_items, "improves_short_tokens": gain_short, "regressions": regress,
                     "latency_ratio": lat, "latency_flag": any(v > LATENCY_FLAG for v in lat.values()),
                     "promising": (gain_items or gain_short) and not regress}
    return out


# --- visualizations ------------------------------------------------------------------------------------------------

def _font(size):
    return ImageFont.load_default(size=size)


def side_by_side(preds: dict[str, dict], ground_truth: dict | None, box, *, show_text: bool, panel_side: int,
                 captions: dict[str, str] | None = None) -> Image.Image:
    """One panel per configuration, all cropped to the same box."""
    from ocr.visualize import render

    panels = []
    for name, p in preds.items():
        im = render(p, ground_truth, show_text=show_text, max_side=panel_side, box=box)
        cap = f"{name}: {p['num_detections']} detections" + (f" | {captions[name]}" if captions and name in captions else "")
        f = _font(max(12, panel_side // 45))
        head = Image.new("RGB", (im.width, f.size + 14), "white")
        ImageDraw.Draw(head).text((6, 6), cap, fill="black", font=f)
        tile = Image.new("RGB", (im.width, im.height + head.height), "white")
        tile.paste(head, (0, 0))
        tile.paste(im, (0, head.height))
        panels.append(tile)
    gap = 8
    W = sum(p.width for p in panels) + gap * (len(panels) - 1)
    H = max(p.height for p in panels)
    out = Image.new("RGB", (W, H), (200, 200, 200))
    x = 0
    for p in panels:
        out.paste(p, (x, 0))
        x += p.width + gap
    return out


def union_box(preds, ground_truth, w, h, margin=0.03):
    from ocr.visualize import _content_box

    bs = [_content_box(p, ground_truth, w, h, margin) for p in preds]
    return min(b[0] for b in bs), min(b[1] for b in bs), max(b[2] for b in bs), max(b[3] for b in bs)


def column_box(pred: dict, ground_truth: dict, pad: float = 0.15):
    """Frame around the baseline's column merges (vertical boxes, see measures), padded."""
    from .measures import multi_line

    segs = ground_truth["layers"]["segments"]["data"]
    tall_texts = multi_line(pred, segs)["examples"]
    if not tall_texts:
        return None
    from .measures import TALL_FACTOR, length, thickness
    from statistics import median

    ref = median(thickness(s["polygon"]) for s in segs)
    pts = [pt for d in pred["detections"] if thickness(d["polygon"]) >= TALL_FACTOR * ref
           and thickness(d["polygon"]) > length(d["polygon"]) for pt in d["polygon"]]
    x0, y0 = min(p[0] for p in pts), min(p[1] for p in pts)
    x1, y1 = max(p[0] for p in pts), max(p[1] for p in pts)
    W, H = pred["image"]["width"], pred["image"]["height"]
    px, py = pad * W, pad * (y1 - y0)
    return max(0, x0 - 2.5 * px), max(0, y0 - py), min(W, x1 + px), min(H, y1 + py)


def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=1, ensure_ascii=False, default=str) + "\n")


def config_table(names) -> str:
    d = config.readtext_defaults()
    L = ["| Config | Changed parameter | EasyOCR default |", "| --- | --- | --- |"]
    for n in names:
        o = config.CONFIGS.get(n) if n in config.CONFIGS else None
        if o is None and "+" in n:
            o = {k: v for part in n.split("+") for k, v in config.CONFIGS[part].items()}
        ch = ", ".join(f"{k}={v}" for k, v in (o or {}).items()) or "none"
        df = ", ".join(f"{k}={d[k]}" for k in (o or {})) or "-"
        L.append(f"| {n} | {ch} | {df} |")
    return "\n".join(L)
