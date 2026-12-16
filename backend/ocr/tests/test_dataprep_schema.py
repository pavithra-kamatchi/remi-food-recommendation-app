"""Annotation schema (ocr/dataprep/schema.py) and the labelling templates."""

import json

import pytest

from ocr.dataprep.common import ANN_DIR
from ocr.dataprep.schema import validate_record

from ocr.tests.dataprep_helpers import minimal_record, segments_layer


def test_minimal_record_with_no_layers_is_valid():
    assert validate_record(minimal_record()) == []


def test_null_layer_means_not_annotated_and_empty_list_means_none_present():
    rec = minimal_record(layers={"segments": None, "items": {"coverage": "complete", "data": []}})
    assert validate_record(rec) == []


@pytest.mark.parametrize("mutate, expected", [
    (lambda r: r.update(split="train"), "split must be one of"),
    (lambda r: r.update(track="other"), "track must be one of"),
    (lambda r: r.update(group_id=""), "group_id"),
    (lambda r: r["image"].update(sha256="abc"), "sha256"),
    (lambda r: r["source"].pop("license"), "source.license"),
    (lambda r: r["layers"].update(bogus={}), "unknown layers"),
    (lambda r: r.update(kind="packaging"), "packaging records must use track"),
])
def test_structural_errors_are_reported(mutate, expected):
    rec = minimal_record()
    mutate(rec)
    errs = validate_record(rec)
    assert any(expected in e for e in errs), errs


def test_layer_needs_coverage():
    rec = minimal_record(layers={"segments": {**segments_layer(), "coverage": "most"}})
    assert any("coverage" in e for e in validate_record(rec))


def test_cross_references_between_layers_are_checked():
    rec = minimal_record(layers={
        "segments": segments_layer(2),
        "rows": {"coverage": "complete", "data": [{"id": "r0", "segment_ids": ["s0", "s9"], "role": "item"}]},
        "items": {"coverage": "complete", "data": [{"id": "i0", "row_ids": ["r7"], "segment_ids": ["s1"]}]},
    })
    errs = validate_record(rec)
    assert any("'s9' not in layers.segments" in e for e in errs)
    assert any("'r7' not in layers.rows" in e for e in errs)
    assert not any("'s1'" in e for e in errs)


def test_duplicate_ids_within_a_layer_are_rejected():
    seg = segments_layer(2)
    seg["data"][1]["id"] = "s0"
    assert any("duplicate id" in e for e in validate_record(minimal_record(layers={"segments": seg})))


def test_bounds_are_only_checked_when_asked():
    seg = segments_layer(1)
    seg["data"][0]["polygon"] = [[0, 0], [150, 0], [150, 5], [0, 5]]  # image is 100 px wide
    rec = minimal_record(layers={"segments": seg})
    assert validate_record(rec) == []
    assert any("outside image" in e for e in validate_record(rec, bounds_tolerance=2))


def test_dates_layer_rules():
    good = {"id": "d0", "polygon": None, "text": "EXP 06/27", "date": "2027-06", "type": "expires",
            "is_expiration": True}
    rec = minimal_record(kind="packaging", track="packaging",
                         layers={"dates": {"coverage": "complete", "data": [good]}})
    assert validate_record(rec) == []
    for bad, msg in [({"date": "06/2027"}, "date must be"), ({"date": "2027-13"}, "date must be"),
                     ({"type": "expiry"}, "type must be"), ({"is_expiration": None}, "is_expiration")]:
        r = minimal_record(kind="packaging", track="packaging",
                           layers={"dates": {"coverage": "complete", "data": [{**good, **bad}]}})
        assert any(msg in e for e in validate_record(r)), bad
    receipt = minimal_record(layers={"dates": {"coverage": "complete", "data": [good]}})
    assert any("only for packaging" in e for e in validate_record(receipt))


@pytest.mark.parametrize("name", ["receipt", "packaging"])
def test_templates_are_valid_before_and_after_finalising(name):
    rec = json.loads((ANN_DIR / "templates" / f"{name}.template.json").read_text())
    assert validate_record(rec, allow_unfinalized=True) == []
    # without the finalise step the record is incomplete...
    assert validate_record(rec) != []
    # ...and becomes valid once split and image facts are filled in
    rec["split"] = "dev"
    rec["image"].update(sha256="0" * 64, width=10, height=10, format="JPEG")
    assert validate_record(rec) == []
