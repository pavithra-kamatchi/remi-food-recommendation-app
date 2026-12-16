"""The receipt-scanning API. Invented images only: no dataset receipt is read.

Most tests replace the OCR engine and pipeline with fakes, so they check the HTTP layer alone in milliseconds.
One `models` test runs the real pipeline end to end on a synthetic receipt (skipped without EasyOCR weights).
"""

from __future__ import annotations

import io
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw, ImageFont

from api import app as api_app
from api.app import API_SCHEMA, create_app, sniff_format
from ocr.ocr_engine import InvalidImageError, ModelUnavailableError, UnsupportedImageError


def _jpeg(size=(40, 30)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, "white").save(buf, "JPEG")
    return buf.getvalue()


def _png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (40, 30), "white").save(buf, "PNG")
    return buf.getvalue()


FAKE_PARSE = {
    "schema": "receipt-items/1", "algorithm": "contextual",
    "items": [{"name_raw": "MILK", "description_raw": "MILK 1 GAL", "status": "item", "review_required": False,
               "review_reasons": set(), "package_size": {"value": 1.0, "unit": "gal", "status": "observed"},
               "inventory_quantity": {"value": 1, "unit": "package", "assumed": True,
                                      "basis": "assumed_one_package"}}],
    "metadata": {"store_name": {"value": "TEST MART"}}, "review_required": False, "review_reasons": [],
}


class Recorder:
    """Fake engine factory and runner that record what the API asked for."""

    def __init__(self, result=None, error: Exception | None = None, load_error: Exception | None = None):
        self.result, self.error, self.load_error = result or FAKE_PARSE, error, load_error
        self.loads, self.paths, self.existed = 0, [], []

    def factory(self):
        self.loads += 1
        if self.load_error:
            raise self.load_error
        return object()

    def runner(self, path, engine):
        self.paths.append(path)
        self.existed.append(Path(path).exists())
        if self.error:
            raise self.error
        return {"parse": self.result, "prediction": {"image": {"width": 40, "height": 30, "exif_orientation": 1}},
                "seconds": {"total": 0.01}}


def _client(rec: Recorder, preload=True) -> TestClient:
    return TestClient(create_app(engine_factory=rec.factory, runner=rec.runner, preload=preload))


def test_sniff_format():
    assert sniff_format(_jpeg()[:16]) == "jpeg"
    assert sniff_format(_png()[:16]) == "png"
    assert sniff_format(b"\x00\x00\x00\x18ftypheic") is None
    assert sniff_format(b"hello") is None


def test_health_reports_models_loaded_at_startup():
    rec = Recorder()
    with _client(rec) as c:
        body = c.get("/health").json()
    assert body["status"] == "ok" and body["schema"] == API_SCHEMA
    assert body["models_loaded"] is True and rec.loads == 1


def test_scan_returns_the_parse_result_unchanged_and_json_safe():
    rec = Recorder()
    with _client(rec) as c:
        r = c.post("/v1/receipts/scan", files={"image": ("receipt.jpg", _jpeg(), "image/jpeg")})
    assert r.status_code == 200
    body = r.json()
    assert body["schema"] == API_SCHEMA
    item = body["receipt"]["items"][0]
    assert body["receipt"]["schema"] == "receipt-items/1"
    assert item["description_raw"] == "MILK 1 GAL" and item["package_size"]["status"] == "observed"
    assert item["inventory_quantity"]["basis"] == "assumed_one_package"
    assert item["review_reasons"] == []                     # a set in Python, a list in JSON
    assert body["image"]["format"] == "jpeg" and body["image"]["width"] == 40
    assert body["pipeline"]["parser"] == "contextual"


def test_models_are_loaded_once_and_reused():
    rec = Recorder()
    with _client(rec) as c:
        for _ in range(3):
            assert c.post("/v1/receipts/scan", files={"image": ("r.png", _png(), "image/png")}).status_code == 200
    assert rec.loads == 1 and len(rec.paths) == 3


def test_uploaded_photo_is_written_for_the_pipeline_then_deleted():
    rec = Recorder()
    with _client(rec) as c:
        c.post("/v1/receipts/scan", files={"image": ("r.jpg", _jpeg(), "image/jpeg")})
    assert rec.existed == [True]
    assert not Path(rec.paths[0]).exists()


