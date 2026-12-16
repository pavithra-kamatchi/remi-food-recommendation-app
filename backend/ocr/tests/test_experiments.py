"""Detection-parameter experiments (ocr/experiments) and the engine's readtext_params hook.

All synthetic: a fake EasyOCR reader, temporary images and hand-made geometry. No model weights,
no dataset images.
"""

import json

import numpy as np
import pytest
from PIL import Image

from ocr.experiments import config, measures, report
from ocr.experiments.runner import Runner, SplitRefusedError, dev_samples
from ocr.ocr_engine import OCREngine

OUT = [([[0, 0], [40, 0], [40, 12], [0, 12]], "MILK", np.float64(0.9))]


class KwReader:
    """Fake reader whose readtext has EasyOCR-like defaults and records every call's kwargs."""
    calls: list = []

    def __init__(self, lang_list, **kwargs):
        self.model_storage_directory = "/nonexistent"

    def readtext(self, image, decoder="greedy", detail=1, paragraph=False, min_size=20, text_threshold=0.7,
                 low_text=0.4, link_threshold=0.4, canvas_size=2560, mag_ratio=1.0, width_ths=0.5, height_ths=0.5,
                 ycenter_ths=0.5, slope_ths=0.1, add_margin=0.1):
        KwReader.calls.append({"image": image, **{k: v for k, v in locals().items() if k not in ("self", "image")}})
        out = list(OUT)
        if min_size < 20:  # pretend a smaller filter lets one more short token through
            out.append(([[50, 0], [56, 0], [56, 12], [50, 12]], "1", np.float64(0.4)))
        return out


FAKE_DEFAULTS = {"decoder": "greedy", "detail": 1, "paragraph": False, "min_size": 20, "text_threshold": 0.7,
                 "low_text": 0.4, "link_threshold": 0.4, "canvas_size": 2560, "mag_ratio": 1.0, "width_ths": 0.5,
                 "height_ths": 0.5, "ycenter_ths": 0.5, "slope_ths": 0.1, "add_margin": 0.1}


@pytest.fixture
def jpg(tmp_path):
    p = tmp_path / "r.jpg"
    Image.new("RGB", (120, 80), "white").save(p)
    return p


@pytest.fixture
def engine():
    KwReader.calls = []
    return OCREngine(device="cpu", reader_factory=KwReader)


# --- engine hook -----------------------------------------------------------------------------------------------

def test_engine_without_params_calls_readtext_exactly_as_the_baseline(engine, jpg):
    d = engine.predict(jpg).to_dict()
    assert KwReader.calls[-1] == {"image": str(jpg), **FAKE_DEFAULTS}  # nothing passed but the path
    assert "readtext_overrides" not in d["engine"]
    assert d["engine"]["readtext_params"] == FAKE_DEFAULTS


def test_engine_forwards_overrides_and_records_effective_params(engine, jpg):
    d = engine.predict(jpg, readtext_params={"min_size": 5}).to_dict()
    assert KwReader.calls[-1]["min_size"] == 5 and KwReader.calls[-1]["link_threshold"] == 0.4
    assert d["engine"]["readtext_overrides"] == {"min_size": 5}
    assert d["engine"]["readtext_params"] == {**FAKE_DEFAULTS, "min_size": 5}
    assert len(d["detections"]) == 2
    # the shared baseline description is not mutated by an experimental call
    assert engine.engine_info["readtext_params"]["min_size"] == 20
    assert engine.predict(jpg).to_dict()["engine"]["readtext_params"]["min_size"] == 20


@pytest.mark.parametrize("bad", [{"not_a_param": 1}, {"image": "x"}, {"detail": 0}, {"paragraph": True}])
def test_engine_rejects_unknown_and_output_shape_params(engine, jpg, bad):
    with pytest.raises(ValueError):
        engine.predict(jpg, readtext_params=bad)
    assert KwReader.calls == []


# --- config ----------------------------------------------------------------------------------------------------

