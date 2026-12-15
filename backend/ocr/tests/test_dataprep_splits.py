"""Split integrity: no group or duplicate crosses dev/test, benchmark test splits are preserved,
and split assignment is deterministic and frozen."""

import itertools
import json

import pytest

from ocr.dataprep import selfcollected, uniquedata, verify
from ocr.dataprep.common import ANN_DIR, hamming_hex
from ocr.dataprep.dedup import NEAR_DUP_DHASH

from ocr.tests.dataprep_helpers import fake_sha, minimal_record


# --- the checker itself, on synthetic records --------------------------------------------------------------------

def write_dataset(root, kind_dir, dataset, records, manifest=True):
    d = root / kind_dir / dataset
    d.mkdir(parents=True)
    for r in records:
        (d / f"{r['id']}.json").write_text(json.dumps(r))
    if manifest:
        (d / "manifest.json").write_text(json.dumps({"samples": [
            {"id": r["id"], "split": r["split"], "group_id": r["group_id"], "image_sha256": r["image"]["sha256"]}
            for r in records]}))


def run(tmp_path):
    return verify.verify(ann_root=tmp_path, check_images=False)


def test_clean_data_passes(tmp_path):
    write_dataset(tmp_path, "receipts", "self", [
        minimal_record("a", split="dev", dhash="0000000000000000"),
        minimal_record("b", split="test", dhash="ffffffffffffffff"),
    ])
    rep = run(tmp_path)
    assert rep["ok"], rep["errors"]


def test_group_on_both_sides_fails(tmp_path):
    write_dataset(tmp_path, "receipts", "self", [
        minimal_record("a", split="dev", group="trip-1", dhash="0000000000000000"),
        minimal_record("b", split="test", group="trip-1", dhash="ffffffffffffffff"),
    ])
    assert any("both dev and test" in e for e in run(tmp_path)["errors"])


def test_identical_file_across_splits_fails_even_across_datasets(tmp_path):
    same = fake_sha("same-image")
    write_dataset(tmp_path, "receipts", "self", [minimal_record("a", split="dev", sha=same, dhash="0000000000000000")])
    write_dataset(tmp_path, "receipts", "uniquedata", [
        minimal_record("b", split="test", sha=same, dataset="uniquedata", dhash="ffffffffffffffff")])
    errs = run(tmp_path)["errors"]
    assert any("across dev/test" in e and "identical_file" in e for e in errs), errs


def test_near_identical_pixels_across_splits_fails(tmp_path):
    write_dataset(tmp_path, "receipts", "self", [
        minimal_record("a", split="dev", dhash="00000000000000ff"),
        minimal_record("b", split="test", dhash="00000000000000fe"),  # 1 bit apart
    ])
    assert any("near_identical_pixels" in e for e in run(tmp_path)["errors"])


def test_same_content_across_splits_fails(tmp_path):
    fields = {"coverage": "complete", "data": [{"key": "store_name", "text": "SHOP"}, {"key": "total", "text": "9.99"}]}
    write_dataset(tmp_path, "receipts", "self", [
        minimal_record("a", split="dev", dhash="0000000000000000", layers={"fields": fields}),
        minimal_record("b", split="test", dhash="ffffffffffffffff", layers={"fields": fields}),
    ])
    assert any("same_content" in e for e in run(tmp_path)["errors"])


def test_benchmark_test_sample_moved_to_dev_fails(tmp_path):
    write_dataset(tmp_path, "receipts", "sroie", [
        minimal_record("s", split="dev", dataset="sroie", track="benchmark", original_split="test")])
    assert any("must be preserved" in e for e in run(tmp_path)["errors"])


def test_wrong_track_fails(tmp_path):
    write_dataset(tmp_path, "receipts", "cord", [
        minimal_record("c", split="dev", dataset="cord", track="grocery", original_split="validation")])
    assert any("expected 'benchmark'" in e for e in run(tmp_path)["errors"])


