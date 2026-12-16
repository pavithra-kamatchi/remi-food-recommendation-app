"""HTTP API for the Remmi app: a receipt photo in, the OCR pipeline's structured result out; a fridge photo in,
the detected foods out.

    POST /v1/receipts/scan   multipart field `image` (JPEG or PNG)  ->  {"schema": "remmi-scan-api/1", "receipt": <receipt-items/1>, ...}
    POST /v1/fridge/scan     multipart field `image` (JPEG or PNG)  ->  {"schema": "remmi-scan-api/1", "fridge": {"items": [...], "detections": [...]}, ...}
    GET  /health             is the server up, and are the OCR models (and the fridge detector, once used) loaded?

The same server also serves the accounts backend (the accounts routers, mounted when `accounts=True`, as the
`app` below does): /auth, /users, /items, /recipes, /recommendations, /ratings, /grocery and /scan, backed by the
SQLite database `backend/remmi.db` (created and seeded with the default recipes at start-up; not in git).

The fridge endpoint runs the YOLO detector (`services/yolo_service.py`: the pretrained COCO YOLO11n
model, its 10 food classes, confidence 0.25, one item per class with the detection count as quantity). Its model is
loaded on the first fridge scan, not at start-up, so receipt scanning is never slowed down by it. The weights file
is `REMMI_YOLO_WEIGHTS`, by default `backend/api/models/yolo11n.pt` (downloaded there by Ultralytics on first use;
not in git).

The endpoint runs `ocr.pipeline.run` unchanged: same EasyOCR settings, second pass, row reconstruction and
contextual parser as `python -m ocr.scan`. The `receipt` field is the parser's `receipt-items/1` result as is
(descriptions, quantities, weights, package sizes, corrections, review flags; see ocr/docs/handoff.md). Only the
raw OCR detections and the image arrays are left out, to keep the response small.

The EasyOCR models are loaded once, when the server starts, and reused for every request. Requests are processed
one at a time, because one EasyOCR reader is not safe to share between threads. Uploaded photos are written to a
temporary file for the pipeline and deleted straight after; nothing is stored.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Callable

from fastapi import FastAPI, File, Request, UploadFile
from fastapi.responses import JSONResponse

API_SCHEMA = "remmi-scan-api/1"
MAX_UPLOAD_BYTES = 20 * 1024 * 1024
DEVICE = os.environ.get("REMMI_OCR_DEVICE", "cpu")
YOLO_WEIGHTS = Path(os.environ.get("REMMI_YOLO_WEIGHTS", Path(__file__).resolve().parent / "models" / "yolo11n.pt"))

log = logging.getLogger("remmi.api")


class APIError(Exception):
    """An error the client can act on; becomes `{"error": {"code", "message"}}` with `status`."""

    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def sniff_format(head: bytes) -> str | None:
    """JPEG or PNG from the file's first bytes (the declared content type is not trusted)."""
    if head.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    return None


def _json_safe(value: Any) -> Any:
    """The parse result contains sets and occasionally NumPy scalars; make it plain JSON."""
    def default(o):
        if isinstance(o, (set, frozenset)):
            return sorted(o, key=str)
        if hasattr(o, "item"):          # NumPy scalar
            return o.item()
        if isinstance(o, Path):
            return str(o)
        raise TypeError(f"not JSON serialisable: {type(o).__name__}")
    return json.loads(json.dumps(value, default=default, ensure_ascii=False))


class EngineHolder:
    """One OCR engine, loaded once and used by one request at a time."""

    def __init__(self, factory: Callable[[], Any]):
        self._factory = factory
        self._engine = None
        self._load_error: str | None = None
        self._load_lock = threading.Lock()
        self.run_lock = threading.Lock()
        self.load_seconds: float | None = None

    @property
    def loaded(self) -> bool:
        return self._engine is not None

    @property
    def load_error(self) -> str | None:
        return self._load_error

    def get(self):
        with self._load_lock:
            if self._engine is None:
                t0 = time.perf_counter()
                try:
                    self._engine = self._factory()
                except Exception as e:  # surfaced as 503 on every request until the server is fixed
                    self._load_error = str(e)
                    raise
                self._load_error = None
                self.load_seconds = time.perf_counter() - t0
            return self._engine


