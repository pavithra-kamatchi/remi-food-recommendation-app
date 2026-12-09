"""Two-pass OCR (ocr/two_pass.py): suspect detection, acceptance rules, de-duplication, coordinates, provenance.

A scripted fake engine stands in for EasyOCR: it returns given detections (in CROP coordinates) and records
the parameters and crop sizes it was called with.
"""

import inspect

import numpy as np
import pytest

from ocr import preprocess, two_pass


def box(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def det(i, b, text, conf):
    return {"index": i, "polygon": b, "text": text, "confidence": conf}


class _Result:
    def __init__(self, dets):
        self._d, self.timing = dets, {"inference_seconds": 0.01}

    def to_dict(self):
        return {"detections": [{"index": i, "polygon": b, "text": t, "confidence": c}
                               for i, (b, t, c) in enumerate(self._d)]}


class ScriptedEngine:
    """Answers each predict_arrays call with the next scripted list of (crop-coordinate box, text, conf)."""

    def __init__(self, *answers):
        self.answers, self.calls = list(answers), []

    def predict_arrays(self, rgb, grey, image, *, readtext_params=None):
        self.calls.append({"params": readtext_params, "shape": grey.shape})
        return _Result(self.answers.pop(0) if self.answers else [])


def image(w=400, h=400):
    g = np.full((h, w), 255, np.uint8)
    return preprocess.Image(rgb=np.repeat(g[:, :, None], 3, 2), grey=g, info={"path": "synthetic"})


# Receipt-like first pass: five item lines (20 px thick) and one tall column box over their prices.
LINES = [det(i, box(20, 40 + 30 * i, 260, 60 + 30 * i), f"ITEM {i} 00{i}", 0.9) for i in range(5)]
COLUMN = det(5, box(300, 40, 330, 180), "H", 0.14)  # 30 wide, 140 tall: spans all five lines
FIRST = {"image": {"id": "x", "width": 400, "height": 400}, "timing": {"inference_seconds": 1.0},
         "engine": {}, "detections": LINES + [COLUMN], "num_detections": 6}
P = {"min_size": 5, "mag_ratio": 1.5}


def _split_answer(crop_x0, crop_y0, texts=("1.98", "2.48", ".91", "1.37", "3.64"), conf=0.8):
    """Five line-sized price boxes inside the column, expressed in crop coordinates."""
    return [(box(302 - crop_x0, 42 + 30 * i - crop_y0, 328 - crop_x0, 58 + 30 * i - crop_y0), t, conf)
            for i, t in enumerate(texts)]


def test_suspects_are_vertical_boxes_much_thicker_than_the_median_line():
    assert two_pass.line_thickness(FIRST["detections"]) == 20
    assert two_pass.suspects(FIRST["detections"]) == [5]
    wide_two_line = det(6, box(20, 200, 300, 245), "TWO LINES", 0.5)  # thick but horizontal: not a column
    glyph = det(7, box(350, 40, 362, 64), "1", 0.9)  # taller than wide but only one line high
    assert two_pass.suspects(LINES + [wide_two_line, glyph]) == []


def test_a_column_is_split_mapped_back_and_marked_with_provenance():
    pad_x, pad_y = 20.0, 10.0  # 1.0 x and 0.5 x the 20 px line thickness
    cx0, cy0 = int(300 - pad_x), int(40 - pad_y)
    eng = ScriptedEngine(_split_answer(cx0, cy0))
    out = two_pass.refine(eng, image(), FIRST, P)
    assert eng.calls[0]["params"] == {**P, "link_threshold": 0.6}  # stricter linking, same scale
    assert eng.calls[0]["shape"] == (int(180 + pad_y) - cy0, int(330 + pad_x) - cx0)
    new = [d for d in out["detections"] if d["source"] == "pass2"]
    assert [d["text"] for d in new] == ["1.98", "2.48", ".91", "1.37", "3.64"]
    assert new[0]["polygon"][0] == [302, 42] and new[0]["replaces"] == 5  # back in image coordinates
    assert all(d["source"] == "pass1" for d in out["detections"] if d["text"].startswith("ITEM"))
    assert "H" not in [d["text"] for d in out["detections"]]
    assert out["num_detections"] == 10 and sorted(d["index"] for d in out["detections"]) == list(range(10))
    assert out["two_pass"]["accepted"] == 1 and out["timing"]["second_pass_seconds"] > 0
    assert FIRST["detections"][5]["text"] == "H" and len(FIRST["detections"]) == 6  # input not modified


@pytest.mark.parametrize("answer,reason", [
    ("none", "inside the suspect"),                                                        # nothing found
    ("one", "inside the suspect"),                                                         # a single box
    ("still_tall", "column-like"),                                                         # merge persists
    ("low_conf", "mean confidence"),                                                       # less confident
    ("short_span", "of its height"),                                                       # covers too little
])
def test_replacements_are_rejected_without_evidence(answer, reason):
    cx0, cy0 = 280, 30
    answers = {"none": [], "one": [(box(22, 12, 48, 28), "1.98", 0.9)],
               "still_tall": [(box(22, 12, 48, 150), "H", 0.9), (box(22, 12, 48, 28), "1.98", 0.9)],
               "low_conf": _split_answer(cx0, cy0, conf=0.1),
               "short_span": [(box(22, 12, 48, 28), "1.98", 0.9), (box(22, 42, 48, 58), "2.48", 0.9)]}
    seq = answers[answer]
    eng = ScriptedEngine(seq, seq)  # the fallback attempt (only for persisting merges) sees the same
    out = two_pass.refine(eng, image(), FIRST, P)
    assert [d["text"] for d in out["detections"]].count("H") == 1  # original kept
    dec = next(d for d in out["two_pass"]["decisions"] if d["stage"] == "A")
    assert dec["accepted"] is False and reason in " ".join(dec["tries"][0]["rejected_because"])
    assert len(eng.calls) == (2 if answer == "still_tall" else 1)
    if answer == "still_tall":
        assert eng.calls[1]["params"] == {**P, "link_threshold": 0.6, "low_text": 0.5}


def test_replacement_boxes_duplicating_a_kept_detection_are_dropped():
    first = {**FIRST, "detections": LINES + [COLUMN, det(6, box(300, 40, 330, 60), "1.98", 0.95)]}
    cx0, cy0 = 280, 30
    eng = ScriptedEngine(_split_answer(cx0, cy0))
    out = two_pass.refine(eng, image(), first, P)
    texts = [d["text"] for d in out["detections"]]
    assert texts.count("1.98") == 1 and next(d for d in out["detections"] if d["text"] == "1.98")["source"] == "pass1"
    assert any(d.get("dropped_duplicate") == "1.98" for d in out["two_pass"]["decisions"])


def test_short_token_reread_needs_a_clear_confidence_gain():
    tok = det(0, box(100, 100, 112, 120), "l", 0.3)
    first = {**FIRST, "detections": LINES + [tok]}
    # crop starts at (100 - 12, 100 - 12) with 0.6 x 20 px padding; zoom 2 -> crop coordinates doubled
    ok = [(box(24, 24, 48, 64), "1", 0.9)]
    out = two_pass.refine(ScriptedEngine(ok), image(), first, P, {"stages": ("B",)})
    t = next(d for d in out["detections"] if d.get("source") == "pass2_reread")
    assert t["text"] == "1" and t["reread"]["old_text"] == "l" and t["polygon"] == tok["polygon"]
    weak = [(box(24, 24, 48, 64), "1", 0.35)]
    out = two_pass.refine(ScriptedEngine(weak), image(), first, P, {"stages": ("B",)})
    assert "l" in [d["text"] for d in out["detections"]]
    far = [(box(200, 200, 230, 240), "1", 0.99)]
    out = two_pass.refine(ScriptedEngine(far), image(), first, P, {"stages": ("B",)})
    assert "l" in [d["text"] for d in out["detections"]]


def test_nothing_suspicious_means_no_second_pass():
    eng = ScriptedEngine()
    out = two_pass.refine(eng, image(), {**FIRST, "detections": LINES}, P, {"stages": ("A", "B")})
    assert eng.calls == [] and [d["text"] for d in out["detections"]] == [d["text"] for d in LINES]


def test_inference_cannot_see_annotations():
    params = inspect.signature(two_pass.refine).parameters
    assert list(params) == ["engine", "img", "first_pass", "base_params", "cfg"]
    src = inspect.getsource(two_pass)
    assert "annotation_file" not in src and "segments" not in src and "ANN_DIR" not in src


def test_two_pass_cache_identity_extends_the_control_identity():
    from ocr.experiments.two_pass_run import two_pass_identity
    from ocr.experiments import config

    ctrl = {"schema": "s", "image_sha256": "x"}
    a, b = two_pass_identity(ctrl, {"stages": ("A",)}), two_pass_identity(ctrl, {"stages": ("A", "B")})
    assert a["image_sha256"] == "x" and a["two_pass"]["version"] == two_pass.VERSION
    assert config.key(a) != config.key(b) != config.key(ctrl)
