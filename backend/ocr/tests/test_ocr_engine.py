"""Baseline OCR engine (ocr/ocr_engine.py).

Unit tests use a FAKE EasyOCR reader returning output in EasyOCR's real shapes and types
(numpy ints for axis-aligned boxes, Python floats for free-form boxes, numpy float64
confidences), so they run in milliseconds without model weights. One test marked
`models` runs the real models on a synthetic image and is skipped without weights.
"""

import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from ocr import ocr_engine
from ocr.ocr_engine import (DeviceUnavailableError, ImageNotFoundError, InferenceError, InvalidImageError,
                            ModelUnavailableError, OCREngine, UnsupportedImageError)

# Exactly the kind of list easyocr.Reader.readtext(detail=1) returns.
FAKE_OUTPUT = [
    ([[np.int32(12), np.int32(8)], [np.int32(140), np.int32(8)], [np.int32(140), np.int32(30)],
      [np.int32(12), np.int32(30)]], "WALMART", np.float64(0.9876543210123)),
    ([[10.5, 40.25], [90.0, 38.0], [91.0, 52.75], [11.5, 55.0]], "GV MLK 2%", np.float64(0.0123)),  # low confidence
    ([[0, 60], [5, 60], [5, 70], [0, 70]], "", np.float64(0.0)),  # empty text, zero confidence
    ([[100, 80], [150, 80], [150, 95], [100, 95]], "  TOTAL  5.11 ", np.float64(1.0)),  # odd spacing
]


class FakeReader:
    instances = 0

    def __init__(self, lang_list, **kwargs):
        FakeReader.instances += 1
        self.lang_list, self.kwargs, self.calls = lang_list, kwargs, []
        self.model_storage_directory = "/nonexistent"
        self.output = FAKE_OUTPUT

    def readtext(self, image, decoder="greedy", min_size=20, text_threshold=0.7, paragraph=False):
        self.calls.append(image)
        return self.output


@pytest.fixture
def engine():
    FakeReader.instances = 0
    return OCREngine(device="cpu", reader_factory=FakeReader)


@pytest.fixture
def jpg(tmp_path):
    p = tmp_path / "receipt.jpg"
    Image.new("RGB", (160, 120), "white").save(p)
    return p


def test_output_structure(engine, jpg):
    d = engine.predict(jpg, image_id="r-1").to_dict()
    assert d["schema"] == "ocr-result/0.1"
    assert d["image"]["id"] == "r-1" and (d["image"]["width"], d["image"]["height"]) == (160, 120)
    assert d["image"]["format"] == "JPEG" and len(d["image"]["sha256"]) == 64
    assert d["engine"]["device"] == "cpu" and d["engine"]["library"] == "easyocr"
    assert d["engine"]["versions"]["easyocr"] == "1.7.2"
    assert d["engine"]["recognizer_int8_quantized"] is True
    assert d["engine"]["readtext_params"] == {"decoder": "greedy", "min_size": 20, "text_threshold": 0.7,
                                              "paragraph": False}
    assert d["timing"]["inference_seconds"] >= 0 and d["timing"]["model_load_seconds"] >= 0
    assert d["num_detections"] == len(d["detections"]) == 4
    assert set(d["detections"][0]) == {"index", "polygon", "text", "confidence"}


def test_predictions_are_preserved_exactly(engine, jpg):
    dets = engine.predict(jpg).detections
    for det, (box, text, conf) in zip(dets, FAKE_OUTPUT):
        assert det.polygon == [[x, y] for x, y in box]  # same values, same point order
        assert det.text == text  # no stripping, correcting or normalising
        assert det.confidence == float(conf)  # full precision
    assert [d.index for d in dets] == [0, 1, 2, 3]  # EasyOCR's order, nothing dropped or merged
    assert type(dets[0].polygon[0][0]) is int and type(dets[1].polygon[0][0]) is float  # types preserved