def test_all_configured_experiments_are_valid_for_the_installed_easyocr():
    defaults = config.readtext_defaults()
    for name, o in config.CONFIGS.items():
        assert config.validate(o, defaults) == o
        assert len(o) <= 1, f"{name} changes more than one parameter"
    assert {"min_size", "mag_ratio", "link_threshold", "width_ths", "canvas_size", "text_threshold", "low_text",
            "height_ths", "ycenter_ths"} <= set(defaults) and defaults["width_ths"] == 0.5


@pytest.mark.parametrize("bad", [{"nope": 1}, {"decoder": "beamsearch"}, {"link_threshold": 1.2},
                                 {"low_text": 0}, {"min_size": 5.5}, {"min_size": -1}, {"mag_ratio": 0},
                                 {"canvas_size": 16}, {"width_ths": -0.1}, {"min_size": True},
                                 {"text_threshold": 0.3}])  # below low_text 0.4: filters nothing
def test_invalid_overrides_are_refused(bad):
    with pytest.raises(config.ConfigError):
        config.validate(bad, FAKE_DEFAULTS)


def test_detector_scale_is_capped_by_canvas_size():
    assert config.detector_scale(600, 1000, 1.5) == 1.5
    assert config.detector_scale(1080, 1920, 1.5) == pytest.approx(2560 / 1920)
    assert config.detector_scale(2304, 4096, 1.5) == config.detector_scale(2304, 4096) == pytest.approx(2560 / 4096)


def test_cache_identity_covers_image_device_models_and_every_param():
    env = {"device": "cpu", "easyocr": "1.7.2", "torch": "x", "detector_sha256": "d", "recognizer_sha256": "r",
           "recognizer_int8_quantized": True}
    base = config.key(config.identity("img", env, FAKE_DEFAULTS))
    variants = [config.identity("img2", env, FAKE_DEFAULTS),
                config.identity("img", {**env, "device": "mps"}, FAKE_DEFAULTS),
                config.identity("img", {**env, "detector_sha256": "d2"}, FAKE_DEFAULTS),
                config.identity("img", {**env, "recognizer_sha256": "r2"}, FAKE_DEFAULTS),
                config.identity("img", {**env, "easyocr": "1.7.3"}, FAKE_DEFAULTS),
                config.identity("img", env, {**FAKE_DEFAULTS, "add_margin": 0.2})]
    assert len({base, *(config.key(v) for v in variants)}) == 7
    assert config.key(config.identity("img", env, dict(reversed(list(FAKE_DEFAULTS.items()))))) == base


# --- runner ----------------------------------------------------------------------------------------------------

@pytest.fixture
def runner(tmp_path, monkeypatch, engine):
    import easyocr
    import torch

    env = {"device": "cpu", "easyocr": easyocr.__version__, "torch": torch.__version__, "detector_sha256": None,
           "recognizer_sha256": None, "recognizer_int8_quantized": True}
    monkeypatch.setattr(config, "current_environment", lambda device: env)
    monkeypatch.setattr(config, "readtext_defaults", lambda: dict(FAKE_DEFAULTS))
    return Runner("cpu", log=lambda *a: None, engine_factory=lambda d: engine, pred_dir=tmp_path / "preds",
                  baseline_dir=tmp_path / "baseline")


def _sample(jpg, split="dev"):
    from ocr.ocr_engine import _sha256_file

    return {"id": "s-1", "split": split, "dataset": "sroie", "image_file": str(jpg), "image_sha256": _sha256_file(jpg)}


def test_runner_caches_per_config_and_reuses(runner, jpg):
    s = _sample(jpg)
    p1, how1 = runner.predict("min_size_5", {"min_size": 5}, s)
    p2, how2 = runner.predict("min_size_5", {"min_size": 5}, s)
    assert how1.startswith("ran") and how2 == "cached" and p1["detections"] == p2["detections"]
    assert runner.ran == 1 and runner.reused == 1
    _, how3 = runner.predict("min_size_5", {"min_size": 6}, s)  # same name, different value: new prediction
    assert how3.startswith("ran")
    files = sorted((runner.pred_dir / "min_size_5").glob("*.json"))
    assert len(files) == 2 and all(f.name.startswith("s-1.") for f in files)
    saved = json.loads(files[0].read_text())
    assert saved["experiment"]["overrides"] in ({"min_size": 5}, {"min_size": 6})
    assert config.identity_of_prediction(saved)["readtext_params"]["min_size"] in (5, 6)


