"""UniqueData/ocr-receipts-text-detection: 20 phone photos of (mostly US grocery) receipts.

LICENCE: CC BY-NC-ND 4.0, and our repository is public. Images and everything
derived from them (including the converted annotations) stay in git-ignored
folders. Only the manifest (ids, hashes, split) is committed.

Source: data/images.tar.gz + data/annotations.xml (CVAT 1.1). Per image:
  polygon label=receipt                      receipt outline, no text
  box label=shop|item|date_time|total        axis-aligned xtl,ytl,xbr,ybr + optional
                                             rotation (deg, clockwise about the centre)
                                             + attribute text (verbatim line)

Mapping:
  segments  one per box, granularity "line", coverage PARTIAL (only these four
            kinds of line are transcribed; addresses, tax, payment etc. are not).
  rows      one per box, role from its label. Coverage partial; an item box can
            span two printed lines (e.g. a name line plus "3EA @ 0.29/EA").
  items     one per item box: text_raw only. Name, quantity and price are NOT
            separated in the source, so those fields stay null. Coverage unknown.
  fields    shop -> store_name, date_time -> datetime, total -> total_line
            (the total box holds the whole line, e.g. "TOTAL 5.11"). Coverage unknown.
  regions   receipt outline.
  text      not provided -> null.

Curation:
  * image 6 excluded (see CURATED_EXCLUSIONS).
  * byte-identical files: the lowest-numbered copy is kept, the others excluded
    (their source annotations are preserved in the kept record's `original`).
  * near-identical pixels or same content: kept, but forced into one group.
Split (dev/test): see assign_splits().
"""

from __future__ import annotations

import io
import re
import tarfile
import xml.etree.ElementTree as ET
from collections import defaultdict

from . import dedup
from .common import image_facts, rotated_rect_to_polygon, sha256_bytes, stable_order, write_json
from .pipeline import (base_record, check_frozen, dataset_dirs, load_manifest, manifest_entry, manifest_path,
                       remove_stale, store_image, write_record)
from .remote import get_bytes, hf_dataset_info, hf_file_url
from .schema import SCHEMA_VERSION

NAME = "uniquedata"
REPO = "UniqueData/ocr-receipts-text-detection"
REVISION = "35eeaa826807201e828ba3705fe4a6469761b9cd"
LICENSE = "CC-BY-NC-ND-4.0"
LICENSE_URL = "https://creativecommons.org/licenses/by-nc-nd/4.0/"
ATTRIBUTION = ("UniqueData / TrainingData.pro, 'OCR Receipts Text Detection' sample, "
               "https://huggingface.co/datasets/UniqueData/ocr-receipts-text-detection. Format conversion only; "
               "converted annotations are not redistributed.")
FILES = {"images": "data/images.tar.gz", "annotations": "data/annotations.xml"}

# Decisions made by looking at the images (Phase 2 investigation), with the reason.
CURATED_EXCLUSIONS = {
    6: "not a grocery receipt: creperie in Jakarta priced in rupiah; 'TrainingData.pro' watermark across the text",
}

ROLE = {"item": "item", "shop": "store", "date_time": "date", "total": "total"}
FIELD = {"shop": "store_name", "date_time": "datetime", "total": "total_line"}

# Store text as transcribed -> chain. Lower-cased, letters only. Includes the source typo "Waalmart".
CHAINS = {
    "walmart": "walmart", "waalmart": "walmart", "traderjoes": "trader_joes", "wholefoodsmarket": "whole_foods",
    "costcowholesale": "costco", "wincofoods": "winco", "spar": "spar",
}
TEST_FRACTION = 0.4


def store_chain(shop_text: str | None) -> str:
    key = re.sub(r"[^a-z]", "", (shop_text or "").lower())
    return CHAINS.get(key, f"unknown:{key}" if key else "unknown")


def parse_cvat(xml_bytes: bytes) -> dict[int, dict]:
    """{image id: {"name", "width", "height", "shapes": [...]}} preserving every XML attribute."""
    root = ET.fromstring(xml_bytes)
    out = {}
    for im in root.findall("image"):
        shapes = []
        for el in im:
            shapes.append({
                "tag": el.tag,
                "attrs": dict(el.attrib),
                "attributes": {a.get("name"): a.text for a in el.findall("attribute")},
            })
        out[int(im.get("id"))] = {"id": im.get("id"), "name": im.get("name"), "width": int(im.get("width")),
                                  "height": int(im.get("height")), "shapes": shapes}
    return out