def test_json_round_trip_is_lossless(engine, jpg, tmp_path):
    result = engine.predict(jpg)
    path = result.save(tmp_path / "out" / "r.json")
    loaded = json.loads(path.read_text())
    assert loaded == json.loads(json.dumps(result.to_dict()))
    assert loaded["detections"][0]["confidence"] == 0.9876543210123
    assert loaded["detections"][1]["polygon"][0] == [10.5, 40.25]


def test_reader_is_created_once_and_reused(engine, jpg):
    for _ in range(3):
        engine.predict(jpg)
    assert FakeReader.instances == 1
    assert len(engine.reader.calls) == 3
    assert engine.predict(jpg).timing["call_index"] == 4


def test_reader_receives_the_unmodified_file_path_and_device_settings(engine, jpg):
    engine.predict(jpg)
    assert engine.reader.calls == [str(jpg)]  # EasyOCR loads the file itself: no preprocessing by us
    assert engine.reader.lang_list == ["en"]
    assert engine.reader.kwargs["gpu"] is False and engine.reader.kwargs["download_enabled"] is False


def test_mps_device(monkeypatch):
    import torch

    monkeypatch.setattr(torch.backends.mps, "is_available", lambda: True)
    e = OCREngine(device="mps", reader_factory=FakeReader)
    assert e.reader.kwargs["gpu"] == "mps" and e.engine_info["recognizer_int8_quantized"] is False
    monkeypatch.setattr(torch.backends.mps, "is_available", lambda: False)
    with pytest.raises(DeviceUnavailableError):
        OCREngine(device="mps", reader_factory=FakeReader)


def test_invalid_device_is_rejected():
    with pytest.raises(ValueError):
        OCREngine(device="tpu", reader_factory=FakeReader)


def test_missing_weights_give_a_clear_error():
    def no_weights(*a, **k):
        raise FileNotFoundError("Missing craft_mlt_25k.pth and downloads disabled")

    with pytest.raises(ModelUnavailableError, match="Download them once"):
        OCREngine(reader_factory=no_weights)


# --- input errors ------------------------------------------------------------------------------------------------

def test_missing_file(engine, tmp_path):
    with pytest.raises(ImageNotFoundError):
        engine.predict(tmp_path / "nope.jpg")
    with pytest.raises(ImageNotFoundError):
        engine.predict(tmp_path)  # a directory


@pytest.mark.parametrize("content", [b"", b"not an image at all", b"\xff\xd8\xff\xe0" + b"\x00" * 40])
def test_invalid_image(engine, tmp_path, content):
    p = tmp_path / "bad.jpg"
    p.write_bytes(content)
    with pytest.raises(InvalidImageError):
        engine.predict(p)


def test_truncated_image(engine, jpg, tmp_path):
    p = tmp_path / "cut.jpg"
    Image.new("RGB", (400, 400), "red").save(p, quality=95)
    p.write_bytes(p.read_bytes()[:300])
    with pytest.raises(InvalidImageError):
        engine.predict(p)


@pytest.mark.parametrize("fmt, ext", [("GIF", "gif"), ("TIFF", "tif")])
def test_unsupported_format(engine, tmp_path, fmt, ext):
    p = tmp_path / f"img.{ext}"
    Image.new("RGB", (20, 20), "white").save(p, format=fmt)
    with pytest.raises(UnsupportedImageError, match=fmt):
        engine.predict(p)


def test_exif_rotated_photo_is_refused(engine, tmp_path):
    p = tmp_path / "rotated.jpg"
    im = Image.new("RGB", (30, 20), "white")
    exif = im.getexif()
    exif[0x0112] = 6
    im.save(p, exif=exif)
    with pytest.raises(UnsupportedImageError, match="EXIF orientation 6"):
        engine.predict(p)


@pytest.mark.parametrize("fmt", ["PNG", "WEBP"])
def test_other_supported_formats(engine, tmp_path, fmt):
    p = tmp_path / f"img.{fmt.lower()}"
    Image.new("RGB", (20, 10), "white").save(p, format=fmt)
    assert engine.predict(p).image["format"] == fmt


