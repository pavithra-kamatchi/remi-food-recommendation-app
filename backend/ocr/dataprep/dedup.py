"""Duplicate detection across records: exact bytes, near-identical pixels, same content.

Three independent signals:
  sha256       identical files.
  dhash        perceptual hash; distance <= NEAR_DUP_DHASH catches re-encoded or
               resized copies. It does NOT reliably catch a re-photograph from a
               different angle, which is why the content key exists and why
               self-collected photos must be grouped by hand (group_id).
  content key  same transcribed store/date/total/items, i.e. the same physical
               receipt even if photographed twice.
"""

from __future__ import annotations

import hashlib
import itertools
import re

from .common import hamming_hex

NEAR_DUP_DHASH = 12  # bits out of 256 (re-encodes measured at 0, different look-alike scans at 23+)
REVIEW_DHASH = 20  # closest different receipts measured: 17 (same store, other day); listed for a glance

_CONTENT_FIELDS = ("store_name", "date", "datetime", "time", "total", "total_line")


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s.strip().lower())


def content_key(rec: dict) -> str | None:
    """Fingerprint of what the receipt says, or None if too little is annotated to be reliable."""
    layers = rec.get("layers") or {}
    parts: list[str] = []
    fields = (layers.get("fields") or {}).get("data") or []
    for f in sorted(fields, key=lambda f: (f["key"], f["text"])):
        if f["key"] in _CONTENT_FIELDS and f["text"].strip():
            parts.append(f"{f['key']}={_norm(f['text'])}")
    items = (layers.get("items") or {}).get("data") or []
    texts = sorted(_norm(t) for it in items for t in [it.get("text_raw") or it.get("name_raw") or ""] if t.strip())
    if texts:
        parts.append("items=" + "|".join(texts))
    # need at least two independent facts (e.g. total + items) before calling two receipts the same
    if len(parts) < 2:
        return None
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()


def duplicate_pairs(records: list[dict]) -> list[dict]:
    """All pairs that look like the same image or the same physical receipt."""
    out = []
    keys = {r["id"]: content_key(r) for r in records}
    for a, b in itertools.combinations(records, 2):
        reasons = []
        if a["image"]["sha256"] == b["image"]["sha256"]:
            reasons.append("identical_file")
        da, db = a["image"].get("dhash"), b["image"].get("dhash")
        dist = hamming_hex(da, db) if da and db else None
        if dist is not None and dist <= NEAR_DUP_DHASH:
            reasons.append(f"near_identical_pixels(dhash={dist})")
        if keys[a["id"]] and keys[a["id"]] == keys[b["id"]]:
            reasons.append("same_content")
        if reasons:
            out.append({"a": a["id"], "b": b["id"], "reasons": reasons, "dhash_distance": dist})
    return out


def review_pairs(records: list[dict]) -> list[dict]:
    """Pairs that are not flagged as duplicates but are visually close enough to check by eye."""
    out = []
    for a, b in itertools.combinations(records, 2):
        da, db = a["image"].get("dhash"), b["image"].get("dhash")
        if da and db:
            d = hamming_hex(da, db)
            if d is not None and NEAR_DUP_DHASH < d <= REVIEW_DHASH:
                out.append({"a": a["id"], "b": b["id"], "dhash_distance": d})
    return out