def test_manifest_disagreement_fails(tmp_path):
    r = minimal_record("a", split="dev")
    write_dataset(tmp_path, "receipts", "self", [r])
    m = tmp_path / "receipts" / "self" / "manifest.json"
    data = json.loads(m.read_text())
    data["samples"][0]["split"] = "test"
    data["samples"].append({"id": "ghost", "split": "dev", "group_id": "g", "image_sha256": fake_sha("g")})
    m.write_text(json.dumps(data))
    errs = run(tmp_path)["errors"]
    assert any("manifest split='test'" in e for e in errs)
    assert any("ghost" in e for e in errs)


def test_records_without_manifest_fail(tmp_path):
    write_dataset(tmp_path, "receipts", "self", [minimal_record("a")], manifest=False)
    assert any("without a manifest" in e for e in run(tmp_path)["errors"])


# --- split assignment rules --------------------------------------------------------------------------------------

def test_uniquedata_split_assignment_is_deterministic_and_stratified():
    chains = {f"g{i}": "walmart" for i in range(12)} | {"w1": "whole_foods", "w2": "whole_foods"} | {
        "t": "trader_joes", "c": "costco", "k": "winco", "s": "spar"}
    a = uniquedata.assign_splits(chains)
    assert a == uniquedata.assign_splits(dict(reversed(list(chains.items()))))
    walmart = [a[g] for g in chains if chains[g] == "walmart"]
    assert walmart.count("test") == round(0.4 * 12)
    assert sorted(a[g] for g in ("w1", "w2")) == ["dev", "test"]
    singles = [a[g] for g in ("t", "c", "k", "s")]
    assert singles.count("test") == 2  # some chains appear only in test: unseen-layout check


def test_self_split_assignment_never_moves_frozen_groups():
    first = selfcollected.assign_new_groups({}, [f"receipt-{i}" for i in range(10)])
    assert sum(v == "test" for v in first.values()) == 4
    later = selfcollected.assign_new_groups(first, [f"receipt-{i}" for i in range(15)])
    assert all(later[g] == s for g, s in first.items())
    assert 5 <= sum(v == "test" for v in later.values()) <= 7
    # a hand-edited frozen file is respected exactly (it is the source of truth)
    assert selfcollected.assign_new_groups({"x": "test"}, ["x"]) == {"x": "test"}


# --- the committed manifests (offline: no images needed) ---------------------------------------------------------

def committed_manifests():
    return {p.parent.name: json.loads(p.read_text()) for p in sorted(ANN_DIR.glob("*/*/manifest.json"))}


MANIFESTS = committed_manifests()
needs_manifests = pytest.mark.skipif(not MANIFESTS, reason="no prepared datasets (run python -m ocr.dataprep all)")


@needs_manifests
def test_committed_manifests_keep_groups_and_duplicates_on_one_side():
    samples = [s for m in MANIFESTS.values() for s in m["samples"]]
    side = {}
    for s in samples:
        assert side.setdefault(s["group_id"], s["split"]) == s["split"], s["group_id"]
    shas = [s["image_sha256"] for s in samples]
    assert len(shas) == len(set(shas)), "the same image file appears twice"
    for a, b in itertools.combinations(samples, 2):
        if a["split"] != b["split"] and a.get("image_dhash") and b.get("image_dhash"):
            d = hamming_hex(a["image_dhash"], b["image_dhash"])
            assert d is None or d > NEAR_DUP_DHASH, (a["id"], b["id"])


@needs_manifests
@pytest.mark.parametrize("dataset", ["sroie", "cord"])
def test_committed_benchmark_manifests_preserve_source_splits(dataset):
    if dataset not in MANIFESTS:
        pytest.skip(f"{dataset} not prepared")
    m = MANIFESTS[dataset]
    split_map = m["selection"]["split_map"]
    assert split_map["test"] == "test" and all(v == "dev" for k, v in split_map.items() if k != "test")
    for s in m["samples"]:
        assert s["split"] == split_map[s["original_split"]], s["id"]
    for src_split, n in m["selection"]["per_source_split"].items():
        assert sum(s["original_split"] == src_split for s in m["samples"]) == n
    assert len(m["source"]["revision"]) == 40  # pinned commit sha, not a branch name


