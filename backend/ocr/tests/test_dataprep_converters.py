"""Converters from each source format to the internal format. Offline, on SYNTHETIC inputs
shaped like the real sources (field names and nesting as observed in the actual data)."""

import json
import math

import pytest

from ocr.dataprep import cord, sroie, uniquedata
from ocr.dataprep.common import rotated_rect_to_polygon, stable_order
from ocr.dataprep.pipeline import base_record
from ocr.dataprep.schema import validate_record

IMAGE = {"file": "data/x.jpg", "sha256": "0" * 64, "width": 400, "height": 600, "format": "JPEG",
         "exif_orientation": None, "dhash": "0" * 16}


def as_record(content, flags=(), meta=None, track="benchmark"):
    return base_record(sample_id="t-0", kind="receipt", track=track, split="dev", group_id="g", image=dict(IMAGE),
                       source={"dataset": "t", "license": "x"}, layers=content["layers"], original=content["original"],
                       flags=flags, meta=meta)


# --- SROIE -------------------------------------------------------------------------------------------------------

SROIE_ROW = {
    "image": {"bytes": b"", "path": "X1.jpg"}, "key": "X1", "image_size": {"width": 400, "height": 600},
    "entities": {"company": "SHOP SDN BHD", "date": "01/02/2018", "address": "1 JALAN", "total": "9.00"},
    "words": ["SHOP SDN BHD", "TOTAL:", "9.00"],
    "bboxes": [[10, 10, 200, 30], [10, 500, 80, 520], [300, 500, 350, 520]],
}


def test_sroie_conversion():
    content, flags = sroie.convert(SROIE_ROW, image=IMAGE)
    L = content["layers"]
    assert flags == []
    assert [s["text"] for s in L["segments"]["data"]] == SROIE_ROW["words"]
    assert L["segments"]["data"][0]["polygon"] == [[10, 10], [200, 10], [200, 30], [10, 30]]
    assert L["text"]["value"] == "SHOP SDN BHD\nTOTAL:\n9.00"
    assert {f["key"]: f["text"] for f in L["fields"]["data"]} == {
        "store_name": "SHOP SDN BHD", "date": "01/02/2018", "address": "1 JALAN", "total": "9.00"}
    assert L["rows"] is None and L["items"] is None  # SROIE has neither: not fabricated
    assert content["original"]["words"] == SROIE_ROW["words"] and content["original"]["bboxes"] == SROIE_ROW["bboxes"]
    assert validate_record(as_record(content, flags)) == []


def test_sroie_flags_size_mismatch_and_rejects_misaligned_words():
    _, flags = sroie.convert({**SROIE_ROW, "image_size": {"width": 1, "height": 1}}, image=IMAGE)
    assert "annotation_size_mismatch" in flags
    with pytest.raises(ValueError):
        sroie.convert({**SROIE_ROW, "words": ["only one"]}, image=IMAGE)


# --- CORD --------------------------------------------------------------------------------------------------------

def _q(x1, y1, x2, y2):
    return {"x1": x1, "y1": y1, "x2": x2, "y2": y1, "x3": x2, "y3": y2, "x4": x1, "y4": y2}


def _w(text, quad, row, is_key=0):
    return {"quad": quad, "text": text, "row_id": row, "is_key": is_key}


CORD_GT = {
    "gt_parse": {"menu": [{"nm": "NASI GORENG", "cnt": "2", "price": "50.000", "sub": {"nm": "EXTRA EGG"}}],
                 "total": {"total_price": "50.000"}},
    "meta": {"version": "2.0.0", "split": "validation", "image_id": 7, "image_size": {"width": 400, "height": 600}},
    "valid_line": [
        {"category": "menu.nm", "group_id": 3, "sub_group_id": 0,
         "words": [_w("NASI", _q(50, 100, 90, 115), 11), _w("GORENG", _q(95, 100, 150, 115), 11)]},
        {"category": "menu.cnt", "group_id": 3, "sub_group_id": 0, "words": [_w("2", _q(20, 100, 30, 115), 11)]},
        {"category": "menu.price", "group_id": 3, "sub_group_id": 0, "words": [_w("50.000", _q(300, 100, 360, 115), 11)]},
        {"category": "menu.sub.nm", "group_id": 3, "sub_group_id": 1,
         "words": [_w("EXTRA", _q(60, 120, 100, 135), 12), _w("EGG", _q(105, 120, 140, 135), 12)]},
        {"category": "total.total_price", "group_id": 9, "sub_group_id": 0,
         "words": [_w("TOTAL", _q(20, 300, 80, 315), 20, is_key=1), _w("50.000", _q(300, 300, 360, 315), 20)]},
    ],
    "roi": _q(5, 5, 395, 595),
    "repeating_symbol": [[{"quad": _q(20, 200, 380, 205), "text": "-----"}]],
    "dontcare": [[_q(20, 400, 100, 420)]],
}