def convert(ann: dict, *, image: dict) -> tuple[dict, list[str], dict]:
    """CVAT image entry -> (layers + original, flags, meta)."""
    flags: list[str] = []
    if (ann["width"], ann["height"]) != (image["width"], image["height"]):
        flags.append("annotation_size_mismatch")
    ext = ann["name"].rsplit(".", 1)[-1].lower()
    if {"jpg": "JPEG", "jpeg": "JPEG", "png": "PNG", "webp": "WEBP"}.get(ext) != image["format"]:
        flags.append("file_extension_mismatch")

    segments, rows, items, fields, regions = [], [], [], [], []
    shop_text = None
    for sh in ann["shapes"]:
        a, label = sh["attrs"], sh["attrs"].get("label")
        if sh["tag"] == "polygon":
            pts = [[float(x), float(y)] for x, y in (p.split(",") for p in a["points"].split(";"))]
            regions.append({"label": label, "polygon": pts})
            continue
        if sh["tag"] != "box":
            raise ValueError(f"unexpected CVAT shape {sh['tag']!r} in {ann['name']}")
        text = sh["attributes"].get("text")
        if text is None:
            raise ValueError(f"box without text in {ann['name']}: not fabricating one")
        n = len(segments)
        sid, rid = f"s{n}", f"r{n}"
        poly = rotated_rect_to_polygon(float(a["xtl"]), float(a["ytl"]), float(a["xbr"]), float(a["ybr"]),
                                       float(a.get("rotation", 0.0)))
        segments.append({"id": sid, "polygon": poly, "text": text, "label": label})
        rows.append({"id": rid, "segment_ids": [sid], "text": text, "role": ROLE.get(label), "labels": [label]})
        if label == "item":
            items.append({"id": f"i{len(items)}", "row_ids": [rid], "segment_ids": [sid], "text_raw": text,
                          "name_raw": None, "name_normalized": None, "code": None, "quantity": None,
                          "unit_price_text": None, "line_total_text": None, "status": None, "is_food": None,
                          "attributes": {}, "sub_items": []})
        if label in FIELD:
            fields.append({"key": FIELD[label], "source_key": label, "text": text, "segment_ids": [sid]})
        if label == "shop" and shop_text is None:
            shop_text = text

    note = "only item, store, date/time and total lines are transcribed"
    layers = {
        "text": None,
        "segments": {"coverage": "partial", "granularity": "line", "data": segments, "note": note},
        "rows": {"coverage": "partial", "data": rows,
                 "note": note + "; an item box may span two printed lines"},
        "items": {"coverage": "unknown", "data": items,
                  "note": "every item line appeared boxed on the images checked in Phase 2; not verified on all"},
        "fields": {"coverage": "unknown", "keys_annotated": sorted(FIELD.values()), "data": fields},
        "regions": {"coverage": "complete", "data": regions},
    }
    meta = {"store_chain": store_chain(shop_text)}
    return {"layers": layers, "original": {"cvat_image": ann}}, flags, meta


def _groups(records: list[dict]) -> dict[str, str]:
    """Union-find over duplicate pairs -> {record id: group id (lowest member id)}."""
    parent = {r["id"]: r["id"] for r in records}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for p in dedup.duplicate_pairs(records):
        a, b = find(p["a"]), find(p["b"])
        if a != b:
            parent[max(a, b)] = min(a, b)
    return {r["id"]: f"{NAME}:{find(r['id'])}" for r in records}


def assign_splits(group_chain: dict[str, str]) -> dict[str, str]:
    """{group id: chain} -> {group id: "dev"|"test"}. Deterministic.

    Chains with >= 2 groups: round(40%) of their groups go to test (fixed
    pseudo-random order), so common chains appear on both sides. Single-group
    chains alternate test/dev in a fixed order, so some chains are seen only in
    test (a check on unseen layouts).
    """
    by_chain = defaultdict(list)
    for g, c in group_chain.items():
        by_chain[c].append(g)
    out = {}
    singles = []
    for chain, gs in by_chain.items():
        if len(gs) == 1:
            singles.append(chain)
            continue
        ordered = stable_order(sorted(gs), f"{NAME}:split:{chain}")
        n_test = round(TEST_FRACTION * len(gs))
        for i, g in enumerate(ordered):
            out[g] = "test" if i < n_test else "dev"
    for i, chain in enumerate(stable_order(sorted(singles), f"{NAME}:split:singletons")):
        out[by_chain[chain][0]] = "test" if i % 2 == 0 else "dev"
    return out