@needs_manifests
def test_committed_uniquedata_manifest_excludes_curated_and_duplicate_images():
    if "uniquedata" not in MANIFESTS:
        pytest.skip("uniquedata not prepared")
    m = MANIFESTS["uniquedata"]
    excluded = {e["original_index"] for e in m["excluded"]}
    assert {6, 16} <= excluded
    used = {s["original_index"] for s in m["samples"]}
    assert not used & excluded
    assert len(used) + len(excluded) == m["source"]["rows_per_source_split"]["train"]


# --- the prepared data on this machine (skipped where nothing has been prepared) ---------------------------------

@pytest.mark.skipif(not any(ANN_DIR.glob("*/*/*-*.json")), reason="no prepared annotation files on this machine")
def test_prepared_data_passes_full_verification():
    rep = verify.verify()
    assert rep["ok"], "\n".join(rep["errors"])


# --- finalising hand-labelled data, end to end in a temporary folder ---------------------------------------------

def test_self_finalize_end_to_end(tmp_path, monkeypatch):
    from PIL import Image

    from ocr.dataprep import common

    ocr_dir, ann_dir = tmp_path, tmp_path / "annotations"
    for mod in (common, selfcollected):
        monkeypatch.setattr(mod, "OCR_DIR", ocr_dir, raising=False)
    monkeypatch.setattr(selfcollected, "ANN_DIR", ann_dir)
    template = json.loads((ANN_DIR / "templates" / "receipt.template.json").read_text())
    img_dir = ocr_dir / "data" / "receipts" / "self" / "images"
    img_dir.mkdir(parents=True)
    rec_dir = ann_dir / "receipts" / "self"
    rec_dir.mkdir(parents=True)

    def add(rid, group, colour, layers=None):
        Image.new("RGB", (64, 96), colour).save(img_dir / f"{rid}.jpg")
        rec = json.loads(json.dumps(template))
        rec.update(id=rid, group_id=group)
        rec["image"]["file"] = f"data/receipts/self/images/{rid}.jpg"
        rec["layers"] = layers or {}
        (rec_dir / f"{rid}.json").write_text(json.dumps(rec))

    # distinct synthetic images (seeded noise), so neither file hashes nor dhashes coincide
    import random

    for i, g in enumerate(["receipt-1", "receipt-1", "receipt-2", "receipt-3", "receipt-4"]):
        add(f"self-r-000{i}", g, (40 * i, 0, 0))
        rng = random.Random(i)
        noise = bytes(rng.randrange(256) for _ in range(16 * 24))
        Image.frombytes("L", (16, 24), noise).resize((64, 96)).convert("RGB").save(img_dir / f"self-r-000{i}.png")
        rec_path = rec_dir / f"self-r-000{i}.json"
        rec = json.loads(rec_path.read_text())
        rec["image"]["file"] = f"data/receipts/self/images/self-r-000{i}.png"
        rec_path.write_text(json.dumps(rec))
    selfcollected.finalize("receipts", log=lambda *_: None)
    recs = {p.stem: json.loads(p.read_text()) for p in rec_dir.glob("self-r-*.json")}
    assert all(r["split"] in ("dev", "test") and len(r["image"]["sha256"]) == 64 for r in recs.values())
    assert recs["self-r-0000"]["split"] == recs["self-r-0001"]["split"]  # same physical receipt, same side
    frozen = json.loads((rec_dir / "splits.json").read_text())["groups"]
    assert set(frozen) == {"receipt-1", "receipt-2", "receipt-3", "receipt-4"}
    assert json.loads((rec_dir / "manifest.json").read_text())["samples"][0]["id"] == "self-r-0000"

    # re-running changes nothing
    selfcollected.finalize("receipts", log=lambda *_: None)
    assert json.loads((rec_dir / "splits.json").read_text())["groups"] == frozen

    # a byte-identical photo filed under another group is refused
    (img_dir / "self-r-0009.png").write_bytes((img_dir / "self-r-0002.png").read_bytes())
    add_rec = json.loads((rec_dir / "self-r-0002.json").read_text())
    add_rec.update(id="self-r-0009", group_id="receipt-9", split=None)
    add_rec["image"] = {"file": "data/receipts/self/images/self-r-0009.png"}
    (rec_dir / "self-r-0009.json").write_text(json.dumps(add_rec))
    with pytest.raises(ValueError, match="same receipt"):
        selfcollected.finalize("receipts", log=lambda *_: None)