def test_cord_conversion():
    content, flags = cord.convert({"ground_truth": json.dumps(CORD_GT)}, image=IMAGE)
    L = content["layers"]
    assert flags == []
    segs = L["segments"]["data"]
    assert len(segs) == 9  # 8 words + 1 separator
    assert segs[-1]["label"] == "repeating_symbol"
    assert [s["is_key"] for s in segs[:8]].count(True) == 1
    # rows from CORD row_id, top to bottom, words left to right
    assert [r["text"] for r in L["rows"]["data"]] == ["2 NASI GORENG 50.000", "EXTRA EGG", "TOTAL 50.000"]
    (item,) = L["items"]["data"]
    assert item["name_raw"] == "NASI GORENG"
    assert item["quantity"] == {"text": "2", "value": None, "unit": None, "explicit": None}  # not parsed
    assert item["line_total_text"] == "50.000"
    assert item["sub_items"][0]["name_raw"] == "EXTRA EGG"
    assert item["row_ids"] == ["r0", "r1"]
    # key words ("TOTAL") are excluded from the value, as in gt_parse
    assert L["fields"]["data"] == [{"key": "total", "source_key": "total.total_price", "text": "50.000",
                                    "segment_ids": ["s6", "s7"]}]
    assert [r["label"] for r in L["regions"]["data"]] == ["receipt", "dontcare"]
    assert L["text"] is None
    assert content["original"]["ground_truth"] == CORD_GT
    assert validate_record(as_record(content, flags)) == []


def test_cord_flags_size_mismatch():
    gt = json.loads(json.dumps(CORD_GT))
    gt["meta"]["image_size"] = {"width": 1, "height": 1}
    _, flags = cord.convert({"ground_truth": json.dumps(gt)}, image=IMAGE)
    assert flags == ["annotation_size_mismatch"]


# --- UniqueData (CVAT XML) ---------------------------------------------------------------------------------------

CVAT_XML = b"""<?xml version="1.0" encoding="utf-8"?>
<annotations><version>1.1</version>
  <image id="3" name="images/3.jpg" width="400" height="600">
    <polygon label="receipt" source="manual" occluded="0" points="10.0,10.0;390.0,12.0;385.0,590.0;12.0,588.0" z_order="0"></polygon>
    <box label="shop" source="manual" occluded="0" xtl="100.00" ytl="20.00" xbr="300.00" ybr="50.00" z_order="0">
      <attribute name="text">Waalmart</attribute></box>
    <box label="item" source="manual" occluded="0" xtl="50.00" ytl="100.00" xbr="350.00" ybr="120.00" rotation="2.00" z_order="0">
      <attribute name="text">MILK 001 2.98 N</attribute></box>
    <box label="total" source="manual" occluded="0" xtl="200.00" ytl="300.00" xbr="350.00" ybr="320.00" z_order="0">
      <attribute name="text">TOTAL 2.98</attribute></box>
  </image>
</annotations>"""


def test_uniquedata_conversion():
    ann = uniquedata.parse_cvat(CVAT_XML)[3]
    content, flags, meta = uniquedata.convert(ann, image=IMAGE)
    L = content["layers"]
    assert flags == [] and meta == {"store_chain": "walmart"}  # source typo "Waalmart" mapped to the chain
    assert [s["text"] for s in L["segments"]["data"]] == ["Waalmart", "MILK 001 2.98 N", "TOTAL 2.98"]
    assert L["segments"]["coverage"] == "partial"
    (item,) = L["items"]["data"]
    assert item["text_raw"] == "MILK 001 2.98 N"
    # the source does not separate name / quantity / price, so neither do we
    assert item["name_raw"] is None and item["quantity"] is None and item["line_total_text"] is None
    assert [r["role"] for r in L["rows"]["data"]] == ["store", "item", "total"]
    assert {f["key"] for f in L["fields"]["data"]} == {"store_name", "total_line"}
    assert L["regions"]["data"][0]["label"] == "receipt"
    assert content["original"]["cvat_image"] == ann
    assert validate_record(as_record(content, flags, meta, track="grocery")) == []


def test_uniquedata_flags_extension_mismatch_and_refuses_missing_text():
    ann = uniquedata.parse_cvat(CVAT_XML)[3]
    _, flags, _ = uniquedata.convert(ann, image={**IMAGE, "format": "WEBP"})
    assert "file_extension_mismatch" in flags
    broken = uniquedata.parse_cvat(CVAT_XML.replace(b'<attribute name="text">TOTAL 2.98</attribute>', b""))[3]
    with pytest.raises(ValueError, match="not fabricating"):
        uniquedata.convert(broken, image=IMAGE)


def test_store_chain_unknown_is_explicit():
    assert uniquedata.store_chain("Corner Deli") == "unknown:cornerdeli"
    assert uniquedata.store_chain(None) == "unknown"


# --- geometry and determinism ------------------------------------------------------------------------------------

def test_rotated_rect_polygon():
    assert rotated_rect_to_polygon(0, 0, 10, 2, 0) == [[0, 0], [10, 0], [10, 2], [0, 2]]
    p = rotated_rect_to_polygon(0, 0, 10, 2, 90)  # clockwise on screen: top-left corner moves to the top-right
    assert p == [[6.0, -4.0], [6.0, 6.0], [4.0, 6.0], [4.0, -4.0]]
    q = rotated_rect_to_polygon(100, 50, 300, 90, 7.5)
    side = lambda a, b: math.dist(q[a], q[b])
    assert side(0, 1) == pytest.approx(200, abs=0.02) and side(1, 2) == pytest.approx(40, abs=0.02)
    assert sum(x for x, _ in q) / 4 == pytest.approx(200) and sum(y for _, y in q) / 4 == pytest.approx(70)


def test_stable_order_is_deterministic_and_input_order_independent():
    a = stable_order(range(50), "s")
    assert a == stable_order(list(reversed(range(50))), "s")
    assert sorted(a) == list(range(50)) and a != list(range(50))
    assert stable_order(range(50), "other") != a
