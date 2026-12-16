"""CORD v2 (naver-clova-ix/cord-v2): Indonesian shop/restaurant receipts.

Source row: image, ground_truth (a JSON string) with
  gt_parse          structured parse (menu items, sub_total, total)
  meta              version, split, image_id, image_size
  valid_line[]      {category, group_id, sub_group_id, words[{quad, text, is_key, row_id}]}
  roi               receipt outline (4 points, may extend past the image)
  repeating_symbol  separator rows such as "-----", with quads
  dontcare          regions not transcribed (e.g. blurred private information)

Mapping:
  segments  one per word (granularity "word"), from valid_line and repeating_symbol;
            each keeps its CORD category, is_key, row_id and group ids.
  rows      words grouped by CORD's row_id; ordered top-to-bottom by mean y,
            words left-to-right. Separator rows (repeating_symbol) have no row_id
            and are not in any row.
  items     one per CORD menu group (group_id), with sub-items by sub_group_id.
            Values are the NON-key words of each line, joined by spaces.
  fields    every sub_total.* / total.* line (subtotal, tax and total get canonical keys).
  regions   roi -> "receipt", dontcare -> "dontcare".
  text      not provided by CORD and not derived (no reliable reading order) -> null.
"""

from __future__ import annotations

import json
from collections import OrderedDict, defaultdict

from .hf_benchmark import BenchmarkSpec

FIELD_MAP = {"sub_total.subtotal_price": "subtotal", "sub_total.tax_price": "tax", "total.total_price": "total"}
ITEM_KEYS = {"nm": "name_raw", "num": "code", "unitprice": "unit_price_text", "price": "line_total_text"}


def quad_to_polygon(q: dict) -> list[list[float]]:
    """CORD quad (x1,y1 top-left, then clockwise) to [[x, y], ...]."""
    return [[q["x1"], q["y1"]], [q["x2"], q["y2"]], [q["x3"], q["y3"]], [q["x4"], q["y4"]]]


def _empty_item(iid: str) -> dict:
    return {"id": iid, "row_ids": [], "segment_ids": [], "text_raw": None, "name_raw": None, "name_normalized": None,
            "code": None, "quantity": None, "unit_price_text": None, "line_total_text": None, "status": None,
            "is_food": None, "attributes": {}, "sub_items": []}


def _set_item_value(item: dict, key: str, text: str) -> None:
    """key is the CORD sub-category after 'menu.' / 'menu.sub.' (nm, cnt, price, ...)."""
    if key == "cnt":
        prev = (item["quantity"] or {}).get("text")
        item["quantity"] = {"text": f"{prev} {text}" if prev else text, "value": None, "unit": None, "explicit": None}
    elif key in ITEM_KEYS:
        f = ITEM_KEYS[key]
        item[f] = f"{item[f]} {text}" if item[f] else text
    else:  # discountprice, vatyn, etc, itemsubtotal, ...: kept under the CORD name
        item["attributes"][key] = f"{item['attributes'][key]} {text}" if key in item["attributes"] else text


