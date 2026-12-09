"""Detection-parameter experiments: what may be varied, the configurations, the subset, cache identity.

How each parameter acts in the INSTALLED EasyOCR 1.7.2 (read from easyocr/easyocr.py,
detection.py, imgproc.py, craft_utils.py and utils.py; see docs/detection_experiments.md):

  CRAFT input  canvas_size, mag_ratio   imgproc.resize_aspect_ratio: long side ->
               min(mag_ratio * long side, canvas_size); so mag_ratio is capped by canvas_size and a
               larger image is DOWNSCALED to canvas_size whatever mag_ratio is.
  CRAFT maps   low_text                 pixel threshold on the character (region) score map
               link_threshold           pixel threshold on the affinity (link) map; the union of both
                                        masks is split into 4-connected components (one per box)
               text_threshold           a component is kept only if its PEAK region score reaches it
  Grouping     slope_ths                boxes steeper than this are 'free' (rotated) and never merged
               ycenter_ths              same-line test: |centre - line mean centre| < ycenter_ths*mean height
               height_ths               merge only boxes of similar height (|dh| < height_ths*mean height)
               width_ths                merge neighbours on a line when gap < width_ths * box height
               add_margin               padding added to every final box (recognizer crop)
  Filter       min_size                 drop final boxes whose longer side (incl. margin) is <= min_size px
                                        (original-image pixels); 0 disables the filter
"""

from __future__ import annotations

import hashlib
import inspect
import json
import os
from pathlib import Path

SCHEMA = "detection-experiment/1"

# name -> pipeline stage. Only these may be varied by an experiment.
DETECTION_PARAMS = {
    "canvas_size": "craft_input", "mag_ratio": "craft_input",
    "text_threshold": "craft_maps", "low_text": "craft_maps", "link_threshold": "craft_maps",
    "slope_ths": "grouping", "ycenter_ths": "grouping", "height_ths": "grouping", "width_ths": "grouping",
    "add_margin": "grouping", "min_size": "filter",
}

# Experiments: ONE parameter changed per configuration; everything else is EasyOCR's default.
CONFIGS: dict[str, dict] = {
    "baseline": {},
    "min_size_5": {"min_size": 5},
    "mag_ratio_1.5": {"mag_ratio": 1.5},
    "link_threshold_0.6": {"link_threshold": 0.6},
    "width_ths_0.3": {"width_ths": 0.3},
}

# Fixed representative subset (development split only): 4 receipts per dataset, chosen from the
# baseline evaluation (results/baseline_eval/dev-cpu) BEFORE any experiment was run.
SUBSET: dict[str, str] = {
    "cord-validation-0041": "most missed short tokens in CORD (22 single-character misses of 77 regions)",
    "cord-validation-0011": "missed quantities (8 single-character misses, all menu.cnt/separators)",
    "cord-validation-0014": "merge-heavy (10 merge groups) with 4 missed single characters",
    "cord-validation-0034": "relatively clean (end-to-end CER 11%) with a few missed quantities",
    "sroie-train-0330": "most missed short tokens in SROIE (17 single-character misses)",
    "sroie-train-0134": "long receipt downscaled for CRAFT (0.88), 5 single-character misses, 6 merges",
    "sroie-train-0618": "5 missed single characters, otherwise typical",
    "sroie-train-0502": "relatively clean (end-to-end CER 11%, nothing missed)",
    "uniquedata-03": "column merge failure (tax-flag and cents columns as tall boxes), item CER 76%",
    "uniquedata-09": "column merge failure (price + 'FS' block as one tall box), item CER 43%",
    "uniquedata-14": "column merge failure (price and 'X' columns), large photo (mag_ratio capped)",
    "uniquedata-02": "relatively clean grocery photo (item CER 6%)",
}
COLUMN_MERGE_IMAGES = ("uniquedata-03", "uniquedata-09", "uniquedata-14")


# Phase 7B: preprocessing on top of the selected Phase 7A detection configuration.
SELECTED = "min_size_5+mag_ratio_1.5"
SELECTED_OVERRIDES = {"min_size": 5, "mag_ratio": 1.5}
PREPROCESSING = ("array_identity", "clahe", "adaptive_threshold", "deskew")  # array_identity = 'none' via arrays


class ConfigError(ValueError):
    pass