def test_declared_content_type_is_not_trusted():
    rec = Recorder()
    with _client(rec) as c:
        ok = c.post("/v1/receipts/scan", files={"image": ("r.bin", _jpeg(), "application/octet-stream")})
        bad = c.post("/v1/receipts/scan", files={"image": ("r.jpg", b"not an image at all", "image/jpeg")})
    assert ok.status_code == 200
    assert bad.status_code == 415 and bad.json()["error"]["code"] == "unsupported_image"
    assert len(rec.paths) == 1


def test_heic_is_refused_with_a_clear_message():
    with _client(Recorder()) as c:
        r = c.post("/v1/receipts/scan", files={"image": ("r.heic", b"\x00\x00\x00\x18ftypheic" + b"\0" * 64,
                                                         "image/heic")})
    assert r.status_code == 415 and "HEIC" in r.json()["error"]["message"]


def test_empty_and_missing_uploads():
    with _client(Recorder()) as c:
        empty = c.post("/v1/receipts/scan", files={"image": ("r.jpg", b"", "image/jpeg")})
        missing = c.post("/v1/receipts/scan")
    assert empty.status_code == 400 and empty.json()["error"]["code"] == "empty_upload"
    assert missing.status_code == 422


def test_oversized_upload_is_refused(monkeypatch):
    monkeypatch.setattr(api_app, "MAX_UPLOAD_BYTES", 100)
    with _client(Recorder()) as c:
        r = c.post("/v1/receipts/scan", files={"image": ("r.jpg", _jpeg((400, 400)), "image/jpeg")})
    assert r.status_code == 413 and r.json()["error"]["code"] == "image_too_large"


@pytest.mark.parametrize("error, status, code", [
    (InvalidImageError("image could not be decoded"), 422, "invalid_image"),
    (UnsupportedImageError("16-bit images are not supported"), 415, "unsupported_image"),
    (RuntimeError("boom"), 500, "ocr_failed"),
])
def test_pipeline_errors_become_clear_http_errors(error, status, code):
    with _client(Recorder(error=error)) as c:
        r = c.post("/v1/receipts/scan", files={"image": ("r.jpg", _jpeg(), "image/jpeg")})
    assert r.status_code == status
    assert r.json()["error"]["code"] == code and r.json()["error"]["message"]


def test_model_load_failure_is_503_and_reported_by_health():
    rec = Recorder(load_error=ModelUnavailableError("weights missing"))
    with _client(rec) as c:
        health = c.get("/health").json()
        r = c.post("/v1/receipts/scan", files={"image": ("r.jpg", _jpeg(), "image/jpeg")})
    assert health["models_loaded"] is False and "weights missing" in health["model_load_error"]
    assert r.status_code == 503 and r.json()["error"]["code"] == "ocr_unavailable"


def _synthetic_receipt() -> bytes:
    """An invented receipt, drawn with Pillow's built-in font."""
    lines = ["TEST MART", "", "BANANAS          1.29", "WHOLE MILK       3.49", "BREAD            2.99", "",
             "SUBTOTAL         7.77", "TAX              0.00", "TOTAL            7.77"]
    font = ImageFont.load_default(size=44)
    img = Image.new("RGB", (900, 120 + 70 * len(lines)), "white")
    d = ImageDraw.Draw(img)
    for i, line in enumerate(lines):
        d.text((60, 60 + 70 * i), line, fill="black", font=font)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=95)
    return buf.getvalue()


@pytest.mark.models
def test_real_pipeline_end_to_end_on_a_synthetic_receipt():
    if not (Path.home() / ".EasyOCR" / "model" / "craft_mlt_25k.pth").exists():
        pytest.skip("EasyOCR weights not downloaded")
    with TestClient(create_app()) as c:
        assert c.get("/health").json()["models_loaded"] is True
        r = c.post("/v1/receipts/scan", files={"image": ("receipt.jpg", _synthetic_receipt(), "image/jpeg")})
    assert r.status_code == 200, r.text
    receipt = r.json()["receipt"]
    assert receipt["schema"] == "receipt-items/1"
    names = " ".join(i.get("name_raw") or "" for i in receipt["items"]).upper()
    assert "MILK" in names and "BREAD" in names
    for item in receipt["items"]:
        for key in ("description_raw", "name_raw", "quantity", "inventory_quantity", "review_required"):
            assert key in item