def test_runner_refuses_a_cached_file_with_a_different_identity(runner, jpg):
    s = _sample(jpg)
    p, _ = runner.predict("x", {"min_size": 5}, s)
    p = json.loads(json.dumps(p))  # a copy: the result shares the engine's description dict
    path = runner.cache_path("x", s, runner.expected(s, {"min_size": 5}))
    p["engine"]["detector"]["sha256"] = "tampered"
    path.write_text(json.dumps(p))
    _, how = runner.predict("x", {"min_size": 5}, s)
    assert how.startswith("ran")


def test_runner_reuses_the_baseline_cache_only_when_its_identity_matches(runner, engine, jpg):
    s = _sample(jpg)
    runner.baseline_dir.mkdir(parents=True)
    good = engine.predict(jpg, image_id="s-1").to_dict()
    (runner.baseline_dir / "s-1.json").write_text(json.dumps(good))
    assert runner.predict("baseline", {}, s)[1] == "cached baseline"
    other = {**good, "engine": {**good["engine"], "device": "mps"}}
    (runner.baseline_dir / "s-1.json").write_text(json.dumps(other))
    assert runner.predict("baseline", {}, s)[1].startswith("ran")


def test_runner_refuses_test_samples(runner, jpg):
    with pytest.raises(SplitRefusedError):
        runner.predict("baseline", {}, _sample(jpg, split="test"))
    with pytest.raises(SplitRefusedError):
        dev_samples(["cord-test-0001-not-a-dev-id"])


def test_subset_is_four_dev_receipts_per_dataset():
    ids = list(config.SUBSET)
    assert len(ids) == 12 and len(set(ids)) == 12
    for ds in ("cord", "sroie", "uniquedata"):
        assert sum(i.startswith(ds) for i in ids) == 4
    assert set(config.COLUMN_MERGE_IMAGES) <= set(ids)
    assert not any("test" in i for i in ids)


# --- measures --------------------------------------------------------------------------------------------------

def _line(y, x0=0, x1=300, h=14):
    return [[x0, y], [x1, y], [x1, y + h], [x0, y + h]]


def _det(i, poly, text="x"):
    return {"index": i, "polygon": poly, "text": text, "confidence": 0.5}


def test_column_merge_detection():
    segs = [{"id": f"g{k}", "polygon": _line(28 * k), "text": "ITEM 1.00", "label": "item"} for k in range(5)]
    column = [[260, 0], [280, 0], [280, 130], [260, 130]]  # 20 wide, 130 tall: runs down all five lines
    one_line = [[0, -8], [300, -8], [300, 22], [0, 22]]  # a normal line box with generous margins
    short_glyph = [[100, 0], [110, 0], [110, 20], [100, 20]]  # taller than wide but only one line high
    pred = {"detections": [_det(0, column, "H"), _det(1, one_line), _det(2, short_glyph)]}
    ml = measures.multi_line(pred, segs)
    assert ml["tall_detections"] == 1 and ml["gt_lines_in_tall"] == 5 and ml["examples"][0]["text"] == "H"
    assert measures.multi_line({"detections": [_det(0, column)]}, segs, kept_ids=set())["tall_detections"] == 0
    assert measures.multi_line(pred, [])["tall_detections"] == 0


