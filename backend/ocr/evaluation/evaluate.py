"""Dataset-specific evaluation of OCR predictions against annotation records.

What each dataset supports (see docs/baseline_evaluation.md):
  SROIE       complete region-level transcription -> full-text CER/WER and region matching.
  CORD        complete word-level transcription inside the receipt, except blurred
              `dontcare` areas -> full-text and region matching after setting aside
              predictions outside the receipt outline or inside a dontcare area
              (they are counted, never silently dropped).
  UniqueData  only item/store/date/total lines are transcribed -> NO full-text score;
              region matching only, item lines reported separately from the other
              labelled lines; unmatched predictions are not penalised (unannotated text).
"""

from __future__ import annotations

from collections import Counter

from . import metrics
from .matching import match, point_in_polygon
from .text import LEVELS, Region, normalize, serialize


def prediction_regions(pred: dict) -> list[Region]:
    return [Region(id=f"p{d['index']}", polygon=d["polygon"], text=d["text"], confidence=d["confidence"])
            for d in pred["detections"]]


def gt_regions(record: dict, labels: set[str] | None = None) -> list[Region] | None:
    """Ground-truth segments (None if the record has no segments layer)."""
    seg = (record.get("layers") or {}).get("segments")
    if seg is None:
        return None
    return [Region(id=s["id"], polygon=s["polygon"], text=s["text"], label=s.get("label"))
            for s in seg["data"] if labels is None or s.get("label") in labels]


def full_text(gt: list[Region], pred: list[Region]) -> dict:
    out = {}
    for level in LEVELS:
        ref, hyp = serialize(gt, level), serialize(pred, level)
        out[level] = {"chars": metrics.char_errors(ref, hyp).to_dict(),
                      "words": metrics.word_errors(ref, hyp).to_dict(),
                      "bag_of_words": metrics.bag_of_words(normalize(ref, "normalized"), normalize(hyp, "normalized"))}
    return out


def regions(gt: list[Region], pred: list[Region], *, gt_complete: bool) -> dict:
    """Detection coverage, conditional (matched-only) and end-to-end region recognition."""
    m = match(gt, pred)
    level = "normalized"
    groups, cond_c, cond_w = [], metrics.ErrorCounts(0, 0, 0), metrics.ErrorCounts(0, 0, 0)
    strict_c = metrics.ErrorCounts(0, 0, 0)
    for g in m.groups:
        ref, hyp = serialize(g.gt, level), serialize(g.pred, level)
        c, w = metrics.char_errors(ref, hyp), metrics.word_errors(ref, hyp)
        sc = metrics.char_errors(serialize(g.gt, "strict"), serialize(g.pred, "strict"))
        cond_c, cond_w, strict_c = cond_c + c, cond_w + w, strict_c + sc
        confs = [p.confidence for p in g.pred if p.confidence is not None]
        groups.append({"kind": g.kind, "gt_ids": [r.id for r in g.gt], "pred_ids": [r.id for r in g.pred],
                       "gt_labels": sorted({r.label for r in g.gt if r.label}),
                       "gt_text": ref, "pred_text": hyp, "gt_text_strict": serialize(g.gt, "strict"),
                       "pred_text_strict": serialize(g.pred, "strict"), "char_distance": c.distance,
                       "cer": c.rate, "mean_confidence": sum(confs) / len(confs) if confs else None})
    missed_chars = sum(len(normalize(r.text, level)) for r in m.missed)
    missed_words = sum(len(metrics.words(normalize(r.text, level))) for r in m.missed)
    e2e_c = cond_c + metrics.ErrorCounts(missed_chars, missed_chars, 0)
    e2e_w = cond_w + metrics.ErrorCounts(missed_words, missed_words, 0)
    unmatched_chars = sum(len(normalize(p.text, level)) for p in m.unmatched)
    if gt_complete:  # unmatched predictions are spurious text: count them as insertions
        e2e_c = e2e_c + metrics.ErrorCounts(unmatched_chars, 0, unmatched_chars)
        unmatched_words = sum(len(metrics.words(normalize(p.text, level))) for p in m.unmatched)
        e2e_w = e2e_w + metrics.ErrorCounts(unmatched_words, 0, unmatched_words)
    gt_chars = sum(len(normalize(r.text, level)) for r in gt)
    matched_gt = sum(len(g.gt) for g in m.groups)
    matched_pred = sum(len(g.pred) for g in m.groups)
    return {
        "gt_complete": gt_complete,
        "detection": {
            "gt_regions": len(gt), "gt_regions_matched": matched_gt, "gt_regions_missed": len(m.missed),
            "coverage": None if not gt else matched_gt / len(gt),
            "gt_chars": gt_chars, "gt_chars_missed": missed_chars,
            "char_coverage": None if not gt_chars else 1 - missed_chars / gt_chars,
            "pred_regions": len(pred), "pred_regions_matched": matched_pred,
            "pred_regions_unmatched": len(m.unmatched), "pred_chars_unmatched": unmatched_chars,
            "precision": (matched_pred / len(pred) if pred else None) if gt_complete else None,
            "group_kinds": dict(Counter(g.kind for g in m.groups)),
        },
        "recognition_matched": {"level": level, "chars": cond_c.to_dict(), "words": cond_w.to_dict(),
                                "chars_strict": strict_c.to_dict()},
        "end_to_end": {"level": level, "chars": e2e_c.to_dict(), "words": e2e_w.to_dict(),
                       "counts_unmatched_predictions": gt_complete},
        "groups": groups,
        "missed": [{"id": r.id, "label": r.label, "text": r.text} for r in m.missed],
        "unmatched": [{"id": p.id, "text": p.text, "confidence": p.confidence} for p in m.unmatched],
    }