def convert(row: dict, *, image: dict) -> tuple[dict, list[str]]:
    gt = json.loads(row["ground_truth"])
    flags: list[str] = []
    size = (gt.get("meta") or {}).get("image_size") or {}
    if (size.get("width"), size.get("height")) != (image["width"], image["height"]):
        flags.append("annotation_size_mismatch")

    segments, by_row = [], OrderedDict()
    line_segs: list[tuple[dict, list[str], str]] = []  # (line, segment ids, value text of non-key words)
    for line in gt.get("valid_line", []):
        ids, values = [], []
        for w in line["words"]:
            sid = f"s{len(segments)}"
            segments.append({
                "id": sid, "polygon": quad_to_polygon(w["quad"]), "text": w["text"], "label": line["category"],
                "is_key": bool(w.get("is_key")), "source_row_id": w.get("row_id"),
                "source_group_id": line.get("group_id"), "source_sub_group_id": line.get("sub_group_id"),
            })
            ids.append(sid)
            if not w.get("is_key"):
                values.append(w["text"])
            by_row.setdefault(w.get("row_id"), []).append(segments[-1])
        line_segs.append((line, ids, " ".join(values)))
    for group in gt.get("repeating_symbol", []) or []:
        for w in group:
            segments.append({"id": f"s{len(segments)}", "polygon": quad_to_polygon(w["quad"]), "text": w["text"],
                             "label": "repeating_symbol"})

    def mean(vals):
        return sum(vals) / len(vals)

    rows, seg_row = [], {}
    ordered = sorted(by_row.items(), key=lambda kv: mean([p[1] for s in kv[1] for p in s["polygon"]]))
    for n, (row_id, segs) in enumerate(ordered):
        segs = sorted(segs, key=lambda s: mean([p[0] for p in s["polygon"]]))
        rid = f"r{n}"
        for s in segs:
            seg_row[s["id"]] = rid
        rows.append({"id": rid, "segment_ids": [s["id"] for s in segs], "text": " ".join(s["text"] for s in segs),
                     "role": None, "labels": sorted({s["label"] for s in segs}), "source_row_id": row_id})

    items: "OrderedDict[int, dict]" = OrderedDict()
    fields = []
    for line, ids, value in line_segs:
        cat = line["category"]
        top = cat.split(".", 1)[0]
        if top in ("menu", "void_menu"):
            gid = line.get("group_id")
            if gid not in items:
                items[gid] = _empty_item(f"i{len(items)}")
                if top == "void_menu":
                    items[gid]["status"] = "voided"
            item = items[gid]
            rest = cat.split(".", 1)[1]
            target = item
            if rest.startswith("sub."):
                sub_n = line.get("sub_group_id") or 0
                subs = {s["attributes"].get("_sub_group_id"): s for s in item["sub_items"]}
                if sub_n not in subs:
                    sub = _empty_item(f"{item['id']}.{len(item['sub_items'])}")
                    sub["attributes"]["_sub_group_id"] = sub_n
                    item["sub_items"].append(sub)
                    subs[sub_n] = sub
                target = subs[sub_n]
                rest = rest[len("sub."):]
            _set_item_value(target, rest, value)
            for t in (target,) if target is item else (target, item):
                t["segment_ids"] += ids
                for sid in ids:
                    if seg_row.get(sid) and seg_row[sid] not in t["row_ids"]:
                        t["row_ids"].append(seg_row[sid])
        else:
            fields.append({"key": FIELD_MAP.get(cat, cat), "source_key": cat, "text": value, "segment_ids": ids})
    for item in items.values():
        for sub in item["sub_items"]:
            sub["attributes"]["source_sub_group_id"] = sub["attributes"].pop("_sub_group_id")

    regions = []
    if gt.get("roi"):
        regions.append({"label": "receipt", "polygon": quad_to_polygon(gt["roi"])})
    for group in gt.get("dontcare", []) or []:
        for q in group:
            regions.append({"label": "dontcare", "polygon": quad_to_polygon(q)})

    layers = {
        "text": None,
        "segments": {"coverage": "complete", "granularity": "word", "data": segments,
                     "note": "all text except regions labelled dontcare"},
        "rows": {"coverage": "complete", "data": rows,
                 "note": "from CORD row_id; separator rows (repeating_symbol) not included"},
        "items": {"coverage": "complete", "data": list(items.values())},
        "fields": {"coverage": "complete", "keys_annotated": None, "data": fields,
                   "note": "all CORD sub_total.* and total.* categories present on the receipt"},
        "regions": {"coverage": "complete", "data": regions},
    }
    return {"layers": layers, "original": {"ground_truth": gt}}, flags


SPEC = BenchmarkSpec(
    name="cord",
    repo="naver-clova-ix/cord-v2",
    revision="7f0115a4b758a71d6473b8d085751692da2fef98",
    license="CC-BY-4.0",
    license_url="https://creativecommons.org/licenses/by/4.0/",
    attribution=(
        "CORD: A Consolidated Receipt Dataset for Post-OCR Parsing, Park et al., Document Intelligence Workshop "
        "at NeurIPS 2019; https://github.com/clovaai/cord and https://huggingface.co/datasets/naver-clova-ix/cord-v2. "
        "Changes here: format conversion only."
    ),
    files={
        "validation": "data/validation-00000-of-00001-cc3c5779fe22e8ca.parquet",
        "test": "data/test-00000-of-00001-9c204eb3f4e11791.parquet",
    },
    split_map={"validation": "dev", "test": "test"},
    per_split={"validation": 15, "test": 15},
    image_column="image",
    convert=convert,
    original_id=lambda row, split, index: f"{split}:{json.loads(row['ground_truth'])['meta']['image_id']}",
    notes=[
        "Indonesian receipts (shops, restaurants, cafes); prices in rupiah. Not grocery-specific.",
        "Dev comes from the CORD validation split (100 rows) rather than train (800 rows, 1.8 GB), to keep the "
        "download small; both are non-test splits.",
        "The HF dataset card has no description, only `license: cc-by-4.0`.",
        "Annotation values are kept as printed (e.g. '60.000' is sixty thousand rupiah); nothing is parsed.",
    ],
)
