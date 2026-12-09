"""Integrity checks over everything prepared under annotations/ and data/.

Errors (verification fails):
  * a record does not match the schema, or its image is missing / has another sha256
  * duplicate record ids
  * a manifest and the records disagree (missing, extra, or changed split/group/hash)
  * a group_id appears in both dev and test
  * two records that look like the same receipt (same file, near-identical pixels,
    same content) are on different sides of the split -- checked across ALL datasets
  * a benchmark sample's split differs from its source split (source test <-> our test)
  * a dataset is filed under the wrong track
Warnings (reported, not fatal):
  * polygon points outside the image by more than BOUNDS_TOLERANCE px
  * likely duplicates in different groups on the same side of the split
  * visually close pairs worth a glance (dhash distance just above the threshold)
"""

from __future__ import annotations

from collections import Counter, defaultdict

from . import dedup
from .common import ANN_DIR, OCR_DIR, read_json, sha256_bytes
from .schema import validate_record

BOUNDS_TOLERANCE = 2.0
EXPECTED_TRACK = {"sroie": "benchmark", "cord": "benchmark", "uniquedata": "grocery"}
NON_RECORD_FILES = {"manifest.json", "splits.json"}


def load_all(ann_root=ANN_DIR) -> tuple[list[dict], list[tuple[str, str, dict]]]:
    """(records, [(kind_dir, dataset, manifest)]) from annotations/<kind>/<dataset>/."""
    records, manifests = [], []
    for kind_dir in ("receipts", "packaging"):
        base = ann_root / kind_dir
        if not base.exists():
            continue
        for ds_dir in sorted(p for p in base.iterdir() if p.is_dir()):
            for p in sorted(ds_dir.glob("*.json")):
                if p.name in NON_RECORD_FILES:
                    continue
                rec = read_json(p)
                rec["_path"] = p
                rec["_dataset_dir"] = (kind_dir, ds_dir.name)
                records.append(rec)
            if (ds_dir / "manifest.json").exists():
                manifests.append((kind_dir, ds_dir.name, read_json(ds_dir / "manifest.json")))
    return records, manifests


def verify(ann_root=ANN_DIR, check_images: bool = True) -> dict:
    records, manifests = load_all(ann_root)
    errors: list[str] = []
    warnings: list[str] = []

    ids = Counter(r.get("id") for r in records)
    errors += [f"duplicate record id {i!r} ({n} files)" for i, n in ids.items() if n > 1]

    for r in records:
        rid = r.get("id")
        clean = {k: v for k, v in r.items() if not k.startswith("_")}
        errors += [f"{rid}: {e}" for e in validate_record(clean)]
        oob = [e for e in validate_record(clean, bounds_tolerance=BOUNDS_TOLERANCE) if "outside image" in e]
        if oob:
            warnings.append(f"{rid}: {len(oob)} polygon(s) extend past the image by > {BOUNDS_TOLERANCE}px "
                            f"(kept as in the source), e.g. {oob[0].split(': ', 1)[1]}")
        kind_dir, ds = r["_dataset_dir"]
        if (r.get("source") or {}).get("dataset") != ds:
            errors.append(f"{rid}: source.dataset {r.get('source', {}).get('dataset')!r} but filed under {kind_dir}/{ds}")
        want = EXPECTED_TRACK.get(ds) or ("packaging" if kind_dir == "packaging" else "grocery")
        if r.get("track") != want:
            errors.append(f"{rid}: track {r.get('track')!r}, expected {want!r} for {kind_dir}/{ds}")
        if r.get("track") == "benchmark":
            src_split = (r.get("source") or {}).get("original_split")
            if (src_split == "test") != (r.get("split") == "test"):
                errors.append(f"{rid}: source split {src_split!r} but our split {r.get('split')!r}: "
                              f"benchmark test splits must be preserved exactly")
        if check_images and isinstance(r.get("image"), dict) and r["image"].get("file"):
            p = OCR_DIR / r["image"]["file"]
            if not p.is_file():
                errors.append(f"{rid}: image file {r['image']['file']} missing")
            elif sha256_bytes(p.read_bytes()) != r["image"].get("sha256"):
                errors.append(f"{rid}: image file {r['image']['file']} does not match its sha256")

    by_ds = defaultdict(dict)
    for r in records:
        by_ds[r["_dataset_dir"]][r["id"]] = r
    manifest_ds = set()
    for kind_dir, ds, m in manifests:
        manifest_ds.add((kind_dir, ds))
        have = by_ds.get((kind_dir, ds), {})
        listed = {e["id"]: e for e in m.get("samples", [])}
        for sid in sorted(set(listed) - set(have)):
            errors.append(f"{kind_dir}/{ds}: manifest lists {sid} but its annotation file is missing")
        for sid in sorted(set(have) - set(listed)):
            errors.append(f"{kind_dir}/{ds}: {sid} has an annotation file but is not in the manifest")
        for sid in sorted(set(have) & set(listed)):
            r, e = have[sid], listed[sid]
            for mk, rv in (("split", r.get("split")), ("group_id", r.get("group_id")),
                           ("image_sha256", (r.get("image") or {}).get("sha256"))):
                if e.get(mk) != rv:
                    errors.append(f"{sid}: manifest {mk}={e.get(mk)!r} but record has {rv!r}")
    for key in sorted(set(by_ds) - manifest_ds):
        errors.append(f"{key[0]}/{key[1]}: records without a manifest (run the preparation/finalise step)")

    group_splits = defaultdict(set)
    for r in records:
        group_splits[r.get("group_id")].add(r.get("split"))
    errors += [f"group {g!r} is in both dev and test" for g, s in sorted(group_splits.items(), key=str) if len(s) > 1]

    valid = [r for r in records if isinstance(r.get("image"), dict) and r["image"].get("sha256")]
    by_id = {r["id"]: r for r in valid}
    dup_pairs = dedup.duplicate_pairs(valid)
    for p in dup_pairs:
        a, b = by_id[p["a"]], by_id[p["b"]]
        what = f"{p['a']} ~ {p['b']} ({', '.join(p['reasons'])})"
        if a["split"] != b["split"]:
            errors.append(f"likely duplicates across dev/test: {what}")
        elif a["group_id"] != b["group_id"]:
            warnings.append(f"likely duplicates in different groups (same split): {what}")
    review = dedup.review_pairs(valid)

    summary = defaultdict(lambda: {"dev": 0, "test": 0, "groups": set(), "layers": Counter()})
    for r in records:
        s = summary["/".join(r["_dataset_dir"])]
        s[r.get("split")] = s.get(r.get("split"), 0) + 1
        s["groups"].add(r.get("group_id"))
        for k, v in (r.get("layers") or {}).items():
            if v is not None:
                s["layers"][k] += 1
    summary = {k: {"dev": v["dev"], "test": v["test"], "groups": len(v["groups"]), "layers": dict(v["layers"])}
               for k, v in sorted(summary.items())}
    return {"ok": not errors, "errors": errors, "warnings": warnings, "summary": summary,
            "duplicate_pairs": dup_pairs, "review_pairs": review, "records": len(records)}
