"""Builders for small, SYNTHETIC records used by the dataprep tests.

These are made-up minimal inputs that exercise the format, not dataset content.
"""

from __future__ import annotations

import copy
import hashlib

from ocr.dataprep.schema import SCHEMA_VERSION


def fake_sha(seed: str) -> str:
    return hashlib.sha256(seed.encode()).hexdigest()


def minimal_record(rid="x-0001", *, split="dev", group=None, dataset="self", track="grocery", kind="receipt",
                   sha=None, dhash="0f0f0f0f0f0f0f0f", original_split=None, layers=None) -> dict:
    return copy.deepcopy({
        "schema_version": SCHEMA_VERSION,
        "id": rid,
        "kind": kind,
        "track": track,
        "split": split,
        "group_id": group or f"g:{rid}",
        "source": {"dataset": dataset, "license": "test", "original_split": original_split},
        "image": {"file": f"data/{rid}.jpg", "sha256": sha or fake_sha(rid), "width": 100, "height": 200,
                  "format": "JPEG", "dhash": dhash},
        "flags": [],
        "layers": layers if layers is not None else {},
    })


def segments_layer(n=2, coverage="complete"):
    return {"coverage": coverage, "granularity": "word",
            "data": [{"id": f"s{i}", "polygon": [[0, 0], [10, 0], [10, 5], [0, 5]], "text": f"w{i}"} for i in range(n)]}
