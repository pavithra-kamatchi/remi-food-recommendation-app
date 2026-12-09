"""Baseline OCR engine: EasyOCR's pretrained English detector + recognizer, unmodified.

    from ocr.ocr_engine import OCREngine
    engine = OCREngine(device="cpu")            # loads the models once
    result = engine.predict("path/to/receipt.jpg")  # call as often as needed
    result.to_dict()  /  result.save("out.json")

What is EasyOCR's and what is ours
  EasyOCR (pretrained, used as-is):
    * CRAFT text detector (craft_mlt_25k.pth): finds text regions.
    * english_g2 recognizer (CRNN-style CNN + BiLSTM + CTC): reads each region.
    * Its own image loading, resizing, thresholds and box merging, with the
      library's default parameters (recorded in every result).
  Ours (this module): validating inputs, loading the models once, choosing the
  device, timing, recording versions and weight hashes, and converting the raw
  output to JSON. Nothing here alters predictions: no confidence filtering, no
  text correction, no merging, no preprocessing.

Command line:  python -m ocr.ocr_engine IMAGE [--device cpu|mps] [--out FILE]
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import inspect
import json
import platform
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

RESULT_SCHEMA = "ocr-result/0.1"
LANGUAGES = ("en",)
DEVICES = ("cpu", "mps")
DEFAULT_DEVICE = "cpu"  # the reproducible baseline; MPS also skips int8 recognizer quantization
# Formats both of EasyOCR's file readers (scikit-image and OpenCV) decode. MPO is
# the multi-picture JPEG some phones write; its first frame is a normal JPEG.
SUPPORTED_FORMATS = ("JPEG", "MPO", "PNG", "WEBP", "BMP")
# readtext arguments that change what readtext returns (not just which boxes/text): never overridden.
OUTPUT_SHAPE_PARAMS = frozenset({"detail", "paragraph", "output_format"})


# --- errors ------------------------------------------------------------------------------------------------------

class OCRError(Exception):
    """Base class for every error this module raises."""


class ImageNotFoundError(OCRError):
    pass


class InvalidImageError(OCRError):
    """The file exists but is not a decodable image."""


class UnsupportedImageError(OCRError):
    """A real image, but in a format or state the baseline cannot read faithfully."""


class ModelUnavailableError(OCRError):
    """Weights are not on disk (and downloading was not allowed) or failed to load."""


class DeviceUnavailableError(OCRError):
    pass


class InferenceError(OCRError):
    """EasyOCR raised while processing a valid image."""


# --- results -----------------------------------------------------------------------------------------------------

@dataclass
class Detection:
    """One region exactly as EasyOCR returned it."""

    index: int  # position in EasyOCR's output list
    polygon: list[list[float]]  # 4 points [x, y] in pixels of the original image, EasyOCR's order
    text: str
    confidence: float

    def to_dict(self) -> dict:
        return {"index": self.index, "polygon": self.polygon, "text": self.text, "confidence": self.confidence}


@dataclass
class OCRResult:
    image: dict
    engine: dict
    timing: dict
    detections: list[Detection] = field(default_factory=list)
    run: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "schema": RESULT_SCHEMA,
            "image": self.image,
            "engine": self.engine,
            "timing": self.timing,
            "run": self.run,
            "num_detections": len(self.detections),
            "detections": [d.to_dict() for d in self.detections],
        }

    def to_json(self, indent: int | None = 2) -> str:
        return json.dumps(self.to_dict(), indent=indent, ensure_ascii=False)

    def save(self, path: str | Path) -> Path:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(self.to_json() + "\n", encoding="utf-8")
        return p


# --- helpers -----------------------------------------------------------------------------------------------------

def _plain(v: Any) -> Any:
    """numpy scalars/arrays -> Python numbers/lists, value-preserving (int stays int, float64 -> float)."""
    if hasattr(v, "tolist"):  # numpy arrays and numpy scalars
        return v.tolist()
    if isinstance(v, (list, tuple)):
        return [_plain(x) for x in v]
    return v


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def inspect_image(path: str | Path) -> dict:
    """Validate an image file for the baseline and describe it. Raises an OCRError subclass."""
    from PIL import Image, UnidentifiedImageError

    p = Path(path).expanduser()
    if not p.exists():
        raise ImageNotFoundError(f"image not found: {p}")
    if not p.is_file():
        raise ImageNotFoundError(f"not a file: {p}")
    try:
        with Image.open(p) as im:
            fmt, (w, h) = im.format, im.size
            orientation = im.getexif().get(0x0112)
            im.load()  # decode fully: catches truncated or corrupt files
    except UnidentifiedImageError as e:
        raise InvalidImageError(f"not a recognisable image (or an unsupported format such as HEIC): {p}") from e
    except (OSError, SyntaxError, ValueError) as e:
        raise InvalidImageError(f"image could not be decoded ({e}): {p}") from e
    if fmt not in SUPPORTED_FORMATS:
        raise UnsupportedImageError(f"format {fmt} is not supported (use {', '.join(SUPPORTED_FORMATS)}): {p}")
    if orientation not in (None, 1):
        # EasyOCR reads the colour image with scikit-image (ignores EXIF rotation) and the grey
        # image with OpenCV (applies it): the detector and recognizer would see different images.
        raise UnsupportedImageError(
            f"EXIF orientation {orientation}: EasyOCR's two loaders would disagree on rotation. "
            f"Rotate the pixels and drop the EXIF tag first (preprocessing is a later phase): {p}")
    return {"path": str(p), "width": w, "height": h, "format": fmt, "sha256": _sha256_file(p)}


def _readtext_defaults(reader) -> dict:
    """EasyOCR's own default readtext parameters, recorded so the baseline is reproducible."""
    try:
        sig = inspect.signature(reader.readtext)
    except (TypeError, ValueError):
        return {}
    return {k: v.default for k, v in sig.parameters.items()
            if k != "image" and v.default is not inspect.Parameter.empty
            and isinstance(v.default, (int, float, str, bool, type(None)))}