def cord_split_predictions(record: dict, pred: list[Region]) -> tuple[list[Region], list[Region], list[Region]]:
    """(kept, outside_receipt, in_dontcare) by each prediction's box centre."""
    regs = ((record["layers"].get("regions") or {}).get("data")) or []
    roi = [r["polygon"] for r in regs if r["label"] == "receipt"]
    dont = [r["polygon"] for r in regs if r["label"] == "dontcare"]
    kept, outside, ignored = [], [], []
    for p in pred:
        x, y = p.center
        if roi and not any(point_in_polygon(x, y, poly) for poly in roi):
            outside.append(p)
        elif any(point_in_polygon(x, y, poly) for poly in dont):
            ignored.append(p)
        else:
            kept.append(p)
    return kept, outside, ignored


def evaluate_sample(dataset: str, record: dict | None, prediction: dict) -> dict:
    """Everything for one image. `record` None means no ground truth is available."""
    pred = prediction_regions(prediction)
    out = {
        "id": prediction["image"]["id"], "dataset": dataset, "split": (record or {}).get("split"),
        "image": {k: prediction["image"].get(k) for k in ("width", "height", "format", "sha256")},
        "confidence": metrics.confidence_stats([p.confidence for p in pred]),
        "inference_seconds": prediction["timing"]["inference_seconds"],
        "device": prediction["engine"]["device"],
    }
    if record is None or gt_regions(record) is None:
        out["full_text"] = {"status": "not_evaluated", "reason": "no ground truth / no segments layer"}
        out["regions"] = {"status": "not_evaluated", "reason": "no ground truth / no segments layer"}
        return out
    if record["image"]["sha256"] != prediction["image"]["sha256"]:
        raise ValueError(f"{out['id']}: prediction was made on a different image than the annotation")
    gt = gt_regions(record)
    if dataset == "sroie":
        out["full_text"] = full_text(gt, pred)
        out["regions"] = {"all": regions(gt, pred, gt_complete=True)}
        # Sensitivity analysis (not the main metric): this SROIE edition cuts every transcription at its
        # first comma (no ground-truth region contains one). Scoring predictions cut the same way shows
        # how much of the error comes from that annotation defect. Raw predictions are unchanged.
        cut = [Region(id=p.id, polygon=p.polygon, text=p.text.split(",", 1)[0], confidence=p.confidence)
               for p in pred]
        out["sensitivity_comma_cut"] = {"full_text": full_text(gt, cut),
                                        "regions": {"all": regions(gt, cut, gt_complete=True)}}
    elif dataset == "cord":
        kept, outside, ignored = cord_split_predictions(record, pred)
        out["ignored_predictions"] = {"outside_receipt": len(outside), "in_dontcare": len(ignored),
                                      "texts": [p.text for p in outside + ignored]}
        out["full_text"] = full_text(gt, kept)
        out["regions"] = {"all": regions(gt, kept, gt_complete=True)}
    elif dataset == "uniquedata":
        out["full_text"] = {"status": "not_evaluated",
                            "reason": "only item/store/date/total lines are transcribed (partial ground truth)"}
        out["regions"] = {
            "items": regions(gt_regions(record, {"item"}), pred, gt_complete=False),
            "other_labelled": regions(gt_regions(record, {"shop", "date_time", "total"}), pred, gt_complete=False),
        }
    else:
        out["full_text"] = {"status": "not_evaluated", "reason": f"no evaluation rule for dataset {dataset!r}"}
        out["regions"] = {"status": "not_evaluated", "reason": f"no evaluation rule for dataset {dataset!r}"}
    return out


# --- aggregation -------------------------------------------------------------------------------------------------

def _sum_counts(dicts: list[dict]) -> dict:
    t = metrics.ErrorCounts(0, 0, 0)
    for d in dicts:
        t = t + metrics.ErrorCounts(d["distance"], d["ref_len"], d["hyp_len"])
    return t.to_dict()