def test_inference_errors_are_wrapped(engine, jpg):
    def boom(*a, **k):
        raise RuntimeError("MPS backend out of memory")

    engine.reader.readtext = boom
    with pytest.raises(InferenceError, match="RuntimeError: MPS backend out of memory"):
        engine.predict(jpg)


def test_malformed_reader_output_is_an_inference_error(engine, jpg):
    engine.reader.output = [("only two", 0.5)]
    with pytest.raises(InferenceError, match="unexpected EasyOCR output"):
        engine.predict(jpg)


# --- command line ------------------------------------------------------------------------------------------------

@pytest.fixture
def fake_cli(monkeypatch):
    monkeypatch.setattr(ocr_engine, "OCREngine", lambda device, download_enabled: OCREngine(
        device=device, reader_factory=FakeReader))


def test_cli_saves_result(fake_cli, jpg, tmp_path, monkeypatch):
    monkeypatch.setattr(ocr_engine, "_manifest_lookup", lambda sha: None)
    out = tmp_path / "res.json"
    assert ocr_engine.main([str(jpg), "--out", str(out)]) == 0
    d = json.loads(out.read_text())
    assert d["image"]["id"] == "receipt" and d["num_detections"] == 4


def test_cli_names_dataset_samples_and_refuses_test_split(fake_cli, jpg, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(ocr_engine, "_manifest_lookup",
                        lambda sha: {"id": "sroie-train-0001", "split": "dev", "dataset": "sroie"})
    out = tmp_path / "dev.json"
    assert ocr_engine.main([str(jpg), "--out", str(out)]) == 0
    d = json.loads(out.read_text())
    assert (d["image"]["id"], d["image"]["split"], d["image"]["dataset"]) == ("sroie-train-0001", "dev", "sroie")

    monkeypatch.setattr(ocr_engine, "_manifest_lookup",
                        lambda sha: {"id": "sroie-test-0001", "split": "test", "dataset": "sroie"})
    assert ocr_engine.main([str(jpg), "--out", str(tmp_path / "t.json")]) == 2
    assert "held-out TEST split" in capsys.readouterr().err
    assert not (tmp_path / "t.json").exists()


def test_cli_exit_codes(fake_cli, tmp_path, capsys):
    assert ocr_engine.main([str(tmp_path / "missing.jpg")]) == 2
    assert "image not found" in capsys.readouterr().err


def test_manifest_lookup_finds_prepared_samples():
    from ocr.dataprep.common import ANN_DIR

    manifests = sorted(ANN_DIR.glob("*/*/manifest.json"))
    if not manifests:
        pytest.skip("no manifests")
    s = json.loads(manifests[0].read_text())["samples"][0]
    assert ocr_engine._manifest_lookup(s["image_sha256"])["id"] == s["id"]
    assert ocr_engine._manifest_lookup("0" * 64) is None


# --- real models (skipped unless the weights are downloaded) -----------------------------------------------------

@pytest.mark.models
def test_real_engine_end_to_end_on_synthetic_image(tmp_path):
    if not (Path.home() / ".EasyOCR" / "model" / "craft_mlt_25k.pth").exists():
        pytest.skip("EasyOCR weights not downloaded")
    from PIL import ImageDraw, ImageFont

    p = tmp_path / "synthetic.png"
    im = Image.new("RGB", (400, 120), "white")
    ImageDraw.Draw(im).text((20, 35), "MILK 2.98", fill="black", font=ImageFont.load_default(size=40))
    im.save(p)
    engine = OCREngine(device="cpu")
    r1, r2 = engine.predict(p), engine.predict(p)
    d = json.loads(r1.to_json())
    assert d["engine"]["detector"]["sha256"] and d["engine"]["recognizer"]["sha256"]
    assert d["num_detections"] >= 1 and all(isinstance(x["text"], str) for x in d["detections"])
    assert [x.to_dict() for x in r1.detections] == [x.to_dict() for x in r2.detections]  # deterministic on CPU