# --- the engine --------------------------------------------------------------------------------------------------

class OCREngine:
    """Owns one EasyOCR Reader (models loaded once) and runs it on image files."""

    def __init__(self, device: str = DEFAULT_DEVICE, *, model_dir: str | Path | None = None,
                 download_enabled: bool = False, reader_factory: Callable[..., Any] | None = None):
        if device not in DEVICES:
            raise ValueError(f"device must be one of {DEVICES}, got {device!r}")
        if device == "mps":
            import torch

            if not torch.backends.mps.is_available():
                raise DeviceUnavailableError("device 'mps' requested but PyTorch reports MPS is not available")
        self.device = device
        self._calls = 0
        if reader_factory is None:
            import easyocr

            reader_factory = easyocr.Reader
        kwargs = {"gpu": False if device == "cpu" else "mps", "download_enabled": download_enabled,
                  "verbose": False}
        if model_dir is not None:
            kwargs["model_storage_directory"] = str(model_dir)
        t0 = time.perf_counter()
        try:
            self.reader = reader_factory(list(LANGUAGES), **kwargs)
        except FileNotFoundError as e:  # EasyOCR's message when weights are missing and downloads are off
            raise ModelUnavailableError(
                f"EasyOCR model weights not found ({e}). Download them once with: "
                f"python -c \"import easyocr; easyocr.Reader(['en'], gpu=False)\"") from e
        except Exception as e:
            raise ModelUnavailableError(f"could not initialise EasyOCR on {device}: {e}") from e
        self.model_load_seconds = time.perf_counter() - t0
        self.engine_info = self._describe()

    def _describe(self) -> dict:
        info: dict = {"library": "easyocr", "languages": list(LANGUAGES), "device": self.device}
        try:
            import easyocr
            import torch
            import torchvision

            info["versions"] = {"easyocr": easyocr.__version__, "torch": torch.__version__,
                                "torchvision": torchvision.__version__, "python": platform.python_version(),
                                "platform": platform.platform()}
            info["torch_num_threads"] = torch.get_num_threads()
            from easyocr.config import detection_models, recognition_models

            store = Path(getattr(self.reader, "model_storage_directory", "") or "")
            models = {"detector": ("craft", detection_models["craft"]["filename"]),
                      "recognizer": ("english_g2", recognition_models["gen2"]["english_g2"]["filename"])}
            for role, (name, fname) in models.items():
                wp = store / fname
                info[role] = {"name": name, "weights": fname,
                              "sha256": _sha256_file(wp) if wp.is_file() else None}
        except Exception as e:  # description must never break inference; record why it is incomplete
            info["describe_error"] = repr(e)
        # EasyOCR 1.7.2 quantizes the recognizer to int8 on CPU only (default quantize=True)
        info["recognizer_int8_quantized"] = self.device == "cpu"
        info["readtext_params"] = _readtext_defaults(self.reader)
        return info

    def _check_readtext_params(self, params: dict | None) -> dict:
        """Experimental overrides of EasyOCR's readtext keyword arguments (None/{} = the baseline)."""
        if not params:
            return {}
        if "image" in params or not set(params) <= set(self.engine_info["readtext_params"]):
            unknown = sorted(set(params) - set(self.engine_info["readtext_params"]))
            raise ValueError(f"not an EasyOCR readtext parameter with a default: {unknown or ['image']}")
        bad = sorted(set(params) & OUTPUT_SHAPE_PARAMS)
        if bad:
            raise ValueError(f"{bad} change the shape of EasyOCR's output and are not supported")
        return dict(params)

    def predict(self, image_path: str | Path, image_id: str | None = None, *,
                readtext_params: dict | None = None) -> OCRResult:
        """Run EasyOCR on one image file and return every detection it produced, unmodified.

        readtext_params: optional overrides of EasyOCR's readtext keyword arguments, for
        controlled experiments (ocr/experiments). Omitted, the call is exactly the baseline's
        readtext(path) with EasyOCR's own defaults. Given, the result records the overrides and
        the complete effective parameters in engine["readtext_overrides"/"readtext_params"].
        """
        overrides = self._check_readtext_params(readtext_params)
        image = inspect_image(image_path)
        image = {"id": image_id or Path(image_path).stem, **image}
        t0 = time.perf_counter()
        try:
            if overrides:
                raw = self.reader.readtext(image["path"], **overrides)
            else:
                raw = self.reader.readtext(image["path"])  # EasyOCR's default parameters, file-path input
        except Exception as e:
            raise InferenceError(f"EasyOCR failed on {image['path']}: {type(e).__name__}: {e}") from e
        seconds = time.perf_counter() - t0
        return self._result(image, raw, seconds, overrides)

    def predict_arrays(self, rgb, grey, image: dict, *, readtext_params: dict | None = None) -> OCRResult:
        """Run EasyOCR on already-decoded arrays (ocr/preprocess.py): `rgb` (H x W x 3 uint8, RGB) for the
        detector and `grey` (H x W uint8) for the recognizer, exactly the pair EasyOCR builds itself when given
        a file path. EasyOCR's own numpy input is bypassed on purpose: it treats 3-channel arrays as BGR.
        readtext itself (all detection, grouping and recognition code) is unchanged. `image` describes the
        source file (id, path, width, height, format, sha256); polygons are in the ARRAYS' coordinates."""
        import numpy as np

        overrides = self._check_readtext_params(readtext_params)
        if not (isinstance(rgb, np.ndarray) and isinstance(grey, np.ndarray) and rgb.dtype == np.uint8
                and grey.dtype == np.uint8 and rgb.ndim == 3 and rgb.shape[2] == 3 and rgb.shape[:2] == grey.shape):
            raise UnsupportedImageError("predict_arrays needs uint8 RGB (H x W x 3) and grey (H x W) arrays of one size")
        t0 = time.perf_counter()
        try:
            with _supplied_input(rgb, grey) as token:
                raw = self.reader.readtext(token, **overrides)
        except Exception as e:
            raise InferenceError(f"EasyOCR failed on arrays for {image.get('path')}: {type(e).__name__}: {e}") from e
        seconds = time.perf_counter() - t0
        return self._result(dict(image), raw, seconds, overrides)

    def _result(self, image: dict, raw, seconds: float, overrides: dict) -> OCRResult:
        self._calls += 1
        detections = []
        for i, item in enumerate(raw):
            try:
                box, text, conf = item
            except (TypeError, ValueError) as e:
                raise InferenceError(f"unexpected EasyOCR output item {i}: {item!r}") from e
            detections.append(Detection(index=i, polygon=[[_plain(x), _plain(y)] for x, y in box],
                                        text=text, confidence=_plain(conf)))
        engine = self.engine_info
        if overrides:  # a copy: the baseline description shared by every call is never altered
            engine = {**self.engine_info, "readtext_params": {**self.engine_info["readtext_params"], **overrides},
                      "readtext_overrides": overrides}
        return OCRResult(
            image=image,
            engine=engine,
            timing={"inference_seconds": seconds, "model_load_seconds": self.model_load_seconds,
                    "call_index": self._calls,
                    "note": "inference excludes model loading; the first call on MPS includes kernel warm-up"},
            detections=detections,
            run={"created_at": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
                 "argv": sys.argv[1:] if Path(sys.argv[0]).name in ("ocr_engine.py", "__main__.py") else None},
        )


