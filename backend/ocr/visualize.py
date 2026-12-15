"""Draw saved OCR predictions (and optionally ground truth) on a copy of the receipt image.

Colours (a visual convention only; EasyOCR confidences are NOT calibrated probabilities):
    green  confidence >= 0.8
    amber  0.5 <= confidence < 0.8
    red    confidence < 0.5
Ground-truth regions, when shown, are drawn as thin blue boxes; the predicted
text and confidence are written next to each predicted polygon. By default the
view is cropped to the area containing regions (SROIE receipts are small on
large A4 scans); --full shows the whole image.

The original image is only read; the overlay is written to a new file
(default: results/visualizations/<image id>.jpg, git-ignored).

    python -m ocr.visualize results/ocr_baseline/cpu/sroie-train-0058.json            # GT found automatically
    python -m ocr.visualize PRED.json --no-ground-truth --out /tmp/x.jpg
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

GREEN, AMBER, RED = (0, 170, 60), (240, 160, 0), (220, 30, 30)
GT_BLUE = (30, 90, 255)
HIGH, LOW = 0.8, 0.5
MAX_SIDE = 2400  # overlays are downscaled to this for viewing; coordinates are scaled accordingly


def confidence_color(conf: float) -> tuple[int, int, int]:
    return GREEN if conf >= HIGH else AMBER if conf >= LOW else RED


def find_annotation(prediction: dict) -> dict | None:
    """The annotation record whose image hash equals the prediction's (None if there is none)."""
    from ocr.dataprep.common import ANN_DIR, OCR_DIR

    sha = prediction["image"].get("sha256")
    for m in sorted(ANN_DIR.glob("*/*/manifest.json")):
        for s in json.loads(m.read_text()).get("samples", []):
            if s.get("image_sha256") == sha:
                p = OCR_DIR / s["annotation_file"]
                return json.loads(p.read_text()) if p.exists() else None
    return None


def _content_box(prediction: dict, ground_truth: dict | None, w: int, h: int, margin: float = 0.04):
    pts = [p for d in prediction["detections"] for p in d["polygon"]]
    if ground_truth is not None:
        pts += [p for g in ((ground_truth.get("layers") or {}).get("segments") or {}).get("data", [])
                for p in g["polygon"]]
    if not pts:
        return 0, 0, w, h
    m = margin * max(w, h)
    x0, y0 = max(0, min(p[0] for p in pts) - m), max(0, min(p[1] for p in pts) - m)
    x1, y1 = min(w, max(p[0] for p in pts) + m), min(h, max(p[1] for p in pts) + m)
    return int(x0), int(y0), int(x1 + 0.999), int(y1 + 0.999)


