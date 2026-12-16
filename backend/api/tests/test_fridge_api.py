"""The fridge-scanning endpoint. Most tests replace the YOLO detector with a fake, so they check the HTTP layer
alone; one `models` test runs the real detector (skipped until the YOLO weights are downloaded).

`fixtures/fridge_scan_response.json` is the response contract: these tests check the server produces exactly that
shape, and the iOS LogicTests decode the same file, so the app and the server cannot drift apart.
"""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from api import app as api_app
from api.app import create_app

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "fridge_scan_response.json").read_text())


def _jpeg(size=(640, 480)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, "white").save(buf, "JPEG")
    return buf.getvalue()


class FakeDetector:
    def __init__(self, found=None, error: Exception | None = None, load_error: Exception | None = None):
        self.found = found if found is not None else {"items": FIXTURE["fridge"]["items"],
                                                       "detections": FIXTURE["fridge"]["detections"]}
        self.error, self.load_error = error, load_error
        self.loads, self.paths, self.existed = 0, [], []

    def factory(self):
        self.loads += 1
        if self.load_error:
            raise self.load_error
        return object()

    def runner(self, path, service):
        self.paths.append(path)
        self.existed.append(Path(path).exists())
        if self.error:
            raise self.error
        return self.found


class FakeOCR:
    loads = 0

    def factory(self):
        FakeOCR.loads += 1
        return object()

    def runner(self, path, engine):
        return {"parse": {"schema": "receipt-items/1", "items": [], "review_required": False, "review_reasons": []},
                "prediction": {"image": {}}, "seconds": {}}


def _client(det: FakeDetector) -> TestClient:
    ocr = FakeOCR()
    return TestClient(create_app(engine_factory=ocr.factory, runner=ocr.runner, preload=False,
                                 detector_factory=det.factory, detector_runner=det.runner,
                                 known_foods=lambda: FIXTURE["fridge"]["known_foods"]))


def _scan(c, data=None, name="fridge.jpg", ctype="image/jpeg"):
    return c.post("/v1/fridge/scan", files={"image": (name, _jpeg() if data is None else data, ctype)})


def test_response_matches_the_contract_fixture():
    det = FakeDetector()
    with _client(det) as c:
        r = _scan(c)
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) == set(FIXTURE)
    assert body["fridge"] == FIXTURE["fridge"]
    # The number of food classes depends on which model file is loaded (COCO: 10, grocery model: 81).
    detector = {k: v for k, v in body["detector"].items() if k != "num_food_classes"}
    assert detector == {k: v for k, v in FIXTURE["detector"].items() if k != "num_food_classes"}
    assert isinstance(body["detector"]["num_food_classes"], int)
    assert body["image"] == {"format": "jpeg", "bytes": len(_jpeg()), "width": 640, "height": 480}
    assert set(body["seconds"]) == set(FIXTURE["seconds"])


def test_no_food_found_is_an_empty_list_not_an_error():
    with _client(FakeDetector(found={"items": [], "detections": []})) as c:
        r = _scan(c)
    assert r.status_code == 200
    assert r.json()["fridge"]["items"] == [] and r.json()["fridge"]["known_foods"]


def test_detector_loads_lazily_once_and_health_reports_it():
    det = FakeDetector()
    with _client(det) as c:
        assert c.get("/health").json()["fridge_detector_loaded"] is False
        assert det.loads == 0
        _scan(c), _scan(c)
        h = c.get("/health").json()
    assert det.loads == 1 and h["fridge_detector_loaded"] is True and h["fridge_detector_error"] is None


def test_photo_is_written_for_the_detector_then_deleted():
    det = FakeDetector()
    with _client(det) as c:
        _scan(c)
    assert det.existed == [True] and not Path(det.paths[0]).exists()


@pytest.mark.parametrize("data,status,code", [
    (b"", 400, "empty_upload"),
    (b"not an image at all", 415, "unsupported_image"),
    (b"\x00\x00\x00\x18ftypheic" + b"\x00" * 40, 415, "unsupported_image"),
])
def test_bad_uploads_are_refused_without_loading_the_detector(data, status, code):
    det = FakeDetector()
    with _client(det) as c:
        r = _scan(c, data=data)
    assert r.status_code == status and r.json()["error"]["code"] == code
    assert det.loads == 0


def test_truncated_jpeg_is_invalid_image():
    with _client(FakeDetector()) as c:
        r = _scan(c, data=_jpeg()[:40])
    assert r.status_code == 422 and r.json()["error"]["code"] == "invalid_image"


def test_oversized_upload_is_refused(monkeypatch):
    monkeypatch.setattr(api_app, "MAX_UPLOAD_BYTES", 100)
    with _client(FakeDetector()) as c:
        r = _scan(c)
    assert r.status_code == 413 and r.json()["error"]["code"] == "image_too_large"


def test_detector_load_failure_is_503_and_reported_by_health():
    det = FakeDetector(load_error=RuntimeError("no internet to download yolo11n.pt"))
    with _client(det) as c:
        r = _scan(c)
        h = c.get("/health").json()
    assert r.status_code == 503 and r.json()["error"]["code"] == "detector_unavailable"
    assert "yolo11n.pt" in r.json()["error"]["message"]
    assert h["fridge_detector_loaded"] is False and "yolo11n.pt" in h["fridge_detector_error"]


def test_detector_crash_is_500_with_a_message():
    with _client(FakeDetector(error=RuntimeError("boom"))) as c:
        r = _scan(c)
    assert r.status_code == 500 and r.json()["error"]["code"] == "detection_failed"


def test_receipt_endpoint_is_unaffected_and_does_not_load_the_detector():
    det = FakeDetector()
    with _client(det) as c:
        r = c.post("/v1/receipts/scan", files={"image": ("r.jpg", _jpeg(), "image/jpeg")})
    assert r.status_code == 200 and r.json()["receipt"]["schema"] == "receipt-items/1"
    assert "fridge" not in r.json() and det.loads == 0


@pytest.mark.models
def test_real_detector_on_a_photo_without_food():
    """The real detector and weights: Ultralytics' bundled street photo has a bus and people, no food."""
    if not api_app.YOLO_WEIGHTS.exists():
        pytest.skip(f"YOLO weights not downloaded ({api_app.YOLO_WEIGHTS})")
    import ultralytics
    bus = Path(ultralytics.__file__).parent / "assets" / "bus.jpg"
    ocr = FakeOCR()
    with TestClient(create_app(engine_factory=ocr.factory, runner=ocr.runner, preload=False)) as c:
        r = c.post("/v1/fridge/scan", files={"image": ("bus.jpg", bus.read_bytes(), "image/jpeg")})
    assert r.status_code == 200, r.text
    fridge = r.json()["fridge"]
    assert fridge["items"] == [] and all(not d["is_food"] for d in fridge["detections"])
    assert len(fridge["known_foods"]) == 10