class _ArrayToken:
    """Stands in for the image argument of readtext while _supplied_input is active."""


_INPUT_LOCK = __import__("threading").Lock()


class _supplied_input:
    """Make easyocr.easyocr.reformat_input return (rgb, grey) for one readtext call (process-wide, locked)."""

    def __init__(self, rgb, grey):
        self.pair = (rgb, grey)

    def __enter__(self):
        try:
            import easyocr.easyocr as eo
        except ImportError:  # a fake reader in tests: nothing to patch
            self.eo = None
            return self.pair
        _INPUT_LOCK.acquire()
        self.eo, self.original, self.token = eo, eo.reformat_input, _ArrayToken()
        pair, original, token = self.pair, self.original, self.token
        eo.reformat_input = lambda image: pair if image is token else original(image)
        return token

    def __exit__(self, *exc):
        if self.eo is not None:
            self.eo.reformat_input = self.original
            _INPUT_LOCK.release()
        return False


# --- command line ------------------------------------------------------------------------------------------------

def _manifest_lookup(sha256: str) -> dict | None:
    """Find a prepared dataset sample with this image hash (to name outputs and protect the test split)."""
    from ocr.dataprep.common import ANN_DIR

    for m in sorted(ANN_DIR.glob("*/*/manifest.json")):
        for s in json.loads(m.read_text()).get("samples", []):
            if s.get("image_sha256") == sha256:
                return {"id": s["id"], "split": s["split"], "dataset": m.parent.name}
    return None