def read_image_upload(image: UploadFile) -> tuple[bytes, str]:
    """The uploaded photo's bytes and format, or the APIError the client should see."""
    data = image.file.read(MAX_UPLOAD_BYTES + 1)
    if not data:
        raise APIError(400, "empty_upload", "The uploaded file is empty.")
    if len(data) > MAX_UPLOAD_BYTES:
        raise APIError(413, "image_too_large",
                       f"The photo is larger than {MAX_UPLOAD_BYTES // (1024 * 1024)} MB. Upload a smaller JPEG.")
    fmt = sniff_format(data[:16])
    if fmt is None:
        raise APIError(415, "unsupported_image",
                       "Only JPEG and PNG photos are accepted (HEIC is not supported: convert to JPEG first).")
    return data, fmt


def _default_detector_factory():
    from services.yolo_service import YOLOService
    YOLO_WEIGHTS.parent.mkdir(parents=True, exist_ok=True)
    service = YOLOService(str(YOLO_WEIGHTS))
    service.model  # load now (downloads the weights on first use), so a failure is reported as unavailable
    return service


def _default_detector_runner(path: str, service) -> dict:
    return service.detect_with_labels(path)


def _known_foods() -> list[str]:
    from services.yolo_service import yolo_service
    return yolo_service.known_foods


def _image_size(path: str) -> dict:
    from PIL import Image
    with Image.open(path) as im:
        return {"width": im.width, "height": im.height}


def _default_engine_factory():
    from ocr.ocr_engine import OCREngine
    return OCREngine(DEVICE)


def _default_runner(path: str, engine) -> dict:
    from ocr import pipeline
    return pipeline.run(path, engine, device=DEVICE)


def _map_ocr_error(e: Exception) -> APIError:
    from ocr.ocr_engine import (DeviceUnavailableError, InferenceError, InvalidImageError, ModelUnavailableError,
                                UnsupportedImageError)
    if isinstance(e, UnsupportedImageError):
        return APIError(415, "unsupported_image", str(e))
    if isinstance(e, InvalidImageError):
        return APIError(422, "invalid_image", str(e))
    if isinstance(e, (ModelUnavailableError, DeviceUnavailableError)):
        return APIError(503, "ocr_unavailable", str(e))
    if isinstance(e, InferenceError):
        return APIError(500, "ocr_failed", str(e))
    return APIError(500, "ocr_failed", str(e))


def _pipeline_settings(run: dict) -> dict:
    from ocr import pipeline
    return {"readtext": pipeline.SELECTED_READTEXT, "two_pass": list(pipeline.TWO_PASS["stages"]), "rows": "adaptive",
            "parser": run["parse"].get("algorithm"), "device": DEVICE}


