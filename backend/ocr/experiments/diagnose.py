"""Why do whole columns become one box? A detector-only diagnostic on CRAFT's score maps.

CRAFT outputs two maps: a character (region) score and an affinity (link) score. EasyOCR's
craft_utils.getDetBoxes_core thresholds the region map at low_text and the link map at
link_threshold, takes the union, and makes one box per 4-connected component. A column merge
is therefore a component that connects vertically adjacent lines, and the bridge is either
  * in the LINK map  -> a stricter link_threshold (or none: link_threshold >= 1) removes it, or
  * in the REGION map -> only a higher low_text (or a sharper/larger input) can remove it.
Box grouping (width_ths, height_ths, ycenter_ths) runs AFTER this and only joins boxes
horizontally within a line; it cannot split a component.

Method: one CRAFT forward pass per image and magnification with EasyOCR's own resize,
normalization and network (the shared reader's detector), then EasyOCR's own getDetBoxes_core
at several thresholds on the SAME maps. Boxes are scaled back to image pixels exactly as
EasyOCR does, and column merges are counted with measures.multi_line. Grouping, margins and
min_size are not applied: this counts detector components, not final boxes, and does not run
the recognizer. It explains mechanisms; it is not used to score configurations.
"""

from __future__ import annotations

import json

import numpy as np

from ocr.dataprep.common import OCR_DIR

from .measures import multi_line

THRESHOLDS = [  # (low_text, link_threshold); text_threshold stays 0.7 (EasyOCR default)
    (0.4, 0.4), (0.4, 0.6), (0.4, 0.8), (0.4, 0.99),
    (0.5, 0.4), (0.6, 0.4), (0.5, 0.6),
]


def craft_maps(detector, image_path: str, mag_ratio: float = 1.0, canvas_size: int = 2560, device: str = "cpu"):
    import cv2
    import torch
    from easyocr.imgproc import normalizeMeanVariance, resize_aspect_ratio
    from easyocr.utils import reformat_input

    img, _ = reformat_input(image_path)  # same loader as readtext
    resized, ratio, _ = resize_aspect_ratio(img, canvas_size, interpolation=cv2.INTER_LINEAR, mag_ratio=mag_ratio)
    x = torch.from_numpy(np.array([np.transpose(normalizeMeanVariance(resized), (2, 0, 1))])).to(device)
    with torch.no_grad():
        y, _ = detector(x)
    out = y[0]
    return out[:, :, 0].cpu().numpy(), out[:, :, 1].cpu().numpy(), 1 / ratio


def components(score_text, score_link, inv_ratio, low_text, link_threshold, text_threshold=0.7):
    from easyocr.craft_utils import adjustResultCoordinates, getDetBoxes_core

    boxes, _, _ = getDetBoxes_core(score_text, score_link, text_threshold, link_threshold, low_text)
    boxes = adjustResultCoordinates(boxes, inv_ratio, inv_ratio)  # ratio_net=2 as in EasyOCR
    return [{"index": i, "polygon": [[float(x), float(y)] for x, y in b], "text": "", "confidence": 0.0}
            for i, b in enumerate(boxes)]


def run(detector, samples: list[dict], mags=(1.0, 1.5), device: str = "cpu") -> dict:
    out = {}
    for s in samples:
        rec = json.loads((OCR_DIR / s["annotation_file"]).read_text())
        segs = rec["layers"]["segments"]["data"]
        rows = []
        for mag in mags:
            st, sl, inv = craft_maps(detector, str(OCR_DIR / s["image_file"]), mag_ratio=mag, device=device)
            for lt, lk in THRESHOLDS:
                comps = components(st, sl, inv, lt, lk)
                ml = multi_line({"detections": comps}, segs)
                rows.append({"mag_ratio": mag, "low_text": lt, "link_threshold": lk, "components": len(comps),
                             "column_merges": ml["tall_detections"], "lines_in_column_merges": ml["gt_lines_in_tall"]})
        out[s["id"]] = rows
    return out


def markdown(diag: dict) -> str:
    L = ["| Image | mag_ratio | low_text | link_threshold | CRAFT components | column merges | GT lines inside |",
         "| --- | --- | --- | --- | --- | --- | --- |"]
    for i, rows in diag.items():
        for r in rows:
            L.append(f"| {i} | {r['mag_ratio']} | {r['low_text']} | {r['link_threshold']} | {r['components']} | "
                     f"{r['column_merges']} | {r['lines_in_column_merges']} |")
    return "\n".join(L) + "\n"
