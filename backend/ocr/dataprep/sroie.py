"""SROIE (ICDAR 2019), Hugging Face copy jsdnrs/ICDAR2019-SROIE.

Source row: image, key, image_size{width,height}, entities{company,date,address,total},
words[] (text regions), bboxes[] ([x0, y0, x1, y1] pixels, one per word entry).

Mapping:
  segments  one per words/bboxes entry, granularity "region" (a region may hold
            several words), coverage complete (the card: boxes and transcripts
            for all text regions). Text is upper-cased in the source.
  text      derived: segment texts joined by newlines in source order.
  fields    company->store_name, date, address, total (verbatim strings).
  rows, items  not annotated in SROIE -> null.
"""

from __future__ import annotations

from .common import xyxy_to_polygon
from .hf_benchmark import BenchmarkSpec

FIELD_MAP = {"company": "store_name", "date": "date", "address": "address", "total": "total"}


def convert(row: dict, *, image: dict) -> tuple[dict, list[str]]:
    words, boxes = row.get("words") or [], row.get("bboxes") or []
    flags: list[str] = []
    if len(words) != len(boxes):
        raise ValueError(f"SROIE {row.get('key')}: {len(words)} words but {len(boxes)} boxes")
    segments = [
        {"id": f"s{i}", "polygon": xyxy_to_polygon(*b), "text": w}
        for i, (w, b) in enumerate(zip(words, boxes))
    ]
    ents = row.get("entities") or {}
    fields = [
        {"key": FIELD_MAP[k], "source_key": k, "text": ents[k]}
        for k in ("company", "date", "address", "total")
        if ents.get(k) is not None
    ]
    size = row.get("image_size") or {}
    if (size.get("width"), size.get("height")) != (image["width"], image["height"]):
        flags.append("annotation_size_mismatch")
    layers = {
        "text": {
            "coverage": "complete",
            "value": "\n".join(words),
            "derived_from": "segments, source order (not guaranteed to be reading order)",
        },
        "segments": {"coverage": "complete", "granularity": "region", "data": segments},
        "rows": None,
        "items": None,
        "fields": {"coverage": "complete", "keys_annotated": list(FIELD_MAP.values()), "data": fields},
    }
    original = {k: row.get(k) for k in ("key", "image_size", "entities", "words", "bboxes")}
    original["image_path"] = (row.get("image") or {}).get("path")
    return {"layers": layers, "original": original}, flags


SPEC = BenchmarkSpec(
    name="sroie",
    repo="jsdnrs/ICDAR2019-SROIE",
    revision="bffe40c26759f3376ec2b3ae9031dbba54cd587c",
    license="CC-BY-4.0",
    license_url="https://creativecommons.org/licenses/by/4.0/",
    attribution=(
        "ICDAR 2019 Robust Reading Challenge on Scanned Receipts OCR and Information Extraction (SROIE), "
        "Huang et al., https://rrc.cvc.uab.es/?ch=13; Hugging Face edition with additions and corrections by "
        "jsdnrs (https://github.com/jsdnrs/ICDAR2019-SROIE). Changes here: format conversion only."
    ),
    files={"train": "data/train-00000-of-00001.parquet", "test": "data/test-00000-of-00001.parquet"},
    split_map={"train": "dev", "test": "test"},
    per_split={"train": 15, "test": 15},
    image_column="image",
    convert=convert,
    original_id=lambda row, split, index: row["key"],
    notes=[
        "Malaysian receipts, 2016-2018, English, prices in RM. Not grocery-specific.",
        "Dataset card says 347 test images; the parquet holds 361 test rows (the HF edition adds 14 receipts "
        "missing from the original Task 3 test annotations).",
        "Source boxes are axis-aligned [x0,y0,x1,y1]; the original 4-point boxes were reduced to this by the HF editor.",
        "Some personal fields were blurred by the original authors, but names still appear in transcriptions: "
        "annotations stay out of Git.",
    ],
)
