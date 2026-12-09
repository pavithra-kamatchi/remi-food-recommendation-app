"""Evaluation: metrics, normalization/reading order, spatial matching, dataset rules,
aggregation, serialization, and visualization. All inputs here are small SYNTHETIC examples."""

import json

import pytest
from PIL import Image

from ocr.evaluation import metrics
from ocr.evaluation.analysis import analyze, classify
from ocr.evaluation.evaluate import aggregate, evaluate_sample, regions
from ocr.evaluation.matching import match, point_in_polygon
from ocr.evaluation.text import Region, normalize, reading_order, serialize


def box(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def R(id, b, text, conf=None, label=None):
    return Region(id=id, polygon=box(*b), text=text, confidence=conf, label=label)


# --- metrics -----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("a, b, d", [
    ("", "", 0), ("abc", "", 3), ("", "abc", 3), ("kitten", "sitting", 3), ("flaw", "lawn", 2),
    ("TOTAL", "T0TAL", 1), ("abc", "abc", 0), (["a", "b"], ["b"], 1),
])
def test_levenshtein_known_values(a, b, d):
    assert metrics.levenshtein(a, b) == d
    assert metrics.levenshtein(b, a) == d  # symmetric


def test_align_reconstructs_distance_and_ops():
    ops = metrics.align("TOTAL 5.11", "T0TAL5.11")
    assert sum(op != "=" for op, _, _ in ops) == metrics.levenshtein("TOTAL 5.11", "T0TAL5.11") == 2
    assert ("S", "O", "0") in ops and ("D", " ", None) in ops


def test_cer_wer_definitions():
    assert metrics.cer("abcd", "abxd") == 0.25
    assert metrics.wer("GV MILK 2.98", "GV MLK 2.98") == pytest.approx(1 / 3)
    assert metrics.cer("ab", "abcdef") == 2.0  # insertions can push the rate above 1


def test_empty_prediction_and_empty_reference():
    assert metrics.cer("milk", "") == 1.0 and metrics.wer("milk 2", "") == 1.0
    assert metrics.cer("", "") is None and metrics.cer("", "noise") is None  # undefined, not 0
    assert metrics.char_errors("", "noise").to_dict() == {"distance": 5, "ref_len": 0, "hyp_len": 5, "rate": None}


def test_corpus_rate_weights_by_length_unlike_per_image_mean():
    a, b = metrics.char_errors("a", "b"), metrics.char_errors("abcdefghij", "abcdefghij")
    assert metrics.corpus_rate([a, b]) == pytest.approx(1 / 11)
    assert metrics.summarize([a.rate, b.rate])["mean"] == 0.5
    assert metrics.summarize([None, 0.2])["undefined"] == 1 and metrics.summarize([])["mean"] is None


def test_bag_of_words_is_order_independent():
    assert metrics.bag_of_words("A B C", "C B A") == {"matched": 3, "ref_words": 3, "hyp_words": 3,
                                                      "recall": 1.0, "precision": 1.0}
    assert metrics.bag_of_words("A A", "A")["recall"] == 0.5


def test_confidence_stats():
    s = metrics.confidence_stats([0.9, 0.4, 0.49999, 0.5])
    assert s["low_confidence"] == 2 and s["low_confidence_proportion"] == 0.5
    assert metrics.confidence_stats([])["mean_confidence"] is None


# --- normalization and reading order -----------------------------------------------------------------------------

def test_normalization_levels():
    assert normalize("  Gv  mlk\t2% ", "strict") == "  Gv  mlk\t2% "
    assert normalize("  Gv  mlk\t2% ", "normalized") == "GV MLK 2%"
    assert normalize("ＴＯＴＡＬ", "normalized") == "TOTAL"  # NFKC full-width
    with pytest.raises(ValueError):
        normalize("x", "lenient")


