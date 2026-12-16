"""Physical row reconstruction (ocr/rows.py) and its evaluation helpers (ocr/experiments/rows_eval.py).

Synthetic receipts only. Boxes are axis-aligned unless a test says otherwise, as EasyOCR produces them;
a word of height h and length w printed at angle d gets the axis-aligned box an OCR detector would draw
around it (height h cos d + w sin d).
"""

import copy
import json
import math
import random

import pytest

from ocr import rows as R
from ocr.experiments import rows_eval as E


def box(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def pred(dets):
    return {"image": {"id": "synthetic"},
            "detections": [{"index": i, "polygon": p, "text": t, "confidence": 0.9} for i, (p, t) in enumerate(dets)]}


def tilted_word(cx, cy, w, h, deg):
    """Axis-aligned box around a word of size w x h centred at (cx, cy) and rotated by deg."""
    d = math.radians(deg)
    W = w * math.cos(abs(d)) + h * math.sin(abs(d))
    T = h * math.cos(abs(d)) + w * math.sin(abs(d))
    return box(cx - W / 2, cy - T / 2, cx + W / 2, cy + T / 2)


def receipt(lines, h=20, deg=0.0, origin=(100, 100), pitch=None):
    """lines: list of rows, each a list of (x_offset, width, text). Rows `pitch` apart (default 1.5 h),
    the whole receipt rotated by deg about the origin."""
    pitch = pitch or 1.5 * h
    d = math.radians(deg)
    out = []
    for k, words in enumerate(lines):
        for x, w, t in words:
            u, v = x + w / 2, k * pitch
            cx = origin[0] + u * math.cos(d) - v * math.sin(d)
            cy = origin[1] + u * math.sin(d) + v * math.cos(d)
            out.append((tilted_word(cx, cy, w, h, deg), t))
    return pred(out)


ITEMS = [[(0, 140, f"ITEM {k}"), (170, 120, f"00{k}12345"), (330, 60, f"{k}.99")] for k in range(8)]


def groups(layout):
    """Rows as tuples of detection texts, in reading order (ambiguous rows included)."""
    return [tuple(d["text"] for d in r["detections"]) for r in layout["rows"]]


def expected_rows(lines):
    return [tuple(t for _, _, t in sorted(words)) for words in lines]


# --- basics --------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("fn", [R.reconstruct, R.baseline])
def test_empty_input(fn):
    out = fn({"image": {"id": "x"}, "detections": []})
    assert out["rows"] == [] and out["assignment"] == {} and out["num_detections"] == 0 and out["num_rows"] == 0


def test_rows_sorted_left_to_right_and_top_to_bottom():
    lines = [[(200, 60, "B"), (0, 120, "A")], [(0, 80, "C"), (150, 60, "D"), (300, 40, "E")]]
    out = R.reconstruct(receipt(lines))
    assert groups(out) == [("A", "B"), ("C", "D", "E")]
    assert [r["text"] for r in out["rows"]] == ["A B", "C D E"]
    assert [r["row_id"] for r in out["rows"]] == ["r0", "r1"] and [r["reading_order"] for r in out["rows"]] == [0, 1]
    assert [d["reading_order"] for r in out["rows"] for d in r["detections"]] == [0, 1, 2, 3, 4]


def test_single_detection():
    out = R.reconstruct(pred([(box(0, 0, 50, 20), "ONLY")]))
    assert groups(out) == [("ONLY",)] and out["assignment"] == {"p0": "r0"}


# --- geometry: tilt, scale, font sizes, spacing --------------------------------------------------------------------

@pytest.mark.parametrize("deg", [-6, -3, 3, 6])
def test_tilted_receipt(deg):
    p = receipt(ITEMS, deg=deg)
    out = R.reconstruct(p)
    assert groups(out) == expected_rows(ITEMS)
    assert out["angle_deg"] == pytest.approx(deg, abs=0.5)


def test_tilt_defeats_the_fixed_tolerance_baseline():
    """At 3 deg a 500-px line drifts 26 px: the fixed 10-px tolerance cannot hold it together (the motivation)."""
    assert groups(R.baseline(receipt(ITEMS, deg=3))) != expected_rows(ITEMS)


def test_scale_invariance():
    """Distances are in units of the median text height: the same receipt at 4x resolution groups the same."""
    lines = [[(0, 140, "A"), (330, 60, "1.00")], [(0, 100, "B"), (330, 60, "2.00")]]
    small = receipt(lines, h=12, pitch=15)
    big = copy.deepcopy(small)
    for d in big["detections"]:
        d["polygon"] = [[4 * x, 4 * y] for x, y in d["polygon"]]
    assert groups(R.reconstruct(small)) == groups(R.reconstruct(big)) == expected_rows(lines)
    # the fixed pixel tolerance is not scale-invariant: 4 x 15 px pitch is fine, but 4 x a 3 px offset is not
    off = pred([(box(0, 0, 140, 12), "A"), (box(330, 3, 390, 15), "1.00")])
    off4 = pred([(box(0, 0, 560, 48), "A"), (box(1320, 12, 1560, 60), "1.00")])
    assert len(R.baseline(off)["rows"]) == 1 and len(R.baseline(off4)["rows"]) == 2
    assert len(R.reconstruct(off)["rows"]) == len(R.reconstruct(off4)["rows"]) == 1


def test_different_text_heights():
    """A large header, a mixed-size total line and small item lines, with no cross-size merges."""
    p = pred([(box(100, 0, 400, 50), "STORE"),                       # header, 50 px
              (box(0, 70, 200, 88), "MILK"), (box(330, 70, 390, 88), "1.00"),
              (box(0, 95, 200, 113), "EGGS"), (box(330, 95, 390, 113), "2.00"),
              (box(0, 125, 150, 155), "TOTAL"), (box(330, 130, 390, 150), "3.00")])  # 30 px next to 20 px
    assert groups(R.reconstruct(p)) == [("STORE",), ("MILK", "1.00"), ("EGGS", "2.00"), ("TOTAL", "3.00")]


def test_closely_spaced_rows_stay_separate():
    lines = [[(0, 140, f"ITEM{k}"), (330, 60, f"{k}.00")] for k in range(6)]
    assert groups(R.reconstruct(receipt(lines, h=20, pitch=21))) == expected_rows(lines)


def test_misaligned_price_column():
    """Prices printed 0.35 h lower than their descriptions (a common print offset) still join their row."""
    p = pred([x for k in range(5) for x in ((box(0, 30 * k, 140, 30 * k + 20), f"ITEM{k}"),
                                            (box(330, 30 * k + 7, 390, 30 * k + 27), f"{k}.00"))])
    assert groups(R.reconstruct(p)) == [(f"ITEM{k}", f"{k}.00") for k in range(5)]


def test_perspective_tilt_that_changes_down_the_receipt():
    """Rows tilt 0 deg at the top and 6 deg at the bottom (perspective): the local slope prior follows it."""
    dets = []
    for k in range(14):
        deg = 6 * k / 13
        v = 100 + 32 * k
        for x, w, t in ((0, 140, f"ITEM{k}"), (170, 120, f"CODE{k}"), (330, 60, f"{k}.00")):
            u = x + w / 2
            cy = v + u * math.tan(math.radians(deg))
            dets.append((tilted_word(100 + u, cy, w, 20, deg), t))
    out = R.reconstruct(pred(dets))
    assert groups(out) == [(f"ITEM{k}", f"CODE{k}", f"{k}.00") for k in range(14)]


# --- ambiguity: tall boxes, transitive chains, competing rows --------------------------------------------------------

def test_tall_merged_column_is_ambiguous_and_rows_survive():
    lines = [[(0, 140, f"ITEM{k}")] for k in range(6)]
    p = receipt(lines)
    p["detections"].append({"index": 6, "polygon": box(330, 100, 370, 100 + 5 * 30 + 20), "text": "1 2 3 4 5 6",
                            "confidence": 0.4})
    out = R.reconstruct(p)
    amb = [r for r in out["rows"] if r["kind"] == "ambiguous"]
    assert len(amb) == 1 and amb[0]["detection_ids"] == ["p6"] and "tall_box" in amb[0]["flags"]
    assert [g for g in groups(out) if g != ("1 2 3 4 5 6",)] == expected_rows(lines)
    assert out["num_ambiguous"] == 1 and out["num_rows"] == 6
    # ordered by its top edge (y = 100, the first row's centre line): next to the first row, before the second
    assert amb[0]["reading_order"] in (0, 1) and groups(out)[2] == ("ITEM1",)


def test_bridge_box_does_not_merge_two_rows():
    """B straddles rows 1 and 2 (1.6 h, below the tall threshold). Single linkage would chain A1-B-A2."""
    p = pred([(box(0, 0, 140, 20), "A1"), (box(330, 0, 390, 20), "P1"),
              (box(0, 24, 140, 44), "A2"), (box(330, 24, 390, 44), "P2"),
              (box(170, 6, 300, 38), "B")])
    rows_of = {d["text"]: r["row_id"] for r in R.reconstruct(p)["rows"] for d in r["detections"]}
    assert rows_of["A1"] == rows_of["P1"] != rows_of["A2"] == rows_of["P2"]


def test_staircase_is_not_chained_into_one_row():
    """Each box is 0.45 h below its left neighbour: every adjacent pair is compatible, the ends are 2.7 h apart.
    Context rows fix the orientation at 0, so the staircase cannot pass as a tilted line (alone, it would be
    geometrically indistinguishable from a 7 deg line, and grouping it as one would be right)."""
    ys = (-90, -60, -30, 110, 140, 170)  # within the +-6 h local-orientation window of the staircase
    ctx = [(box(x, y, x + 100, y + 20), "c") for y in ys for x in (0, 120, 240)]
    stair = [(box(70 * k, 9 * k, 70 * k + 60, 9 * k + 20), f"S{k}") for k in range(7)]
    out = R.reconstruct(pred(ctx + stair))
    rows_of = {d["text"]: r["row_id"] for r in out["rows"] for d in r["detections"]}
    assert rows_of["S0"] != rows_of["S6"]
    for r in out["rows"]:
        ks = [int(d["text"][1:]) for d in r["detections"] if d["text"].startswith("S")]
        if ks:
            assert max(ks) - min(ks) <= 2  # a row holds at most a short, genuinely compatible run


def test_baseline_mean_centre_rule():
    p = pred([(box(0, 0, 50, 20), "a"), (box(60, 8, 110, 28), "b"), (box(120, 30, 170, 50), "c")])
    assert groups(R.baseline(p)) == [("a", "b"), ("c",)]


def test_competing_rows_flag():
    p = pred([(box(0, 0, 300, 20), "ROW ONE"), (box(0, 18, 300, 38), "ROW TWO"), (box(320, 9, 360, 29), "X")])
    out = R.reconstruct(p)
    flagged = [r for r in out["rows"] if "competing_rows" in r["flags"]]
    assert len(flagged) == 1 and "X" in flagged[0]["text"]


# --- determinism, provenance, immutability, completeness -----------------------------------------------------------

def test_deterministic_regardless_of_input_order():
    p = receipt(ITEMS, deg=2)
    ref = R.reconstruct(p)
    for seed in range(5):
        q = copy.deepcopy(p)
        random.Random(seed).shuffle(q["detections"])
        out = R.reconstruct(q)
        assert R.reading_sequence(out) == R.reading_sequence(ref)
        assert [r["detection_ids"] for r in out["rows"]] == [r["detection_ids"] for r in ref["rows"]]
    again = R.reconstruct(p)
    assert {k: v for k, v in again.items() if k != "seconds"} == {k: v for k, v in ref.items() if k != "seconds"}


def test_provenance_is_preserved():
    p = pred([(box(0, 0, 140, 20), "MILK"), (box(330, 0, 390, 20), "1.00")])
    p["detections"][1].update(source="pass2", pass1_index=7, replaces=[7], confidence=0.42)
    p["detections"][1]["index"] = 3
    r = R.reconstruct(p)["rows"][0]
    a, b = r["detections"]
    assert (a["id"], a["source"], a["pass1_index"], a["replaces"]) == ("p0", "pass1", 0, None)
    assert (b["id"], b["source"], b["pass1_index"], b["replaces"], b["confidence"]) == ("p3", "pass2", 7, [7], 0.42)
    assert b["polygon"] == p["detections"][1]["polygon"] and b["text"] == "1.00"
    assert r["sources"] == ["pass1", "pass2"] and r["confidences"] == [0.9, 0.42]
    assert r["mean_confidence"] == pytest.approx(0.66)


@pytest.mark.parametrize("fn", [R.reconstruct, R.baseline])
def test_input_is_not_modified_and_every_detection_is_accounted_for(fn):
    p = receipt(ITEMS, deg=4)
    p["detections"].append({"index": 99, "polygon": box(400, 100, 440, 400), "text": "COL", "confidence": 0.3})
    frozen = json.dumps(p, sort_keys=True)
    out = fn(p)
    assert json.dumps(p, sort_keys=True) == frozen
    ids = [d["id"] for r in out["rows"] for d in r["detections"]]
    assert sorted(ids) == sorted(f"p{d['index']}" for d in p["detections"]) and len(ids) == len(set(ids))
    assert set(out["assignment"]) == set(ids) and out["num_detections"] == len(p["detections"])
    # text is only joined, never edited
    assert sorted(t for r in out["rows"] for t in r["text"].split(" ")) == \
        sorted(t for d in p["detections"] for t in d["text"].split(" "))


# --- geometry helpers ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("deg", [1, 3, 6])
def test_text_height_undoes_axis_aligned_inflation(deg):
    poly = tilted_word(0, 0, 200, 20, deg)
    assert R.text_height(poly, math.radians(deg)) == pytest.approx(20, rel=0.02)


def test_rotated_box_height_is_its_thickness():
    d = math.radians(5)
    poly = [[0, 0], [200 * math.cos(d), 200 * math.sin(d)],
            [200 * math.cos(d) - 20 * math.sin(d), 200 * math.sin(d) + 20 * math.cos(d)],
            [-20 * math.sin(d), 20 * math.cos(d)]]
    assert R.text_height(poly, d) == pytest.approx(20)
    assert R.estimate_angle([poly] * 3) == pytest.approx(d)


def test_too_little_orientation_evidence_means_zero():
    assert R.estimate_angle([box(0, 0, 100, 20)]) == 0.0
    assert R.estimate_angle([box(0, 0, 100, 20), box(110, 5, 200, 25)]) == 0.0  # one pair < MIN_ANGLE_SAMPLES


# --- evaluation helpers (ground truth used only there) ---------------------------------------------------------------

def test_evaluate_layout_counts():
    layout = R.reconstruct(pred([(box(0, 0, 100, 20), "a"), (box(150, 0, 250, 20), "b"),
                                 (box(0, 40, 100, 60), "c"), (box(150, 40, 250, 60), "d")]))
    gt = {"rows": [{"text": "a b", "item": True}, {"text": "c", "item": True}, {"text": "d", "item": False}]}
    assign = {"p0": (0, 0), "p1": (0, 1), "p2": (1, 0), "p3": (2, 0)}
    e = E.evaluate_layout(layout, assign, gt)
    assert (e["tp"], e["fp"], e["fn"]) == (1, 1, 0)  # c and d share a predicted row, not a GT row
    assert e["merged_rows"] == 1 and e["split_rows"] == 0 and e["gt_rows_with_2plus"] == 1
    assert e["rebuilt_item_lines"] == e["fragmented_item_lines"] == 1
    assert e["inter_ok"] == e["inter_n"] == 5 and e["intra_ok"] == e["intra_n"] == 1
    s = E.summarize([e])
    assert s["precision"] == 0.5 and s["recall"] == 1.0


def test_single_line_reference_resists_bimodal_receipts():
    assert E.single_line_reference([10] * 6 + [20] * 7) == 10  # the plain median (20) would admit 2-line boxes
    assert E.single_line_reference([10, 11, 12]) == pytest.approx(10.5)


def test_uniquedata_nearest_midline_assignment():
    rec = {"layers": {"segments": {"data": [
        {"label": "item", "text": "MILK 1.00", "polygon": box(0, 0, 300, 20)},
        {"label": "item", "text": "EGGS 2.00", "polygon": box(0, 18, 300, 38)},   # overlaps the first by 2 px
        {"label": "shop", "text": "STORE", "polygon": box(0, -60, 300, -20)}]}}}
    p = pred([(box(10, 2, 100, 18), "MILK"), (box(10, 20, 100, 36), "EGGS"), (box(10, -55, 100, -25), "STORE"),
              (box(10, 10, 100, 28), "MID")])
    a, gt = E.uniquedata_assign(rec, p)
    assert a["p0"] == (0, pytest.approx(55)) and a["p1"][0] == 1
    assert a["p2"] == "unassigned"   # shop lines are not evaluated
    assert a["p3"] == "gt_ambiguous"  # centre equidistant from two line midlines
    assert [r["text"] for r in gt["rows"]] == ["MILK 1.00", "EGGS 2.00"]


def test_reconstruction_cannot_see_annotations():
    import inspect

    assert list(inspect.signature(R.reconstruct).parameters) == ["prediction", "overrides"]
    assert list(inspect.signature(R.baseline).parameters) == ["prediction", "tolerance_px"]
    import ast

    tree = ast.parse(inspect.getsource(R))
    imported = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names} | \
               {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert imported == {"__future__", "copy", "math", "time", "statistics"}  # nothing that can load data
    names = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)} | \
            {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} | \
            {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    assert not names & {"annotation_file", "segments", "layers", "ANN_DIR", "rows_eval"}
