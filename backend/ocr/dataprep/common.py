"""Shared helpers: paths, hashing, image facts, geometry, deterministic ordering."""

from __future__ import annotations

import hashlib
import io
import json
import math
from pathlib import Path

from PIL import Image

OCR_DIR = Path(__file__).resolve().parents[1]  # backend/ocr
DATA_DIR = OCR_DIR / "data"
ANN_DIR = OCR_DIR / "annotations"

# Fixed seed for every sampling decision. Changing it changes which samples are
# chosen, so it is part of the dataset definition: do not change it casually.
SELECTION_SEED = "remmi-ocr-dataprep-v1"


def rel(path: Path) -> str:
    """Path relative to backend/ocr, with forward slashes (stored in JSON)."""
    return path.resolve().relative_to(OCR_DIR).as_posix()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def stable_order(keys, salt: str) -> list:
    """Sort keys by sha256(seed:salt:key): a deterministic, version-independent shuffle."""
    return sorted(keys, key=lambda k: hashlib.sha256(f"{SELECTION_SEED}:{salt}:{k}".encode()).hexdigest())


def image_facts(data: bytes) -> dict:
    """Facts about the stored image bytes, without modifying them.

    width/height are the stored pixel dimensions (EXIF orientation NOT applied),
    which is the coordinate frame all source annotations checked so far use.
    """
    with Image.open(io.BytesIO(data)) as im:
        exif_orientation = None
        try:
            exif_orientation = im.getexif().get(0x0112)
        except Exception:  # malformed EXIF: record nothing rather than guess
            pass
        return {
            "format": im.format,
            "width": im.width,
            "height": im.height,
            "mode": im.mode,
            "exif_orientation": exif_orientation,
            "dhash": dhash(im),
        }


def dhash(im: Image.Image, size: int = 16) -> str:
    """256-bit (16x16) difference hash, for spotting re-encoded or resized copies.

    8x8 was too coarse: different SROIE scans (long white receipts on A4) collided
    at distance 2-3 of 64 bits. At 16x16 those pairs are 23-24 bits apart while a
    re-encoded copy stays at 0.
    """
    g = im.convert("L").resize((size + 1, size), Image.Resampling.LANCZOS)
    px = g.tobytes()  # one byte per pixel in "L" mode, row-major
    bits = 0
    for y in range(size):
        for x in range(size):
            bits = (bits << 1) | (px[y * (size + 1) + x] > px[y * (size + 1) + x + 1])
    return f"{bits:0{size * size // 4}x}"


def hamming_hex(a: str, b: str) -> int | None:
    """Bit distance between two hex hashes; None if they have different sizes (not comparable)."""
    if len(a) != len(b):
        return None
    return bin(int(a, 16) ^ int(b, 16)).count("1")


EXT_FOR_FORMAT = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp", "MPO": "jpg"}


def xyxy_to_polygon(x0, y0, x1, y1) -> list[list[float]]:
    """Axis-aligned box to a 4-point polygon, clockwise from top-left."""
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def rotated_rect_to_polygon(xtl, ytl, xbr, ybr, rotation_deg: float) -> list[list[float]]:
    """CVAT rectangle + rotation to a 4-point polygon (clockwise from the box's own top-left).

    CVAT rotates boxes about their centre by `rotation` degrees, clockwise on
    screen (image y axis points down). Rounded to 2 decimals like the source.
    """
    cx, cy = (xtl + xbr) / 2, (ytl + ybr) / 2
    t = math.radians(rotation_deg)
    c, s = math.cos(t), math.sin(t)
    pts = []
    for x, y in xyxy_to_polygon(xtl, ytl, xbr, ybr):
        dx, dy = x - cx, y - cy
        pts.append([round(cx + dx * c - dy * s, 2), round(cy + dx * s + dy * c, 2)])
    return pts


def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))