def test_reading_order_groups_lines_then_left_to_right():
    regs = [R("price", (300, 102, 340, 118), "2.98"), R("name", (10, 100, 120, 120), "MILK"),
            R("hdr", (50, 10, 200, 40), "STORE"), R("total", (10, 200, 80, 220), "TOTAL")]
    assert [[r.id for r in line] for line in reading_order(regs)] == [["hdr"], ["name", "price"], ["total"]]
    assert serialize(regs, "strict") == "STORE MILK 2.98 TOTAL"


def test_reading_order_does_not_merge_adjacent_lines():
    regs = [R("a", (0, 0, 50, 20), "A"), R("b", (0, 22, 50, 42), "B")]
    assert len(reading_order(regs)) == 2


# --- spatial matching --------------------------------------------------------------------------------------------

def test_one_to_one_split_merge_and_misses():
    gt = [R("g1", (0, 0, 100, 20), "MILK 2.98"),       # split into two predictions
          R("g2", (0, 40, 40, 60), "GV"), R("g3", (50, 40, 100, 60), "EGGS"),  # merged by one prediction
          R("g4", (0, 80, 100, 100), "TOTAL"),         # 1:1
          R("g5", (0, 120, 10, 130), "1")]             # missed
    pred = [R("p1", (0, 0, 55, 20), "MILK", 0.9), R("p2", (60, 0, 100, 20), "2.98", 0.8),
            R("p3", (0, 40, 100, 60), "GV EGGS", 0.7), R("p4", (2, 80, 98, 100), "T0TAL", 0.4),
            R("p5", (200, 200, 260, 220), "NOISE", 0.3)]  # unmatched
    m = match(gt, pred)
    kinds = {tuple(r.id for r in g.gt): g.kind for g in m.groups}
    assert kinds == {("g1",): "split", ("g2", "g3"): "merge", ("g4",): "1:1"}
    assert [r.id for r in m.missed] == ["g5"] and [r.id for r in m.unmatched] == ["p5"]


def test_small_overlap_is_not_a_match():
    m = match([R("g", (0, 0, 100, 20), "X")], [R("p", (90, 0, 190, 20), "Y")])
    assert m.groups == [] and len(m.missed) == 1 and len(m.unmatched) == 1


def test_region_metrics_penalise_misses_and_only_complete_gt_penalises_extras():
    gt = [R("g1", (0, 0, 100, 20), "MILK"), R("g2", (0, 40, 100, 60), "EGGS")]
    pred = [R("p1", (0, 0, 100, 20), "MILK", 0.9), R("p2", (0, 200, 100, 220), "XX", 0.5)]
    complete = regions(gt, pred, gt_complete=True)
    assert complete["recognition_matched"]["chars"]["rate"] == 0.0  # conditional: only the matched MILK
    assert complete["detection"]["coverage"] == 0.5 and complete["detection"]["char_coverage"] == 0.5
    assert complete["end_to_end"]["chars"]["distance"] == 4 + 2  # EGGS deleted + XX inserted
    assert complete["detection"]["precision"] == 0.5
    # an unmatched prediction's words are inserted words: they count in distance AND hypothesis length
    assert complete["end_to_end"]["words"] == {"distance": 1 + 1, "ref_len": 2, "hyp_len": 1 + 1, "rate": 1.0}
    assert complete["end_to_end"]["chars"]["hyp_len"] == 4 + 2
    partial = regions(gt, pred, gt_complete=False)
    assert partial["end_to_end"]["chars"]["distance"] == 4 and partial["detection"]["precision"] is None


def test_no_predictions_at_all():
    r = regions([R("g", (0, 0, 10, 10), "A")], [], gt_complete=True)
    assert r["detection"]["coverage"] == 0 and r["end_to_end"]["chars"]["rate"] == 1.0
    assert r["recognition_matched"]["chars"]["rate"] is None  # nothing matched: undefined, not perfect


def test_point_in_polygon():
    sq = box(0, 0, 10, 10)
    assert point_in_polygon(5, 5, sq) and not point_in_polygon(15, 5, sq)


# --- dataset rules -----------------------------------------------------------------------------------------------