def main(argv: list[str] | None = None) -> int:
    import argparse

    ap = argparse.ArgumentParser(prog="python -m ocr.ocr_engine",
                                 description="Run the baseline EasyOCR engine on one image and save the raw result.")
    ap.add_argument("image", help="path to a JPEG, PNG, WEBP or BMP image")
    ap.add_argument("--device", choices=DEVICES, default=DEFAULT_DEVICE, help="default: cpu (the baseline)")
    ap.add_argument("--out", help="output JSON path (default: results/ocr_baseline/<device>/<image id>.json)")
    ap.add_argument("--image-id", help="identifier to record (default: dataset sample id, else file name)")
    ap.add_argument("--allow-test", action="store_true",
                    help="allow images from a held-out test split (final evaluation only)")
    ap.add_argument("--download", action="store_true", help="allow EasyOCR to download missing weights")
    a = ap.parse_args(argv)

    try:
        info = inspect_image(a.image)
        sample = _manifest_lookup(info["sha256"])
        if sample and sample["split"] == "test" and not a.allow_test:
            print(f"error: {sample['id']} is in the held-out TEST split; refusing (pass --allow-test only for "
                  f"final evaluation)", file=sys.stderr)
            return 2
        image_id = a.image_id or (sample["id"] if sample else Path(a.image).stem)
        engine = OCREngine(device=a.device, download_enabled=a.download)
        result = engine.predict(a.image, image_id=image_id)
        if sample:
            result.image["dataset"], result.image["split"] = sample["dataset"], sample["split"]
    except (ImageNotFoundError, InvalidImageError, UnsupportedImageError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    except (ModelUnavailableError, DeviceUnavailableError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 3
    except InferenceError as e:
        print(f"error: {e}", file=sys.stderr)
        return 4
    from ocr.dataprep.common import OCR_DIR

    out = Path(a.out) if a.out else OCR_DIR / "results" / "ocr_baseline" / a.device / f"{image_id}.json"
    result.save(out)
    print(f"{image_id}: {len(result.detections)} detections in {result.timing['inference_seconds']:.2f}s "
          f"on {a.device} (model load {result.timing['model_load_seconds']:.2f}s) -> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