def readtext_defaults() -> dict:
    """EasyOCR's own readtext defaults, from the installed library's signature."""
    import easyocr

    sig = inspect.signature(easyocr.Reader.readtext)
    return {k: v.default for k, v in sig.parameters.items()  # same filter as OCREngine records
            if k not in ("self", "image") and v.default is not inspect.Parameter.empty
            and isinstance(v.default, (int, float, str, bool, type(None)))}


def validate(overrides: dict, defaults: dict | None = None) -> dict:
    """Check an experiment's overrides against the installed implementation. Returns them unchanged."""
    defaults = readtext_defaults() if defaults is None else defaults
    for k, v in overrides.items():
        if k not in defaults:
            raise ConfigError(f"{k!r} is not a readtext parameter of the installed EasyOCR")
        if k not in DETECTION_PARAMS:
            raise ConfigError(f"{k!r} is not a detection parameter (only {sorted(DETECTION_PARAMS)})")
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            raise ConfigError(f"{k}={v!r}: must be a number")
        if k in ("min_size", "canvas_size") and not isinstance(v, int):
            raise ConfigError(f"{k}={v!r}: must be an integer (pixels)")
        if k in ("text_threshold", "low_text", "link_threshold") and not 0 < v < 1:
            raise ConfigError(f"{k}={v!r}: CRAFT score maps lie in [0, 1]; a threshold must be in (0, 1)")
        if k == "mag_ratio" and v <= 0:
            raise ConfigError(f"mag_ratio={v!r}: must be > 0")
        if k == "canvas_size" and v < 32:
            raise ConfigError(f"canvas_size={v!r}: CRAFT pads to multiples of 32; must be >= 32")
        if k in ("min_size", "width_ths", "height_ths", "ycenter_ths", "slope_ths", "add_margin") and v < 0:
            raise ConfigError(f"{k}={v!r}: must be >= 0")
    eff = {**defaults, **overrides}
    if eff["text_threshold"] < eff["low_text"]:
        # every component already has pixels above low_text, so text_threshold would filter nothing
        raise ConfigError(f"text_threshold ({eff['text_threshold']}) below low_text ({eff['low_text']}) has no effect")
    return dict(overrides)


def detector_scale(width: int, height: int, mag_ratio: float = 1.0, canvas_size: int = 2560) -> float:
    """Scale of the image CRAFT actually sees (imgproc.resize_aspect_ratio)."""
    long = max(width, height)
    return min(mag_ratio * long, canvas_size) / long


# --- cache identity ----------------------------------------------------------------------------------------------

def _sha256(path: Path) -> str | None:
    if not path.is_file():
        return None
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def current_environment(device: str) -> dict:
    """What determines predictions besides the image and parameters, read without loading the models."""
    import easyocr
    import torch
    from easyocr.config import MODULE_PATH, detection_models, recognition_models

    store = Path(os.path.expanduser(MODULE_PATH)) / "model"
    return {"device": device, "easyocr": easyocr.__version__, "torch": torch.__version__,
            "detector_sha256": _sha256(store / detection_models["craft"]["filename"]),
            "recognizer_sha256": _sha256(store / recognition_models["gen2"]["english_g2"]["filename"]),
            "recognizer_int8_quantized": device == "cpu"}


def identity(image_sha256: str, environment: dict, params: dict, preprocessing: dict | None = None) -> dict:
    """Everything a cached prediction must match: image, device, versions, model hashes, ALL parameters,
    and (only when used) the preprocessing spec: method, complete parameters, algorithm version and the
    array input route. Without preprocessing the identity is exactly the Phase 7A one."""
    ident = {"schema": SCHEMA, "image_sha256": image_sha256, **environment,
             "readtext_params": dict(sorted(params.items()))}
    if preprocessing is not None:
        ident["preprocessing"] = preprocessing
    return ident


def identity_of_prediction(pred: dict) -> dict:
    """The identity a saved OCR result was actually produced under (from what the engine recorded)."""
    e = pred.get("engine", {})
    env = {"device": e.get("device"), "easyocr": (e.get("versions") or {}).get("easyocr"),
           "torch": (e.get("versions") or {}).get("torch"),
           "detector_sha256": (e.get("detector") or {}).get("sha256"),
           "recognizer_sha256": (e.get("recognizer") or {}).get("sha256"),
           "recognizer_int8_quantized": e.get("recognizer_int8_quantized")}
    return identity(pred.get("image", {}).get("sha256"), env, e.get("readtext_params") or {},
                    (pred.get("preprocessing") or {}).get("spec"))


def key(ident: dict) -> str:
    return hashlib.sha256(json.dumps(ident, sort_keys=True, default=repr).encode()).hexdigest()
