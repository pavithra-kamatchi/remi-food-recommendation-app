"""Prepare a small, reproducible subset of a Hugging Face benchmark (SROIE, CORD).

Selection rules (identical for every benchmark):
  * The source's own splits are kept: rows from the source TEST split become our
    `test`; rows from train/validation become `dev`. Nothing moves across.
  * Within each source split, rows are taken in a fixed pseudo-random order
    (sha256 of seed + split + row index, see common.stable_order), so the subset
    is spread over the whole split yet identical on every machine and run.
  * Test is selected first. Any candidate that duplicates an already selected
    sample (same file, near-identical pixels, or same content) is skipped and the
    next candidate is taken, so test holds no internal duplicates and dev holds
    nothing that duplicates test. Dev never changes the test selection.
  * Only the selected subset is checked; duplicates between an unselected
    source row and a selected one are irrelevant to our splits.
  * The result is frozen in a manifest; later runs re-fetch exactly those rows.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from . import dedup
from .common import OCR_DIR, image_facts, sha256_bytes, stable_order, write_json
from .pipeline import (base_record, check_frozen, dataset_dirs, load_manifest, manifest_entry, manifest_path,
                       remove_stale, store_image, write_record)
from .remote import hf_dataset_info, hf_file_url, parquet_num_rows, read_parquet_rows
from .schema import SCHEMA_VERSION

EXTRA_CANDIDATES = 8  # fetched beyond the target so duplicates can be replaced without a second download


@dataclass
class BenchmarkSpec:
    name: str  # dataset key, e.g. "sroie"
    repo: str
    revision: str
    license: str
    license_url: str
    attribution: str
    files: dict[str, str]  # source split -> parquet path in the repo
    split_map: dict[str, str]  # source split -> our split
    per_split: dict[str, int]  # source split -> number of samples
    image_column: str
    convert: Callable[..., tuple[dict, list[str]]]  # (row, sample_id, original_split, index) -> (layers+original, flags)
    original_id: Callable[[dict, str, int], str]
    notes: list[str] = field(default_factory=list)

    def source_block(self, original_split: str, index: int, original_id: str) -> dict:
        return {
            "dataset": self.name,
            "name": self.repo,
            "url": f"https://huggingface.co/datasets/{self.repo}",
            "revision": self.revision,
            "file": self.files[original_split],
            "original_split": original_split,
            "original_index": index,
            "original_id": original_id,
            "license": self.license,
            "license_url": self.license_url,
            "attribution": self.attribution,
        }


def _sample_id(spec: BenchmarkSpec, split: str, index: int) -> str:
    return f"{spec.name}-{split}-{index:04d}"


def _build(spec, row, split, index, img_bytes: bytes | None = None) -> dict:
    sample_id = _sample_id(spec, split, index)
    if img_bytes is None:
        img_bytes = row[spec.image_column]["bytes"]
    # facts first (without writing) so duplicates can be rejected before touching disk
    facts = image_facts(img_bytes)
    image = {"file": None, "sha256": sha256_bytes(img_bytes), "width": facts["width"], "height": facts["height"],
             "format": facts["format"], "exif_orientation": facts["exif_orientation"], "dhash": facts["dhash"]}
    content, flags = spec.convert(row, image=image)
    oid = spec.original_id(row, split, index)
    rec = base_record(
        sample_id=sample_id, kind="receipt", track="benchmark", split=spec.split_map[split],
        group_id=f"{spec.name}:{oid}", source=spec.source_block(split, index, oid), image=image,
        layers=content["layers"], original=content["original"], flags=flags,
    )
    return {"rec": rec, "bytes": img_bytes}


def _local_image(entry: dict) -> bytes | None:
    p = OCR_DIR / entry["image_file"]
    if p.exists():
        data = p.read_bytes()
        if sha256_bytes(data) == entry["image_sha256"]:
            return data
    return None


def _columns(url: str) -> list[str]:
    import pyarrow.parquet as pq

    from .remote import HTTPRangeFile

    return pq.ParquetFile(HTTPRangeFile(url)).schema_arrow.names


def _dup_of(cand: dict, chosen: list[dict]) -> tuple[str, list[str]] | None:
    for c in chosen:
        pairs = dedup.duplicate_pairs([cand["rec"], c["rec"]])
        if pairs:
            return c["rec"]["id"], pairs[0]["reasons"]
    return None


def prepare(spec: BenchmarkSpec, *, reselect: bool = False, log=print) -> dict:
    image_dir, ann_dir = dataset_dirs("receipts", spec.name)
    info = hf_dataset_info(spec.repo)
    if info.get("sha") != spec.revision:
        log(f"[{spec.name}] note: Hub head is {info.get('sha')}, using pinned revision {spec.revision}")

    frozen = None if reselect else load_manifest("receipts", spec.name)
    chosen: list[dict] = []
    rejected: list[dict] = []
    split_sizes: dict[str, int] = {}
    order = sorted(spec.files, key=lambda s: spec.split_map[s] != "test")  # test splits first

    for split in order:
        url = hf_file_url(spec.repo, spec.revision, spec.files[split])
        n_rows, _ = parquet_num_rows(url)
        split_sizes[split] = n_rows
        if frozen:
            entries = [e for e in frozen["samples"] if e["original_split"] == split]
            local = {e["id"]: _local_image(e) for e in entries}
            have_all = all(v is not None for v in local.values())
            # images already on disk with the frozen hash: fetch only the small annotation columns
            columns = None if not have_all else [c for c in _columns(url) if c != spec.image_column]
            rows = read_parquet_rows(url, [e["original_index"] for e in entries], columns=columns)
            for e in entries:
                b = _build(spec, rows[e["original_index"]], split, e["original_index"], img_bytes=local[e["id"]])
                check_frozen(e, b["rec"]["image"])
                chosen.append(b)
            how = "annotations re-read, images reused from disk" if have_all else "re-fetched"
            log(f"[{spec.name}] {split}: {len(entries)} frozen samples ({how})")
            continue
        k = spec.per_split[split]
        candidates = stable_order(range(n_rows), f"{spec.name}:{split}")
        pos = 0
        picked = 0
        while picked < k and pos < len(candidates):
            batch = candidates[pos : pos + (k - picked) + EXTRA_CANDIDATES]
            pos += len(batch)
            rows = read_parquet_rows(url, batch)
            for idx in batch:
                if picked >= k:
                    break
                b = _build(spec, rows[idx], split, idx)
                dup = _dup_of(b, chosen)
                if dup:
                    rejected.append({"original_split": split, "original_index": idx, "duplicate_of": dup[0], "reasons": dup[1]})
                    continue
                chosen.append(b)
                picked += 1
        log(f"[{spec.name}] {split}: selected {picked} of {n_rows} rows ({len([r for r in rejected if r['original_split'] == split])} duplicates skipped)")

    entries = []
    for b in chosen:
        rec = b["rec"]
        rec["image"].update(store_image(b["bytes"], image_dir, rec["id"]))
        p = write_record(rec, ann_dir)
        entries.append(manifest_entry(rec, p))
    removed = remove_stale(ann_dir, image_dir, {e["id"] for e in entries})

    manifest = {
        "dataset": spec.name,
        "schema_version": SCHEMA_VERSION,
        "track": "benchmark",
        "source": {
            "name": spec.repo,
            "url": f"https://huggingface.co/datasets/{spec.repo}",
            "revision": spec.revision,
            "files": spec.files,
            "rows_per_source_split": split_sizes,
            "license": spec.license,
            "license_url": spec.license_url,
            "attribution": spec.attribution,
        },
        "selection": frozen["selection"] if frozen else {
            "method": "hf_benchmark.stable_order (sha256 of seed:dataset:split:index), test split first, "
                      "dev candidates duplicating a selected sample skipped",
            "per_source_split": spec.per_split,
            "split_map": spec.split_map,
            "rejected_candidates": rejected,
        },
        "notes": spec.notes,
        "samples": sorted(entries, key=lambda e: e["id"]),
    }
    write_json(manifest_path("receipts", spec.name), manifest)
    if removed:
        log(f"[{spec.name}] removed stale files: {removed}")
    return manifest
