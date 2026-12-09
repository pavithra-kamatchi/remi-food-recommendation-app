"""Image input and optional preprocessing for OCR, with exact coordinate bookkeeping.

    from ocr.preprocess import load, clahe, adaptive_threshold, deskew
    img = load("receipt.jpg")            # validated, decoded, EXIF orientation applied
    img = deskew(img)                    # optional steps; each returns a NEW Image
    polys_in_file_coords = img.to_stored(polys_in_processed_coords)

Coordinate systems
  * STORED: the pixel grid of the file as decoded without EXIF orientation. Dataset annotations
    and every cached prediction use it (no dataset image carries an EXIF orientation tag).
  * PROCESSED: the arrays handed to the OCR engine (upright after EXIF, possibly deskewed).
  Each Image carries `forward`, a 3x3 affine matrix mapping stored -> processed pixel coordinates
  (pixel-centre convention, as OpenCV uses), composed step by step, and the list of steps.
  OCR polygons are mapped back with its inverse before any evaluation. Files are only read.

Decoding (`load`) reproduces EasyOCR's own file-path loading so that, with no preprocessing,
the OCR input is identical to the baseline's: the colour image via easyocr.imgproc.loadImage
(scikit-image, RGB) for the detector and the grey image via cv2.imread(IMREAD_GRAYSCALE) for
the recognizer. EasyOCR's own numpy-array path is NOT used: it treats 3-channel arrays as BGR
and would change the input. OpenCV's EXIF auto-rotation is disabled; orientation is applied
here, identically to both arrays.

HEIC/HEIF is refused with a clear message: the iOS app should upload JPEG (see
docs/preprocessing.md); no HEIC decoder is a dependency.
"""

from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np

from ocr.ocr_engine import ImageNotFoundError, InvalidImageError, SUPPORTED_FORMATS, UnsupportedImageError

VERSION = "preprocess/1"  # part of the experiment cache identity, with the per-method version below
# Per-method algorithm versions; bump one when its algorithm changes. deskew 2: density profile (v1 used raw row
# sums, which corner triangles of the rotated frame bias towards small non-zero angles).
ALGORITHM_VERSIONS = {"none": 1, "clahe": 1, "adaptive_threshold": 1, "deskew": 2}


def version(method: str) -> str:
    v = ALGORITHM_VERSIONS[method]
    return VERSION if v == 1 else f"{VERSION}+{method}{v}"