def prediction(dets, sha="0" * 64):
    return {"image": {"id": "x", "width": 200, "height": 300, "format": "JPEG", "sha256": sha},
            "engine": {"device": "cpu"}, "timing": {"inference_seconds": 1.5},
            "detections": [{"index": i, "polygon": box(*b), "text": t, "confidence": c} for i, (b, t, c) in enumerate(dets)]}


def record(segments, regions_layer=None, sha="0" * 64):
    return {"split": "dev", "image": {"sha256": sha},
            "layers": {"segments": {"coverage": "complete", "data": [
                {"id": f"s{i}", "polygon": box(*b), "text": t, "label": lab} for i, (b, t, lab) in enumerate(segments)]},
                "regions": regions_layer}}


def test_missing_ground_truth_is_reported_not_scored():
    out = evaluate_sample("sroie", None, prediction([((0, 0, 10, 10), "A", 0.9)]))
    assert out["full_text"]["status"] == "not_evaluated" and out["regions"]["status"] == "not_evaluated"
    rec = {"split": "dev", "image": {"sha256": "0" * 64}, "layers": {"segments": None}}
    assert evaluate_sample("sroie", rec, prediction([]))["full_text"]["status"] == "not_evaluated"


def test_prediction_for_another_image_is_rejected():
    with pytest.raises(ValueError, match="different image"):
        evaluate_sample("sroie", record([((0, 0, 10, 10), "A", None)]), prediction([], sha="1" * 64))


def test_uniquedata_has_no_full_text_and_separates_items():
    rec = record([((0, 0, 100, 20), "MILK 2.98", "item"), ((0, 50, 100, 70), "WALMART", "shop")])
    out = evaluate_sample("uniquedata", rec, prediction([((0, 0, 100, 20), "MILK 2.98", 0.9),
                                                         ((0, 200, 100, 220), "UNANNOTATED", 0.9)]))
    assert out["full_text"]["status"] == "not_evaluated"
    assert out["regions"]["items"]["end_to_end"]["chars"]["rate"] == 0.0  # extra text not penalised
    assert out["regions"]["other_labelled"]["detection"]["coverage"] == 0.0  # WALMART missed, still counted


def test_cord_sets_aside_predictions_in_unannotated_areas_and_counts_them():
    regs = {"coverage": "complete", "data": [{"label": "receipt", "polygon": box(0, 0, 200, 200)},
                                             {"label": "dontcare", "polygon": box(0, 100, 200, 150)}]}
    rec = record([((10, 10, 60, 30), "NASI", "menu.nm")], regs)
    out = evaluate_sample("cord", rec, prediction([((10, 10, 60, 30), "NASI", 0.9),
                                                   ((10, 110, 60, 130), "BLUR", 0.2),
                                                   ((10, 250, 60, 270), "TABLE", 0.5)]))
    assert out["ignored_predictions"]["in_dontcare"] == 1 and out["ignored_predictions"]["outside_receipt"] == 1
    assert out["full_text"]["normalized"]["chars"]["rate"] == 0.0


def test_aggregate_and_serialization():
    rec = record([((0, 0, 100, 20), "MILK", None), ((0, 40, 100, 60), "EGGS", None)])
    rows = [evaluate_sample("sroie", rec, prediction([((0, 0, 100, 20), "MILK", 0.9)])),
            evaluate_sample("sroie", rec, prediction([((0, 0, 100, 20), "MILK", 0.3), ((0, 40, 100, 60), "EGG5", 0.6)]))]
    agg = aggregate(rows)["sroie"]
    assert agg["images"] == 2 and agg["detections"] == 3 and agg["low_confidence"] == 1
    # corpus CER: image 1 = 5/9 ("MILK EGGS" vs "MILK"), image 2 = 1/9
    assert agg["full_text"]["normalized"]["corpus_cer"] == pytest.approx(6 / 18)
    assert agg["regions"]["all"]["detection"]["coverage"] == 0.75
    assert json.loads(json.dumps({"rows": rows, "agg": agg})) == {"rows": rows, "agg": agg}
    ea = analyze(rows)
    assert ea["sroie/all"]["missed"]["count"] == 1
    assert [tuple(x) for x in ea["sroie/all"]["top_substitutions"]] == [("S->5", 1)]