def aggregate(per_image: list[dict]) -> dict:
    """Per dataset: corpus-level (summed) and per-image (averaged) metrics."""
    out = {}
    for ds in sorted({r["dataset"] for r in per_image}):
        rows = [r for r in per_image if r["dataset"] == ds]
        confs = [r["confidence"] for r in rows]
        n_det = sum(c["detections"] for c in confs)
        n_low = sum(c["low_confidence"] for c in confs)
        agg = {
            "images": len(rows),
            "detections": n_det,
            "mean_confidence_per_detection": (sum((c["mean_confidence"] or 0) * c["detections"] for c in confs)
                                              / n_det if n_det else None),
            "low_confidence": n_low, "low_confidence_proportion": n_low / n_det if n_det else None,
            "inference_seconds": metrics.summarize([r["inference_seconds"] for r in rows]),
            "inference_seconds_total": sum(r["inference_seconds"] for r in rows),
        }
        ft = [r["full_text"] for r in rows if "status" not in r["full_text"]]
        if ft:
            agg["full_text"] = {}
            for level in LEVELS:
                agg["full_text"][level] = {
                    "corpus_cer": _sum_counts([f[level]["chars"] for f in ft])["rate"],
                    "corpus_wer": _sum_counts([f[level]["words"] for f in ft])["rate"],
                    "per_image_cer": metrics.summarize([f[level]["chars"]["rate"] for f in ft]),
                    "per_image_wer": metrics.summarize([f[level]["words"]["rate"] for f in ft]),
                }
            bow = [f["normalized"]["bag_of_words"] for f in ft]
            m, nr, nh = (sum(b[k] for b in bow) for k in ("matched", "ref_words", "hyp_words"))
            agg["full_text"]["bag_of_words_normalized"] = {"recall": m / nr if nr else None,
                                                           "precision": m / nh if nh else None}
            agg["full_text"]["images_evaluated"] = len(ft)
        else:
            agg["full_text"] = {"status": "not_evaluated",
                                "reason": rows[0]["full_text"].get("reason") if rows else None}
        subsets = sorted({k for r in rows if "status" not in r["regions"] for k in r["regions"]})
        agg["regions"] = {}
        for sub in subsets:
            rs = [r["regions"][sub] for r in rows if sub in r["regions"]]
            det = Counter()
            kinds = Counter()
            for x in rs:
                d = x["detection"]
                for k in ("gt_regions", "gt_regions_matched", "gt_regions_missed", "gt_chars", "gt_chars_missed",
                          "pred_regions", "pred_regions_matched", "pred_regions_unmatched", "pred_chars_unmatched"):
                    det[k] += d[k]
                kinds.update(d["group_kinds"])
            complete = rs[0]["gt_complete"]
            agg["regions"][sub] = {
                "gt_complete": complete,
                "detection": {**dict(det),
                              "coverage": det["gt_regions_matched"] / det["gt_regions"] if det["gt_regions"] else None,
                              "char_coverage": 1 - det["gt_chars_missed"] / det["gt_chars"] if det["gt_chars"] else None,
                              "precision": (det["pred_regions_matched"] / det["pred_regions"]
                                            if complete and det["pred_regions"] else None),
                              "group_kinds": dict(kinds)},
                "recognition_matched_cer": _sum_counts([x["recognition_matched"]["chars"] for x in rs])["rate"],
                "recognition_matched_cer_strict": _sum_counts([x["recognition_matched"]["chars_strict"] for x in rs])["rate"],
                "recognition_matched_wer": _sum_counts([x["recognition_matched"]["words"] for x in rs])["rate"],
                "end_to_end_cer": _sum_counts([x["end_to_end"]["chars"] for x in rs])["rate"],
                "end_to_end_wer": _sum_counts([x["end_to_end"]["words"] for x in rs])["rate"],
                "per_image_end_to_end_cer": metrics.summarize([x["end_to_end"]["chars"]["rate"] for x in rs]),
                "exact_group_matches": sum(g["cer"] == 0 for x in rs for g in x["groups"]),
                "groups": sum(len(x["groups"]) for x in rs),
            }
        sens = [r["sensitivity_comma_cut"] for r in rows if r.get("sensitivity_comma_cut")]
        if sens:
            agg["sensitivity_comma_cut"] = {
                "note": "predictions cut at their first comma, like this SROIE edition's ground truth",
                "full_text_corpus_cer_normalized": _sum_counts([x["full_text"]["normalized"]["chars"] for x in sens])["rate"],
                "full_text_corpus_wer_normalized": _sum_counts([x["full_text"]["normalized"]["words"] for x in sens])["rate"],
                "regions_recognition_matched_cer": _sum_counts(
                    [x["regions"]["all"]["recognition_matched"]["chars"] for x in sens])["rate"],
                "regions_end_to_end_cer": _sum_counts([x["regions"]["all"]["end_to_end"]["chars"] for x in sens])["rate"],
            }
        ign = [r.get("ignored_predictions") for r in rows if r.get("ignored_predictions")]
        if ign:
            agg["ignored_predictions"] = {"outside_receipt": sum(i["outside_receipt"] for i in ign),
                                          "in_dontcare": sum(i["in_dontcare"] for i in ign)}
        out[ds] = agg
    return out
