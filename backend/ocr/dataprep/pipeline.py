"""Shared steps for preparing a dataset: store images, build records, freeze manifests.

Manifests (annotations/<kind>/<dataset>/manifest.json) are the frozen
definition of a subset: which source rows, which split, which group, and the
sha256 of every image. They contain no image content or transcriptions, so
they are committed. Re-running a preparation script reuses the manifest's
selection and fails loudly if a fetched image no longer matches its hash.
Pass --reselect to rebuild a selection from scratch (only before any parsing
work has looked at the test samples).
"""

from __future__ import annotations

from pathlib import Path

from .common import ANN_DIR, DATA_DIR, EXT_FOR_FORMAT, image_facts, read_json, rel, sha256_bytes, write_json
from .schema import SCHEMA_VERSION, validate_record


def dataset_dirs(kind_dir: str, dataset: str) -> tuple[Path, Path]:
    """(image dir, annotation dir), e.g. data/receipts/sroie/images, annotations/receipts/sroie."""
    return DATA_DIR / kind_dir / dataset / "images", ANN_DIR / kind_dir / dataset


def manifest_path(kind_dir: str, dataset: str) -> Path:
    return ANN_DIR / kind_dir / dataset / "manifest.json"


def load_manifest(kind_dir: str, dataset: str) -> dict | None:
    p = manifest_path(kind_dir, dataset)
    return read_json(p) if p.exists() else None


def store_image(data: bytes, image_dir: Path, sample_id: str) -> dict:
    """Write the original bytes unchanged; name the file by its real format."""
    facts = image_facts(data)
    ext = EXT_FOR_FORMAT.get(facts["format"], (facts["format"] or "bin").lower())
    path = image_dir / f"{sample_id}.{ext}"
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists() or path.read_bytes() != data:
        path.write_bytes(data)
    return {
        "file": rel(path),
        "sha256": sha256_bytes(data),
        "width": facts["width"],
        "height": facts["height"],
        "format": facts["format"],
        "exif_orientation": facts["exif_orientation"],
        "dhash": facts["dhash"],
    }


def base_record(*, sample_id, kind, track, split, group_id, source, image, layers, original, flags=(), meta=None) -> dict:
    rec = {
        "schema_version": SCHEMA_VERSION,
        "id": sample_id,
        "kind": kind,
        "track": track,
        "split": split,
        "group_id": group_id,
        "source": source,
        "image": image,
        "flags": sorted(set(flags)),
        "layers": layers,
        "original": original,
    }
    if meta:
        rec["meta"] = meta
    return rec


def write_record(rec: dict, ann_dir: Path) -> Path:
    errs = validate_record(rec)
    if errs:
        raise ValueError(f"{rec.get('id')}: invalid record:\n  " + "\n  ".join(errs))
    p = ann_dir / f"{rec['id']}.json"
    write_json(p, rec)
    return p


def manifest_entry(rec: dict, ann_path: Path) -> dict:
    s = rec["source"]
    return {
        "id": rec["id"],
        "split": rec["split"],
        "group_id": rec["group_id"],
        "original_split": s.get("original_split"),
        "original_index": s.get("original_index"),
        "original_id": s.get("original_id"),
        "image_file": rec["image"]["file"],
        "image_sha256": rec["image"]["sha256"],
        "image_dhash": rec["image"]["dhash"],
        "annotation_file": rel(ann_path),
        "layers": sorted(k for k, v in rec["layers"].items() if v is not None),
        "flags": rec["flags"],
    }


def remove_stale(ann_dir: Path, image_dir: Path, keep_ids: set[str]) -> list[str]:
    """Delete generated files of samples no longer selected (only our own <id>.* files)."""
    removed = []
    for d, pattern in ((ann_dir, "*.json"), (image_dir, "*")):
        if not d.exists():
            continue
        for p in d.glob(pattern):
            if p.name in ("manifest.json", "splits.json", ".gitkeep", "README.md"):
                continue
            if p.stem not in keep_ids:
                p.unlink()
                removed.append(rel(p))
    return removed


def check_frozen(entry: dict, image: dict) -> None:
    if entry["image_sha256"] != image["sha256"]:
        raise RuntimeError(
            f"{entry['id']}: fetched image sha256 {image['sha256'][:12]}... does not match the frozen "
            f"manifest ({entry['image_sha256'][:12]}...). The source changed; investigate before re-selecting."
        )