@pytest.mark.parametrize("gt, pred, cat", [
    ("TOTAL", "TOTAL", "exact"), ("Total", "TOTAL", "case_only"), ("SUB TOTAL", "SUBTOTAL", "whitespace_only"),
    ("10.000", "10.OOO", "confusable_only"), ("5.11", "511", "punctuation_only"), ("MILK", "MLK", "other"),
])
def test_error_categories(gt, pred, cat):
    assert classify(gt, pred, normalize(gt, "normalized"), normalize(pred, "normalized")) == cat


# --- visualization -----------------------------------------------------------------------------------------------

def test_visualization_writes_new_file_and_leaves_original_untouched(tmp_path):
    from ocr import visualize

    img = tmp_path / "r.png"
    Image.new("RGB", (300, 200), "white").save(img)
    before = img.read_bytes()
    pred = prediction([((10, 10, 100, 40), "MILK", 0.95), ((10, 60, 100, 90), "EGGS", 0.6),
                       ((10, 110, 100, 140), "??", 0.1)])
    pred["image"].update(path=str(img), width=300, height=200)
    ppath = tmp_path / "pred.json"
    ppath.write_text(json.dumps(pred))
    out = visualize.visualize_file(ppath, tmp_path / "out" / "r.jpg", ground_truth=False, crop=False)
    assert img.read_bytes() == before and out.exists()
    with Image.open(out) as o:
        assert o.size == (300, 200)
        px = o.convert("RGB").load()
        colours = {px[10, y] for y in range(10, 141)}
    near = lambda c, t: all(abs(a - b) < 60 for a, b in zip(c, t))  # noqa: E731 (JPEG blurs colours a little)
    assert any(near(c, visualize.GREEN) for c in colours) and any(near(c, visualize.RED) for c in colours)
    with pytest.raises(ValueError, match="overwrite"):
        visualize.visualize_file(ppath, img, ground_truth=False)


def test_visualization_colour_convention():
    from ocr.visualize import AMBER, GREEN, RED, confidence_color

    assert confidence_color(0.8) == GREEN and confidence_color(0.79) == AMBER
    assert confidence_color(0.5) == AMBER and confidence_color(0.49) == RED


def test_visualization_rejects_mismatched_image(tmp_path):
    from ocr.visualize import render

    img = tmp_path / "r.png"
    Image.new("RGB", (50, 50)).save(img)
    pred = prediction([])
    pred["image"].update(path=str(img), width=300, height=200)
    with pytest.raises(ValueError, match="size differs"):
        render(pred)


def test_polygon_clipping_areas():
    from ocr.evaluation.matching import clip, polygon_area

    sq = box(0, 0, 10, 10)
    assert polygon_area(clip(sq, box(5, 5, 15, 15))) == 25
    assert polygon_area(clip(sq, sq[::-1])) == 100  # orientation does not matter
    assert clip(sq, box(20, 20, 30, 30)) == []


def test_rotated_lines_do_not_chain_neighbouring_rows():
    """A long line rotated 2 degrees has a bounding box as tall as two rows; exact polygons keep rows apart."""
    from ocr.dataprep.common import rotated_rect_to_polygon

    rows = [Region(id=f"g{i}", polygon=rotated_rect_to_polygon(0, 30 * i, 600, 30 * i + 20, 2.0), text=f"ROW{i}")
            for i in range(4)]
    preds = [Region(id=f"p{i}", polygon=rotated_rect_to_polygon(0, 30 * i, 600, 30 * i + 20, 2.0),
                    text=f"ROW{i}", confidence=0.9) for i in range(4)]
    m = match(rows, preds)
    assert [g.kind for g in m.groups] == ["1:1"] * 4