def test_short_token_and_quantity_outcomes():
    segs = [{"id": "a", "text": "2", "label": "menu.cnt", "polygon": _line(0)},
            {"id": "b", "text": " x ", "label": "menu.cnt", "polygon": _line(30)},
            {"id": "c", "text": "-", "label": "repeating_symbol", "polygon": _line(60)},
            {"id": "d", "text": "KOPI", "label": "menu.nm", "polygon": _line(90)}]
    ev = {"missed": [{"id": "c"}], "groups": [{"kind": "1:1", "gt_ids": ["a"], "cer": 0.0},
                                              {"kind": "merge", "gt_ids": ["b", "d"], "cer": 0.2}]}
    assert measures.is_short(" x ") and not measures.is_short("12") and not measures.is_short("")
    assert measures._region_outcomes(segs, ev, lambda s: measures.is_short(s["text"])) == \
        {"total": 3, "detected": 2, "exact_1to1": 1}
    assert measures._region_outcomes(segs, ev, lambda s: s["label"] in measures.QUANTITY_LABELS) == \
        {"total": 2, "detected": 2, "exact_1to1": 1}


# --- report ----------------------------------------------------------------------------------------------------

def _summ(items, short, sroie_cer=0.2, lat=1.0):
    row = {"latency_mean_s": lat, "full_text_cer": sroie_cer, "e2e_cer": sroie_cer, "short_tokens_coverage": short}
    return {"sroie": dict(row), "cord": {**row, "full_text_cer": 0.2, "e2e_cer": 0.2, "quantities_coverage": short},
            "uniquedata": {"latency_mean_s": lat, "items_e2e_cer": items, "other_labelled_e2e_cer": 0.3}}


def test_selection_rule():
    s = {"baseline": _summ(0.50, 0.30), "better_items": _summ(0.45, 0.30), "better_short": _summ(0.50, 0.40),
         "regresses": _summ(0.40, 0.50, sroie_cer=0.25), "noise": _summ(0.495, 0.31), "slow": _summ(0.45, 0.3, lat=2.0)}
    a = report.assess(s)
    assert a["better_items"]["promising"] and a["better_items"]["improves_items"]
    assert a["better_short"]["promising"] and a["better_short"]["improves_short_tokens"]
    assert not a["regresses"]["promising"] and "sroie.full_text_cer" in a["regresses"]["regressions"]
    assert not a["noise"]["promising"]
    assert a["slow"]["promising"] and a["slow"]["latency_flag"]


def test_comparison_markdown_shows_deltas():
    s = {"baseline": {"uniquedata": {"items_e2e_cer": 0.5, "detections": 10, "latency_mean_s": 1.0}},
         "cfg": {"uniquedata": {"items_e2e_cer": 0.45, "detections": 12, "latency_mean_s": 1.5}}}
    md = report.comparison_markdown(s, "t")
    assert "| cfg | 45.0% (−5.0)" in md and "12 (+2)" in md and "1.5 (+0.5)" in md


def test_side_by_side_uses_one_frame_and_leaves_the_image_untouched(tmp_path):
    img = tmp_path / "r.png"
    Image.new("RGB", (200, 100), "white").save(img)
    before = img.read_bytes()
    pred = {"image": {"path": str(img), "width": 200, "height": 100}, "num_detections": 1,
            "detections": [_det(0, [[10, 10], [50, 10], [50, 30], [10, 30]])]}
    out = report.side_by_side({"baseline": pred, "cfg": pred}, None, (0, 0, 100, 50), show_text=True, panel_side=100)
    assert out.width == 2 * 100 + 8 and img.read_bytes() == before


# --- diagnostic ------------------------------------------------------------------------------------------------

def test_link_threshold_splits_components_bridged_only_by_the_link_map():
    from ocr.experiments.diagnose import components

    text = np.zeros((60, 40), np.float32)
    link = np.zeros_like(text)
    text[5:15, 10:30] = 0.9  # line 1
    text[25:35, 10:30] = 0.9  # line 2
    link[15:25, 18:22] = 0.5  # vertical bridge in the link map only
    assert len(components(text, link, 1.0, low_text=0.4, link_threshold=0.4)) == 1
    assert len(components(text, link, 1.0, low_text=0.4, link_threshold=0.6)) == 2
    text[15:25, 18:22] = 0.45  # now bridged in the region map: only a higher low_text separates them
    assert len(components(text, link, 1.0, low_text=0.4, link_threshold=0.6)) == 1
    assert len(components(text, link, 1.0, low_text=0.5, link_threshold=0.6)) == 2