def prepare(*, reselect: bool = False, log=print) -> dict:
    image_dir, ann_dir = dataset_dirs("receipts", NAME)
    info = hf_dataset_info(REPO)
    if info.get("sha") != REVISION:
        log(f"[{NAME}] note: Hub head is {info.get('sha')}, using pinned revision {REVISION}")
    xml_bytes = get_bytes(hf_file_url(REPO, REVISION, FILES["annotations"]))
    tar_bytes = get_bytes(hf_file_url(REPO, REVISION, FILES["images"]))
    anns = parse_cvat(xml_bytes)
    images = {}
    with tarfile.open(fileobj=io.BytesIO(tar_bytes), mode="r:gz") as tf:
        for m in tf.getmembers():
            if m.isfile():  # read bytes only; nothing is extracted to disk from the archive
                images[m.name.rsplit("/", 1)[-1]] = tf.extractfile(m).read()

    excluded, candidates = [], []
    for idx in sorted(anns):
        ann = anns[idx]
        fname = ann["name"].rsplit("/", 1)[-1]
        if idx in CURATED_EXCLUSIONS:
            excluded.append({"original_index": idx, "original_id": ann["name"], "reason": CURATED_EXCLUSIONS[idx]})
            continue
        if fname not in images:
            excluded.append({"original_index": idx, "original_id": ann["name"], "reason": "image missing from archive"})
            continue
        data = images[fname]
        facts = image_facts(data)
        image = {"file": None, "sha256": sha256_bytes(data), "width": facts["width"], "height": facts["height"],
                 "format": facts["format"], "exif_orientation": facts["exif_orientation"], "dhash": facts["dhash"]}
        content, flags, meta = convert(ann, image=image)
        sid = f"{NAME}-{idx:02d}"
        rec = base_record(
            sample_id=sid, kind="receipt", track="grocery", split="dev", group_id="tbd",
            source={"dataset": NAME, "name": REPO, "url": f"https://huggingface.co/datasets/{REPO}",
                    "revision": REVISION, "file": FILES["images"], "original_split": "train",
                    "original_index": idx, "original_id": ann["name"], "license": LICENSE,
                    "license_url": LICENSE_URL, "attribution": ATTRIBUTION},
            image=image, layers=content["layers"], original=content["original"], flags=flags, meta=meta,
        )
        candidates.append((rec, data))

    # exact duplicates: keep the lowest index
    kept, seen = [], {}
    for rec, data in candidates:
        sha = rec["image"]["sha256"]
        if sha in seen:
            first = seen[sha]
            excluded.append({"original_index": rec["source"]["original_index"], "original_id": rec["source"]["original_id"],
                             "reason": f"byte-identical duplicate of {first['id']}; its source annotation is kept in "
                                       f"{first['id']}.original.duplicate_cvat_images"})
            # the duplicate was labelled independently (boxes and even the chosen date line differ):
            # keep that annotation verbatim instead of discarding it
            first["original"].setdefault("duplicate_cvat_images", []).append(rec["original"]["cvat_image"])
            if "has_duplicate_annotation" not in first["flags"]:
                first["flags"].append("has_duplicate_annotation")
            continue
        seen[sha] = rec
        kept.append((rec, data))
    records = [r for r, _ in kept]
    groups = _groups(records)

    frozen = None if reselect else load_manifest("receipts", NAME)
    if frozen:
        fz = {e["id"]: e for e in frozen["samples"]}
        if set(fz) != {r["id"] for r in records}:
            raise RuntimeError(f"[{NAME}] usable samples {sorted(r['id'] for r in records)} differ from the frozen "
                               f"manifest {sorted(fz)}; investigate, or re-select with --reselect")
        split_of = {fz[r["id"]]["group_id"]: fz[r["id"]]["split"] for r in records}
        for r in records:
            if groups[r["id"]] != fz[r["id"]]["group_id"]:
                raise RuntimeError(f"[{NAME}] grouping of {r['id']} changed since the manifest was frozen")
    else:
        split_of = assign_splits({g: next(r["meta"]["store_chain"] for r in records if groups[r["id"]] == g)
                                  for g in set(groups.values())})

    entries = []
    for rec, data in kept:
        rec["group_id"] = groups[rec["id"]]
        rec["split"] = split_of[rec["group_id"]]
        rec["image"].update(store_image(data, image_dir, rec["id"]))
        if frozen:
            check_frozen(fz[rec["id"]], rec["image"])
        p = write_record(rec, ann_dir)
        entries.append(manifest_entry(rec, p))
    removed = remove_stale(ann_dir, image_dir, {e["id"] for e in entries})

    manifest = {
        "dataset": NAME,
        "schema_version": SCHEMA_VERSION,
        "track": "grocery",
        "source": {"name": REPO, "url": f"https://huggingface.co/datasets/{REPO}", "revision": REVISION,
                   "files": FILES, "rows_per_source_split": {"train": len(anns)}, "license": LICENSE,
                   "license_url": LICENSE_URL, "attribution": ATTRIBUTION},
        "selection": frozen["selection"] if frozen else {
            "method": "all usable images; curated exclusions; byte-identical duplicates dropped; groups by "
                      "near-identical pixels/same content; per-chain 60/40 dev/test by uniquedata.assign_splits",
            "test_fraction": TEST_FRACTION,
        },
        "excluded": sorted(excluded, key=lambda e: e["original_index"]),
        "notes": [
            "CC BY-NC-ND 4.0 and the repository is public: images and converted annotations are git-ignored; "
            "only this manifest is committed.",
            "The source has a single 'train' split; dev/test is our own, grouped by physical receipt.",
            "Some files have the wrong extension (stored here under their real format; see flags).",
        ],
        "samples": sorted(entries, key=lambda e: e["id"]),
    }
    write_json(manifest_path("receipts", NAME), manifest)
    log(f"[{NAME}] {len(entries)} usable of {len(anns)} ({len(excluded)} excluded); "
        f"dev={sum(e['split'] == 'dev' for e in entries)} test={sum(e['split'] == 'test' for e in entries)}")
    if removed:
        log(f"[{NAME}] removed stale files: {removed}")
    return manifest