def create_app(engine_factory: Callable[[], Any] = _default_engine_factory,
               runner: Callable[[str, Any], dict] = _default_runner, preload: bool = True,
               detector_factory: Callable[[], Any] = _default_detector_factory,
               detector_runner: Callable[[str, Any], dict] = _default_detector_runner,
               known_foods: Callable[[], list[str]] = _known_foods, accounts: bool = False) -> FastAPI:
    """`engine_factory`, `runner`, `detector_factory` and `detector_runner` are replaceable so the HTTP layer can be
    tested without the models. `accounts` mounts the accounts backend and creates its database."""
    holder = EngineHolder(engine_factory)
    detector = EngineHolder(detector_factory)  # loaded lazily, on the first fridge scan

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if accounts:
            from database import create_tables
            from seed import seed_catalog_recipes, seed_default_recipes
            create_tables()
            seed_default_recipes()
            seed_catalog_recipes()
            log.info("accounts database ready")
        if preload:
            try:
                holder.get()
                log.info("OCR models loaded on %s in %.1f s", DEVICE, holder.load_seconds)
            except Exception as e:  # keep serving /health so the app can show a clear message
                log.error("could not load the OCR models: %s", e)
        yield

    app = FastAPI(title="Remmi API", version="1", lifespan=lifespan)
    app.state.engine = holder
    app.state.detector = detector

    if accounts:
        from routers import auth, grocery, items, ratings, recipes, recommendations, scan, users, votes
        for module in (auth, users, items, recipes, recommendations, ratings, grocery, scan, votes):
            app.include_router(module.router)

    @app.exception_handler(APIError)
    async def api_error(_: Request, exc: APIError):
        return JSONResponse(status_code=exc.status, content={"error": {"code": exc.code, "message": exc.message}})

    @app.get("/health")
    def health():
        return {"status": "ok", "schema": API_SCHEMA, "ocr_device": DEVICE, "models_loaded": holder.loaded,
                "model_load_error": holder.load_error, "fridge_detector_loaded": detector.loaded,
                "fridge_detector_error": detector.load_error}

    @app.post("/v1/receipts/scan")
    def scan_receipt(image: UploadFile = File(..., description="Receipt photo, JPEG or PNG")):
        data, fmt = read_image_upload(image)

        try:
            engine = holder.get()
        except Exception as e:
            raise APIError(503, "ocr_unavailable", f"The OCR models could not be loaded: {e}") from e

        fd, tmp = tempfile.mkstemp(prefix="remmi-receipt-", suffix=".jpg" if fmt == "jpeg" else ".png")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            t0 = time.perf_counter()
            with holder.run_lock:
                try:
                    run = runner(tmp, engine)
                except APIError:
                    raise
                except Exception as e:
                    from ocr.ocr_engine import OCRError
                    if isinstance(e, OCRError):
                        raise _map_ocr_error(e) from e
                    log.exception("pipeline failed")
                    raise APIError(500, "ocr_failed", f"The receipt could not be processed: {e}") from e
            wall = time.perf_counter() - t0
        finally:
            Path(tmp).unlink(missing_ok=True)

        info = run["prediction"].get("image", {}) if isinstance(run.get("prediction"), dict) else {}
        return _json_safe({
            "schema": API_SCHEMA,
            "receipt": run["parse"],
            "image": {"format": fmt, "bytes": len(data),
                      **{k: info.get(k) for k in ("width", "height", "exif_orientation") if k in info}},
            "pipeline": _pipeline_settings(run),
            "seconds": {**run.get("seconds", {}), "request": wall},
        })

    @app.post("/v1/fridge/scan")
    def scan_fridge(image: UploadFile = File(..., description="Fridge, shelf or counter photo, JPEG or PNG")):
        data, fmt = read_image_upload(image)
        try:
            service = detector.get()
        except Exception as e:
            raise APIError(503, "detector_unavailable", f"The food detector could not be loaded: {e}") from e

        fd, tmp = tempfile.mkstemp(prefix="remmi-fridge-", suffix=".jpg" if fmt == "jpeg" else ".png")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            try:
                size = _image_size(tmp)
            except Exception as e:
                raise APIError(422, "invalid_image", f"The photo could not be read: {e}") from e
            t0 = time.perf_counter()
            with detector.run_lock:
                try:
                    found = detector_runner(tmp, service)
                except APIError:
                    raise
                except Exception as e:
                    log.exception("fridge detection failed")
                    raise APIError(500, "detection_failed", f"The photo could not be processed: {e}") from e
            secs = time.perf_counter() - t0
        finally:
            Path(tmp).unlink(missing_ok=True)

        return _json_safe({
            "schema": API_SCHEMA,
            "fridge": {"items": found.get("items", []), "detections": found.get("detections", []),
                       "known_foods": known_foods()},
            "image": {"format": fmt, "bytes": len(data), **size},
            "detector": {"algorithm": "yolo_service", "model": Path(str(YOLO_WEIGHTS)).name,
                         "classes": "grocery-81" if getattr(service, "_grocery_mode", False) else "COCO-10",
                         "num_food_classes": len(getattr(service, "food_classes", None) or ()),
                         "confidence_threshold": 0.25},
            "seconds": {"detect": secs, "load": detector.load_seconds},
        })

    return app


app = create_app(accounts=True)