HEIF_BRANDS = {b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis", b"mif1", b"msf1", b"avif"}

# PIL transpose applied for each EXIF orientation value (as PIL.ImageOps.exif_transpose does)
_EXIF_PIL = {2: "FLIP_LEFT_RIGHT", 3: "ROTATE_180", 4: "FLIP_TOP_BOTTOM", 5: "TRANSPOSE",
             6: "ROTATE_270", 7: "TRANSVERSE", 8: "ROTATE_90"}


# --- geometry ------------------------------------------------------------------------------------------------------

def exif_matrix(orientation: int | None, w: int, h: int) -> np.ndarray:
    """Stored -> upright pixel-centre coordinates for an EXIF orientation (1..8) of a w x h image."""
    W, H = w - 1, h - 1
    m = {None: [[1, 0, 0], [0, 1, 0]], 1: [[1, 0, 0], [0, 1, 0]],
         2: [[-1, 0, W], [0, 1, 0]],         # mirror horizontally
         3: [[-1, 0, W], [0, -1, H]],        # rotate 180
         4: [[1, 0, 0], [0, -1, H]],         # mirror vertically
         5: [[0, 1, 0], [1, 0, 0]],          # transpose
         6: [[0, -1, H], [1, 0, 0]],         # rotate 90 clockwise
         7: [[0, -1, H], [-1, 0, W]],        # transverse
         8: [[0, 1, 0], [-1, 0, W]]}         # rotate 90 counter-clockwise
    if orientation not in m:
        raise UnsupportedImageError(f"invalid EXIF orientation {orientation!r}")
    return np.vstack([np.array(m[orientation], float), [0, 0, 1]])


def apply(matrix: np.ndarray, points) -> list[list[float]]:
    pts = np.asarray(points, float).reshape(-1, 2)
    out = pts @ matrix[:2, :2].T + matrix[:2, 2]
    return [[float(x), float(y)] for x, y in out]


# --- the image container -------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Image:
    rgb: np.ndarray       # H x W x 3 uint8, RGB: the detector's input
    grey: np.ndarray      # H x W uint8: the recognizer's input
    info: dict            # path, stored width/height, format, sha256, exif_orientation
    forward: np.ndarray = field(default_factory=lambda: np.eye(3))  # stored -> processed
    steps: tuple = ()
    seconds: float = 0.0  # preprocessing time spent after loading

    @property
    def size(self) -> tuple[int, int]:
        return self.grey.shape[1], self.grey.shape[0]

    def to_stored(self, polygons):
        """Map polygons (lists of [x, y]) from processed to stored file coordinates."""
        inv = np.linalg.inv(self.forward)
        return [apply(inv, p) for p in polygons]

    def from_stored(self, polygons):
        return [apply(self.forward, p) for p in polygons]

    def _then(self, rgb, grey, step: dict, matrix: np.ndarray | None, seconds: float) -> "Image":
        if rgb.dtype != np.uint8 or grey.dtype != np.uint8 or rgb.shape[:2] != grey.shape or rgb.ndim != 3:
            raise ValueError(f"step {step['op']} produced invalid arrays")
        fwd = self.forward if matrix is None else matrix @ self.forward
        return replace(self, rgb=np.ascontiguousarray(rgb), grey=np.ascontiguousarray(grey), forward=fwd,
                       steps=self.steps + (step,), seconds=self.seconds + seconds)

    def record(self) -> dict:
        return {"version": VERSION, "algorithm_versions": dict(ALGORITHM_VERSIONS), "steps": list(self.steps), "seconds": self.seconds,
                "forward_matrix": self.forward.tolist(), "processed_size": list(self.size)}


# --- loading -------------------------------------------------------------------------------------------------------

def _sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def is_heif(head: bytes) -> bool:
    return len(head) >= 12 and head[4:8] == b"ftyp" and head[8:12] in HEIF_BRANDS


def load(path: str | Path) -> Image:
    """Validate and decode an image file; apply its EXIF orientation. Raises OCRError subclasses."""
    import cv2
    from easyocr.imgproc import loadImage
    from PIL import Image as PILImage, UnidentifiedImageError

    p = Path(path).expanduser()
    if not p.is_file():
        raise ImageNotFoundError(f"image not found: {p}")
    with open(p, "rb") as f:
        head = f.read(16)
    if is_heif(head):
        raise UnsupportedImageError(f"HEIC/HEIF is not supported: upload JPEG or PNG (the iOS app should encode "
                                    f"photos as JPEG before upload): {p}")
    try:
        with PILImage.open(p) as im:
            fmt, (w, h) = im.format, im.size
            orientation = im.getexif().get(0x0112)
            im.load()
    except UnidentifiedImageError as e:
        raise InvalidImageError(f"not a recognisable image: {p}") from e
    except (OSError, SyntaxError, ValueError) as e:
        raise InvalidImageError(f"image could not be decoded ({e}): {p}") from e
    if fmt not in SUPPORTED_FORMATS:
        raise UnsupportedImageError(f"format {fmt} is not supported (use {', '.join(SUPPORTED_FORMATS)}): {p}")
    try:
        rgb = loadImage(str(p))  # EasyOCR's own colour loader (scikit-image), RGB, never EXIF-rotated
    except Exception as e:  # noqa: BLE001 - any decoder failure is an invalid image
        raise InvalidImageError(f"colour decoding failed ({e}): {p}") from e
    grey = cv2.imread(str(p), cv2.IMREAD_GRAYSCALE | cv2.IMREAD_IGNORE_ORIENTATION)
    if grey is None:
        raise InvalidImageError(f"grey decoding failed: {p}")
    if rgb.dtype != np.uint8:
        raise UnsupportedImageError(f"{rgb.dtype} images are not supported (8-bit only): {p}")
    if rgb.shape[:2] != (h, w) or grey.shape != (h, w):
        raise InvalidImageError(f"decoders disagree on the image size ({rgb.shape}, {grey.shape}, {w}x{h}): {p}")
    info = {"path": str(p), "width": w, "height": h, "format": fmt, "sha256": _sha256(p),
            "exif_orientation": orientation}
    img = Image(rgb=np.ascontiguousarray(rgb), grey=grey, info=info)
    if orientation in (None, 1):
        return img
    t0 = time.perf_counter()
    op = getattr(PILImage.Transpose, _EXIF_PIL[orientation])
    rgb2 = np.asarray(PILImage.fromarray(rgb).transpose(op))
    grey2 = np.asarray(PILImage.fromarray(grey).transpose(op))
    return img._then(rgb2, grey2, {"op": "exif_orientation", "orientation": orientation},
                     exif_matrix(orientation, w, h), time.perf_counter() - t0)


# --- 1. CLAHE ------------------------------------------------------------------------------------------------------

CLAHE_DEFAULTS = {"clip_limit": 2.0, "tile_grid": 8}


def clahe(img: Image, clip_limit: float = 2.0, tile_grid: int = 8) -> Image:
    """Contrast Limited Adaptive Histogram Equalization on luminance (grey, and LAB L for colour)."""
    import cv2

    t0 = time.perf_counter()
    c = cv2.createCLAHE(clipLimit=clip_limit, tileGridSize=(tile_grid, tile_grid))
    lab = cv2.cvtColor(img.rgb, cv2.COLOR_RGB2LAB)
    lab[:, :, 0] = c.apply(lab[:, :, 0])
    rgb = cv2.cvtColor(lab, cv2.COLOR_LAB2RGB)
    grey = c.apply(img.grey)
    return img._then(rgb, grey, {"op": "clahe", "clip_limit": clip_limit, "tile_grid": tile_grid}, None,
                     time.perf_counter() - t0)


# --- 2. adaptive thresholding --------------------------------------------------------------------------------------

THRESHOLD_DEFAULTS = {"block_fraction": 0.025, "min_block": 15, "c": 10}


def block_size(w: int, h: int, fraction: float = 0.025, minimum: int = 15) -> int:
    """Odd neighbourhood size proportional to the image (a few character heights on a receipt)."""
    b = max(minimum, int(round(fraction * min(w, h))))
    return b if b % 2 else b + 1


def adaptive_threshold(img: Image, block_fraction: float = 0.025, min_block: int = 15, c: float = 10) -> Image:
    """Gaussian-weighted local threshold: pixel is ink if darker than its neighbourhood mean minus c."""
    import cv2

    t0 = time.perf_counter()
    b = block_size(*img.size, block_fraction, min_block)
    binary = cv2.adaptiveThreshold(img.grey, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, b, c)
    rgb = np.repeat(binary[:, :, None], 3, axis=2)
    return img._then(rgb, binary, {"op": "adaptive_threshold", "block": b, "c": c}, None, time.perf_counter() - t0)


# --- 3. deskew -----------------------------------------------------------------------------------------------------

DESKEW_DEFAULTS = {"max_angle": 10.0, "coarse_step": 0.5, "fine_step": 0.1, "min_angle": 0.5, "min_gain": 0.05,
                   "min_prominence": 1.5, "work_side": 1000, "min_ink": 0.005, "max_ink": 0.35}


def _ink_mask(grey: np.ndarray, work_side: int) -> np.ndarray:
    """Downscaled binary text mask (1 = ink) from a local threshold, robust to dark backgrounds."""
    import cv2

    s = min(1.0, work_side / max(grey.shape))
    g = cv2.resize(grey, (max(1, round(grey.shape[1] * s)), max(1, round(grey.shape[0] * s))),
                   interpolation=cv2.INTER_AREA) if s < 1 else grey
    b = block_size(g.shape[1], g.shape[0], 0.03, 15)
    m = cv2.adaptiveThreshold(g, 1, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, b, 15)
    return m


def profile_score(mask: np.ndarray, angle: float) -> float:
    """Sharpness of the horizontal projection after rotating by `angle` degrees: text rows aligned with
    the axis give alternating inked/empty rows, i.e. large differences between adjacent rows' ink density.

    Density (ink / image pixels in the row), not the raw row sum: rotating inside a fixed frame leaves empty
    corner triangles whose changing row lengths would otherwise create ramps that score highly at small
    non-zero angles even without any text. Rows less than half covered by the image are ignored. The score is
    scaled by the frame width so that it is comparable to a row-sum profile."""
    import cv2

    h, w = mask.shape
    M = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    r = cv2.warpAffine(mask, M, (w, h), flags=cv2.INTER_NEAREST, borderValue=0)
    v = cv2.warpAffine(np.ones_like(mask), M, (w, h), flags=cv2.INTER_NEAREST, borderValue=0)
    ink, valid = r.sum(axis=1, dtype=np.float64), v.sum(axis=1, dtype=np.float64)
    keep = valid >= 0.5 * w
    if keep.sum() < 3:
        return 0.0
    density = ink[keep] / valid[keep]
    return float(np.sum(np.diff(density) ** 2) * w * w)


def estimate_skew(grey: np.ndarray, max_angle=10.0, coarse_step=0.5, fine_step=0.1, min_angle=0.5, min_gain=0.05,
                  min_prominence=1.5, work_side=1000, min_ink=0.005, max_ink=0.35) -> dict:
    """Projection-profile skew estimate with safeguards. Returns {'angle', 'apply', 'reason', ...}."""
    mask = _ink_mask(grey, work_side)
    ink = float(mask.mean())
    out = {"ink_fraction": ink, "angle": 0.0, "apply": False}
    if not min_ink <= ink <= max_ink:
        return {**out, "reason": f"ink fraction {ink:.3f} outside [{min_ink}, {max_ink}]: no reliable text rows"}
    coarse = np.arange(-max_angle, max_angle + 1e-9, coarse_step)
    scores = {round(float(a), 3): profile_score(mask, float(a)) for a in coarse}
    best = max(scores, key=scores.get)
    # prominence: text rows give one sharp peak; unstructured ink only random +/-20-30% fluctuations
    # (pure noise: 1.14-1.32 over 5 seeds; real receipts on the dev subset: 1.9-38; synthetic pages: >= 35)
    med = float(np.median(list(scores.values())))
    prominence = scores[best] / med if med > 0 else float("inf")
    fine = np.arange(best - coarse_step, best + coarse_step + 1e-9, fine_step)
    for a in fine:
        a = round(float(a), 3)
        if abs(a) <= max_angle and a not in scores:
            scores[a] = profile_score(mask, a)
    best = max(scores, key=scores.get)
    s0 = scores.get(0.0) or profile_score(mask, 0.0)
    gain = scores[best] / s0 - 1 if s0 > 0 else float("inf")
    out.update(angle=best, gain=gain, prominence=prominence)
    if prominence < min_prominence:
        return {**out, "reason": f"peak prominence {prominence:.2f} < {min_prominence}: no dominant text-line angle"}
    if abs(best) >= max_angle - coarse_step:
        return {**out, "reason": f"optimum {best:+.1f} at the search limit: unreliable (or rotated > {max_angle} deg)"}
    if abs(best) < min_angle:
        return {**out, "reason": f"|angle| {abs(best):.2f} < {min_angle}: rotation unnecessary"}
    if gain < min_gain:
        return {**out, "reason": f"profile gain {gain:.3f} < {min_gain}: no clear text-line alignment"}
    # ambiguity: a clearly different angle (>= 2 deg away) scoring almost as well
    rivals = [a for a, s in scores.items() if abs(a - best) >= 2 and s >= scores[best] * 0.98]
    if rivals:
        return {**out, "reason": f"ambiguous: angles {sorted(rivals)[:3]} score within 2% of {best:+.1f}"}
    return {**out, "apply": True, "reason": "ok"}


def rotation(w: int, h: int, angle: float) -> tuple[np.ndarray, int, int]:
    """3x3 matrix rotating a w x h image by `angle` degrees (counter-clockwise, OpenCV convention) about its
    centre onto an expanded canvas so that nothing is cropped; also the new width and height."""
    import cv2

    M = cv2.getRotationMatrix2D(((w - 1) / 2, (h - 1) / 2), angle, 1.0)
    cos, sin = abs(M[0, 0]), abs(M[0, 1])
    nw, nh = int(np.ceil(w * cos + h * sin)), int(np.ceil(w * sin + h * cos))
    M[0, 2] += (nw - 1) / 2 - (w - 1) / 2
    M[1, 2] += (nh - 1) / 2 - (h - 1) / 2
    return np.vstack([M, [0, 0, 1]]), nw, nh


def deskew(img: Image, **params) -> Image:
    """Estimate skew from text rows and rotate both arrays to level them, only if the estimate is trusted."""
    import cv2

    p = {**DESKEW_DEFAULTS, **params}
    t0 = time.perf_counter()
    est = estimate_skew(img.grey, **p)
    step = {"op": "deskew", **{k: v for k, v in est.items()}}
    if not est["apply"]:
        return img._then(img.rgb, img.grey, step, None, time.perf_counter() - t0)
    w, h = img.size
    M, nw, nh = rotation(w, h, est["angle"])
    rgb = cv2.warpAffine(img.rgb, M[:2], (nw, nh), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    grey = cv2.warpAffine(img.grey, M[:2], (nw, nh), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    return img._then(rgb, grey, step, M, time.perf_counter() - t0)


METHODS = {"none": lambda img, **k: img, "clahe": clahe, "adaptive_threshold": adaptive_threshold, "deskew": deskew}
DEFAULTS = {"none": {}, "clahe": CLAHE_DEFAULTS, "adaptive_threshold": THRESHOLD_DEFAULTS, "deskew": DESKEW_DEFAULTS}


def run(path, method: str = "none", params: dict | None = None) -> Image:
    if method not in METHODS:
        raise ValueError(f"unknown preprocessing method {method!r}; known: {sorted(METHODS)}")
    img = load(path)
    return METHODS[method](img, **{**DEFAULTS[method], **(params or {})})
