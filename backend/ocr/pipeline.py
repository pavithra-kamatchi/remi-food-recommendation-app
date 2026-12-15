"""The selected receipt pipeline, end to end, for one image file:

    image input (validation, HEIC refusal, EXIF orientation)        ocr/preprocess.py  load
 -> EasyOCR, min_size=5, mag_ratio=1.5                              ocr/ocr_engine.py  predict_arrays
 -> targeted merged-column recovery (two-pass stage A)              ocr/two_pass.py    refine
 -> physical rows and reading order (adaptive)                      ocr/rows.py        reconstruct
 -> purchased items, quantities, prices, metadata (contextual)      ocr/parsing        parse

Optional global preprocessing (CLAHE / threshold / deskew) and short-token re-reading (stage B) are not used:
they were evaluated and not adopted (docs/preprocessing.md, docs/two_pass.md). Coordinates in every output are
those of the EXIF-oriented image.
"""

from __future__ import annotations

import time
from pathlib import Path

SELECTED_READTEXT = {"min_size": 5, "mag_ratio": 1.5}   # docs/detection_experiments.md
TWO_PASS = {"stages": ("A",)}                            # docs/two_pass.md


def run(path: str | Path, engine=None, *, parser: str = "contextual", device: str = "cpu") -> dict:
    """Run the whole pipeline on one receipt photo. Returns the image (EXIF-oriented arrays), the OCR prediction,
    the row layout and the parse result. Raises ocr.ocr_engine.OCRError subclasses for unusable images."""
    from ocr import preprocess, rows, two_pass
    from ocr.ocr_engine import OCREngine
    from ocr.parsing import parse, parse_baseline

    t0 = time.perf_counter()
    img = preprocess.load(path)
    engine = engine or OCREngine(device)
    w, h = img.size
    info = {"id": Path(path).stem, "path": str(path), "width": w, "height": h, "format": img.info["format"],
            "sha256": img.info["sha256"], "exif_orientation": img.info["exif_orientation"],
            "stored_size": [img.info["width"], img.info["height"]]}
    first = engine.predict_arrays(img.rgb, img.grey, info, readtext_params=SELECTED_READTEXT).to_dict()
    pred = two_pass.refine(engine, img, first, SELECTED_READTEXT, TWO_PASS)
    pred["preprocess"] = img.record()
    layout = rows.reconstruct(pred)
    result = (parse if parser == "contextual" else parse_baseline)(layout)
    return {"image": img, "prediction": pred, "rows": layout, "parse": result,
            "seconds": {"total": time.perf_counter() - t0, "ocr": first["timing"]["inference_seconds"],
                        "second_pass": pred["timing"]["second_pass_total_seconds"], "rows": layout["seconds"],
                        "parse": result["seconds"]}}