def render(prediction: dict, ground_truth: dict | None = None, *, show_text: bool = True,
           max_side: int = MAX_SIDE, crop: bool = True, box: tuple[int, int, int, int] | None = None,
           image: Image.Image | None = None) -> Image.Image:
    """crop: show only the area containing regions (plus a margin); drawing coordinates are shifted.
    box: an explicit (x0, y0, x1, y1) crop instead, e.g. the same frame for several predictions.
    image: draw on this in-memory image instead of the file (its size must match the prediction's)."""
    src = Path(prediction["image"]["path"])
    if image is not None:  # an in-memory image (e.g. a preprocessed one) whose coordinates the polygons use
        im = image.convert("RGB")
    else:
        with Image.open(src) as im:
            im = im.convert("RGB")  # new image object: the file on disk is never touched
    if (im.width, im.height) != (prediction["image"]["width"], prediction["image"]["height"]):
        raise ValueError(f"{src}: image size differs from the prediction's recorded size")
    ox = oy = 0
    if box is not None:
        ox, oy, x1, y1 = max(0, int(box[0])), max(0, int(box[1])), min(im.width, int(box[2])), min(im.height, int(box[3]))
        im = im.crop((ox, oy, x1, y1))
    elif crop:
        ox, oy, x1, y1 = _content_box(prediction, ground_truth, im.width, im.height)
        im = im.crop((ox, oy, x1, y1))
    scale = min(1.0, max_side / max(im.size))
    if scale < 1.0:
        im = im.resize((round(im.width * scale), round(im.height * scale)), Image.Resampling.LANCZOS)
    s = lambda pts: [((x - ox) * scale, (y - oy) * scale) for x, y in pts]  # noqa: E731
    lw = max(1, round(max(im.size) / 600))
    font = ImageFont.load_default(size=max(10, round(max(im.size) / 90)))
    overlay = Image.new("RGBA", im.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)

    if ground_truth is not None:
        seg = (ground_truth.get("layers") or {}).get("segments")
        for g in (seg or {}).get("data", []):
            d.polygon(s(g["polygon"]), outline=GT_BLUE + (255,), width=max(1, lw // 2))
    for det in prediction["detections"]:
        col = confidence_color(det["confidence"])
        pts = s(det["polygon"])
        d.polygon(pts, outline=col + (255,), width=lw)
        if show_text:
            label = f"{det['text']} ({det['confidence']:.2f})"
            x = min(p[0] for p in pts)
            y = min(p[1] for p in pts)
            tb = d.textbbox((x, y), label, font=font, anchor="lb")
            d.rectangle(tb, fill=(255, 255, 255, 210))
            d.text((x, y), label, fill=col + (255,), font=font, anchor="lb")

    # legend
    items = [("conf >= 0.8", GREEN), ("0.5 - 0.8", AMBER), ("< 0.5", RED)]
    if ground_truth is not None:
        items.append(("ground truth", GT_BLUE))
    y = 8
    for text, col in items:
        tb = d.textbbox((8, y), "  " + text, font=font)
        d.rectangle((4, y - 2, tb[2] + 6, tb[3] + 2), fill=(255, 255, 255, 230))
        d.rectangle((8, y + 2, 8 + (tb[3] - tb[1]), tb[3] - 2), fill=col + (255,))
        d.text((8 + (tb[3] - tb[1]) + 4, y), text, fill=(0, 0, 0, 255), font=font)
        y = tb[3] + 6
    return Image.alpha_composite(im.convert("RGBA"), overlay).convert("RGB")


def visualize_file(prediction_path: str | Path, out: str | Path | None = None, *, ground_truth: bool = True,
                   show_text: bool = True, crop: bool = True) -> Path:
    from ocr.dataprep.common import OCR_DIR

    pred = json.loads(Path(prediction_path).read_text())
    gt = find_annotation(pred) if ground_truth else None
    img = render(pred, gt, show_text=show_text, crop=crop)
    out = Path(out) if out else OCR_DIR / "results" / "visualizations" / f"{pred['image']['id']}.jpg"
    if out.resolve() == Path(pred["image"]["path"]).resolve():
        raise ValueError("refusing to overwrite the original image")
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out, quality=90)
    return out


def main(argv: list[str] | None = None) -> int:
    import argparse

    ap = argparse.ArgumentParser(prog="python -m ocr.visualize", description=__doc__.split("\n\n")[0])
    ap.add_argument("predictions", nargs="+", help="saved OCR result JSON file(s)")
    ap.add_argument("--out", help="output image path (only with a single input)")
    ap.add_argument("--no-ground-truth", action="store_true", help="do not draw annotation boxes")
    ap.add_argument("--no-text", action="store_true", help="draw polygons only")
    ap.add_argument("--full", action="store_true", help="show the whole image instead of cropping to the text")
    a = ap.parse_args(argv)
    if a.out and len(a.predictions) > 1:
        ap.error("--out needs exactly one prediction file")
    status = 0
    for p in a.predictions:
        try:
            out = visualize_file(p, a.out, ground_truth=not a.no_ground_truth, show_text=not a.no_text,
                                 crop=not a.full)
            print(f"{p} -> {out}")
        except (OSError, ValueError, KeyError, json.JSONDecodeError) as e:
            print(f"error: {p}: {e}", file=sys.stderr)
            status = 1
    return status


if __name__ == "__main__":
    sys.exit(main())
