"""Our own grocery receipts and expiration-label photos: finalise hand-written records.

Workflow (see annotations/LABELING.md):
  1. Put photos in data/receipts/self/images/ or data/packaging/self/images/.
  2. Copy a template from annotations/templates/ to annotations/<kind>/self/<id>.json
     and fill it in by hand.
  3. Run `python -m ocr.dataprep self`. For every record this
       * fills image.sha256 / width / height / format / dhash from the photo,
       * assigns dev/test per group_id and freezes it in splits.json,
       * validates the record and writes a manifest.
     Existing split assignments are never changed, so adding photos later
     cannot move anything between dev and test.
"""

from __future__ import annotations

from pathlib import Path

from . import dedup
from .common import ANN_DIR, OCR_DIR, image_facts, read_json, rel, sha256_bytes, stable_order, write_json
from .pipeline import manifest_entry
from .schema import SCHEMA_VERSION, validate_record

TEST_FRACTION = 0.4
KINDS = {"receipts": ("receipt", "grocery"), "packaging": ("packaging", "packaging")}
NON_RECORD_FILES = {"manifest.json", "splits.json"}


def record_paths(kind_dir: str) -> list[Path]:
    d = ANN_DIR / kind_dir / "self"
    return sorted(p for p in d.glob("*.json") if p.name not in NON_RECORD_FILES) if d.exists() else []


def assign_new_groups(frozen: dict[str, str], groups: list[str]) -> dict[str, str]:
    """Keep frozen assignments; add new groups in a fixed order, keeping test near TEST_FRACTION."""
    out = dict(frozen)
    for g in stable_order(sorted(set(groups) - set(frozen)), "self:split"):
        n_test = sum(v == "test" for v in out.values())
        out[g] = "test" if n_test < round(TEST_FRACTION * (len(out) + 1)) else "dev"
    return out


def finalize(kind_dir: str, log=print) -> dict:
    kind, track = KINDS[kind_dir]
    ann_dir = ANN_DIR / kind_dir / "self"
    paths = record_paths(kind_dir)
    splits_path = ann_dir / "splits.json"
    frozen = read_json(splits_path)["groups"] if splits_path.exists() else {}
    problems: list[str] = []
    records = []
    for p in paths:
        rec = read_json(p)
        errs = validate_record(rec, allow_unfinalized=True)
        if rec.get("id") != p.stem:
            errs.append(f"id {rec.get('id')!r} must equal the file name {p.stem!r}")
        if rec.get("kind") != kind or rec.get("track") != track:
            errs.append(f"kind/track must be {kind!r}/{track!r} in {kind_dir}/self")
        img_path = OCR_DIR / str((rec.get("image") or {}).get("file", ""))
        if not img_path.is_file():
            errs.append(f"image.file {rel(img_path) if img_path.is_relative_to(OCR_DIR) else img_path} not found")
        if errs:
            problems += [f"{p.name}: {x}" for x in errs]
            continue
        data = img_path.read_bytes()
        f = image_facts(data)
        rec["image"].update({"sha256": sha256_bytes(data), "width": f["width"], "height": f["height"],
                             "format": f["format"], "exif_orientation": f["exif_orientation"], "dhash": f["dhash"]})
        if f["exif_orientation"] not in (None, 1):
            rec.setdefault("flags", [])
            if "exif_rotated" not in rec["flags"]:
                rec["flags"].append("exif_rotated")
        records.append((p, rec))
    if problems:
        raise ValueError("fix these records first:\n  " + "\n  ".join(problems))

    # photos that look like the same receipt/product must share a group_id
    recs = [r for _, r in records]
    for pair in dedup.duplicate_pairs(recs):
        ga = next(r["group_id"] for r in recs if r["id"] == pair["a"])
        gb = next(r["group_id"] for r in recs if r["id"] == pair["b"])
        if ga != gb:
            problems.append(f"{pair['a']} and {pair['b']} look like the same {kind} ({', '.join(pair['reasons'])}) "
                            f"but have different group_id ({ga} vs {gb}); give them the same group_id")
    if problems:
        raise ValueError("\n  ".join(["duplicate check failed:"] + problems))

    splits = assign_new_groups(frozen, [r["group_id"] for r in recs])
    entries = []
    for p, rec in records:
        if rec.get("split") not in (None, splits[rec["group_id"]]):
            raise ValueError(f"{p.name}: split {rec['split']!r} contradicts frozen splits.json "
                             f"({rec['group_id']} -> {splits[rec['group_id']]}); do not edit splits by hand")
        rec["split"] = splits[rec["group_id"]]
        errs = validate_record(rec)
        if errs:
            raise ValueError(f"{p.name}: " + "; ".join(errs))
        write_json(p, rec)
        entries.append(manifest_entry(rec, p))
    if records or frozen:
        write_json(splits_path, {"note": "Frozen group -> split assignment. Generated; never edit by hand.",
                                 "test_fraction": TEST_FRACTION, "groups": dict(sorted(splits.items()))})
        write_json(ann_dir / "manifest.json", {
            "dataset": "self", "schema_version": SCHEMA_VERSION, "track": track,
            "source": {"name": "Remmi team collection", "license": "team-internal (not redistributed)"},
            "selection": {"method": "all finalised records; split by group_id via selfcollected.assign_new_groups",
                          "test_fraction": TEST_FRACTION},
            "samples": sorted(entries, key=lambda e: e["id"]),
        })
    log(f"[self/{kind_dir}] {len(entries)} records, {len(splits)} groups "
        f"(dev={sum(e['split'] == 'dev' for e in entries)}, test={sum(e['split'] == 'test' for e in entries)})")
    return {"records": len(entries), "groups": len(splits)}
