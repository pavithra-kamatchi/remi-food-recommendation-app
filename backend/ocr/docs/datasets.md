# OCR datasets: sources, format, splits

Status: prepared 2026-12-08 (Phase 3). This supersedes the schema and split
proposals in [`dataset_investigation.md`](dataset_investigation.md).
ExpressExpense is no longer used.

## 1. Sources

| Dataset | Track | Licence (verified) | Pinned revision | Source splits | Our subset |
| --- | --- | --- | --- | --- | --- |
| [SROIE](https://huggingface.co/datasets/jsdnrs/ICDAR2019-SROIE) (ICDAR 2019, HF edition by jsdnrs) | benchmark | CC-BY-4.0 (dataset card, `LICENSE`, `NOTICE`) | `bffe40c2…` | train 626 / test 361 | 30: dev 15 (from train), test 15 (from test) |
| [CORD v2](https://huggingface.co/datasets/naver-clova-ix/cord-v2) | benchmark | CC-BY-4.0 (dataset card metadata only; the card has no other text) | `7f0115a4…` | train 800 / validation 100 / test 100 | 30: dev 15 (from validation), test 15 (from test) |
| [UniqueData receipts](https://huggingface.co/datasets/UniqueData/ocr-receipts-text-detection) | grocery | CC BY-NC-ND 4.0 | `35eeaa82…` | one `train` split of 20 | 18 usable (dev 10, test 8) |
| Our grocery receipts | grocery | team-internal | n/a | n/a | not collected yet (target 10–15) |
| Our expiration labels | packaging | team-internal | n/a | n/a | not collected yet (target 15–20) |

Full revisions, source files, attribution text and row counts are in each
`annotations/receipts/<dataset>/manifest.json`.

**Licensing consequences.** CC-BY (SROIE, CORD) allows redistribution with
attribution. We still keep the images and converted records out of git:
transcriptions contain people's names (SROIE) and images are large. UniqueData's
NoDerivatives clause plus our public repository means nothing derived from it
may be committed. Only manifests (ids, hashes, splits) are committed for any dataset.

**Accessibility.** All three are public and ungated. SROIE and CORD are read
from their Parquet files at the pinned revision. Only the row groups holding
selected rows are downloaded, but those groups are large: CORD's validation
and test files are each a single row group of about 450 MB. The first run
therefore downloads about 1–1.5 GB in total. Later runs reuse local images
whose sha256 matches the manifest and only re-read the small annotation columns.
The HF dataset viewer was used for inspection only. Its image URLs serve
re-compressed copies (the SROIE sample checked was 49,890 bytes against the
original's 98,070), so they are not used.

## 2. What each source annotates

| | SROIE | CORD | UniqueData |
| --- | --- | --- | --- |
| Content | Malaysian receipts, 2016–2018, scanned, RM | Indonesian shop/restaurant receipts, phone photos, rupiah | US grocery receipts (13 Walmart …), phone photos, USD |
| `segments` | text regions + axis-aligned box, complete | words + 4-point quad, complete except `dontcare` areas | item/store/date/total **lines** only (box + rotation), partial |
| `rows` | – (not annotated) | from CORD `row_id`, complete | one per box, partial |
| `items` | – | name, count, unit price, price, sub-items (verbatim) | whole line text only (`text_raw`); name/qty/price not separated |
| `fields` | company, date, address, total | subtotal, tax, total, cash, change, … | store name, date-time line, total line |
| `regions` | – | receipt outline (`roi`), `dontcare` | receipt outline |
| `text` | derived from segments (source order) | – | – |
| Quirks | upper-cased text; HF edition adds 14 test receipts (card says 347 test, Parquet has 361) | values as printed, e.g. `60.000` = 60,000 rupiah | 3 files have a wrong extension (WebP/PNG named `.jpg`); one typo "Waalmart" |

Nothing is parsed or inferred: quantities and prices stay as printed text. A
layer the source does not annotate is `null` and is never scored.

## 3. Internal format (schema 0.2)

Defined and validated in [`../dataprep/schema.py`](../dataprep/schema.py). One record per image:

```jsonc
{
  "schema_version": "0.2",
  "id": "cord-test-0042",
  "kind": "receipt",                 // or "packaging"
  "track": "benchmark",              // benchmark | grocery | packaging: reported separately
  "split": "test",                   // dev | test
  "group_id": "cord:test:42",        // one physical receipt/product; never split across dev/test
  "source": {"dataset", "name", "url", "revision", "file", "original_split",
             "original_index", "original_id", "license", "license_url", "attribution"},
  "image": {"file", "sha256", "width", "height", "format", "exif_orientation", "dhash"},
  "meta": {"store_chain": "walmart"},            // optional, free-form
  "flags": ["file_extension_mismatch"],
  "layers": {                                     // each null = not annotated
    "text":     {"coverage", "value", "derived_from"},
    "segments": {"coverage", "granularity", "data": [{"id", "polygon", "text", ...}]},
    "rows":     {"coverage", "data": [{"id", "segment_ids", "text", "role"}]},
    "items":    {"coverage", "data": [{"id", "row_ids", "segment_ids", "text_raw", "name_raw",
                                       "quantity": {"text", "value", "unit", "explicit"},
                                       "unit_price_text", "line_total_text", "status", "sub_items"}]},
    "fields":   {"coverage", "keys_annotated", "data": [{"key", "source_key", "text"}]},
    "regions":  {"coverage", "data": [{"label", "polygon"}]},
    "dates":    {"coverage", "data": [...]}      // packaging only
  },
  "original": { /* the source annotation, verbatim */ }
}
```

- `coverage` is `complete`, `partial` or `unknown`. `null` means not
  annotated; `[]` means annotated, and there are none.
- Polygons are pixels in the stored image (EXIF orientation not applied: no
  prepared image has an EXIF rotation), 4 points, clockwise from the top-left.
  UniqueData's rotated rectangles are converted exactly. This was checked visually.
- Extra source attributes stay on each entry (CORD `label`, `is_key`, `row_id`;
  UniqueData `label`), and the whole source annotation is kept in `original`.
- Changes from the 0.1 proposal: layers wrap their list in `{coverage, data}`;
  values are verbatim strings; `fields`, `regions`, `text` and `meta` were
  added; polygons on hand-labelled rows and dates are optional.

## 4. Splits

| Rule | How it is enforced |
| --- | --- |
| Benchmark test splits are preserved: source `test` → our `test`; `train`/`validation` → `dev` | `hf_benchmark.prepare`; `verify` fails otherwise |
| Reproducible selection: rows taken in a fixed pseudo-random order (sha256 of a fixed seed + split + row index), test first | `common.stable_order`; result frozen in the manifest |
| A dev candidate duplicating any selected sample is skipped; test is never changed | `hf_benchmark.prepare` |
| One physical receipt or product = one `group_id`, entirely in dev or entirely in test | `verify`: a group on both sides fails |
| No duplicate across dev/test, checked across **all** datasets: identical file, near-identical pixels (16×16 dHash ≤ 12 of 256 bits), or same transcribed content | `dedup.duplicate_pairs` in `verify` |
| UniqueData (no usable source split): byte-identical copies dropped; per chain 40% of groups to test; single-image chains alternate, so some layouts appear only in test | `uniquedata.assign_splits` |
| Our own photos: 40% of groups to test, assigned once and frozen in `splits.json` | `selfcollected.assign_new_groups` |
| Splits are frozen: re-runs reuse the manifest and fail if an image's sha256 changed. `--reselect` only before anyone has looked at test data | `pipeline.check_frozen` |

## 5. Usage

```
cd backend && source .venv/bin/activate
python -m ocr.dataprep all       # or: sroie | cord | uniquedata | benchmarks
python -m ocr.dataprep self      # after labelling our own photos (annotations/LABELING.md)
python -m ocr.dataprep verify
pytest
```

## 6. Verification results

Run on 2026-12-08 after preparing all three datasets:

| Check | Result |
| --- | --- |
| `python -m ocr.dataprep verify` | **78 records, 0 errors, 0 warnings** (SROIE 15/15, CORD 15/15, UniqueData 10/8 dev/test; 78 groups) |
| `pytest` (backend/) | **50 passed**, 0 skipped: 8 environment, 16 schema, 9 converter, 17 split-integrity tests |
| CORD conversion cross-check | item names equal CORD's own `gt_parse` names on all 30 records |
| UniqueData polygons | rotated boxes drawn on the most-rotated images line up with the text |
| Frozen re-run | CORD re-run from its manifest: annotations re-read, images reused, hashes unchanged |
| What git would add | code, docs, templates and 3 manifests (296 KB). No images or converted records |

Duplicate handling, as recorded in the manifests:

- **UniqueData 7 / 16:** byte-identical images. 16 is excluded. The two source
  annotations differ (box positions, and the date box marks a different printed
  timestamp: `12:34:11` vs `12:34:04`), so 16's annotation is kept verbatim in
  `uniquedata-07.original.duplicate_cvat_images`.
- **UniqueData 6:** excluded (restaurant receipt from Jakarta, watermark).
- **CORD validation 44:** skipped from dev because its transcribed content
  matches test 93: same item, unit price, tax and total 17,999, though image
  sizes differ. It may be a re-photo of one receipt or two separate purchases.
  Skipping it is the conservative choice.
- **dHash calibration:** an initial 8×8 hash produced false duplicates between
  different SROIE scans: different stores at distance 2–3 of 64, all full-A4
  4961×7016 scans. It was replaced by 16×16. A re-encoded copy measures 0; the
  closest pair of different receipts among the 78 measures 17/256 (two
  UNIHAKKA receipts from different days). The threshold is 12; pairs 13–20 are
  listed for review (2 pairs, both confirmed different from their
  annotations). SROIE was re-selected after this change, before any use of its
  test data.

## 7. Known limitations and open issues

1. **Our own data is not collected yet.** The grocery track currently has only
   UniqueData (18 images, 8 test). Its labels are line-level only, so item
   names and quantities cannot be scored on it until someone separates them by
   hand. Quantity extraction can only be evaluated on our own receipts, and
   expiration-date extraction only on our own photos.
2. **UniqueData test is small and Walmart-heavy** (5 of 8 test images are
   Walmart). Report it per source and with counts, not as a single percentage.
3. **Benchmarks are not grocery.** SROIE is Malaysian (mostly retail and
   restaurants, scanned); CORD is Indonesian (mostly food and drink, phone
   photos). They measure general receipt OCR, not the US grocery task.
4. **CORD licence evidence is thin:** only the `license: cc-by-4.0` metadata on
   the HF card; the card has no text. The CORD GitHub repository states the
   same licence. That page was not re-checked in this phase.
5. **Duplicate detection only catches copies.** dHash and content matching
   find re-encoded files and receipts with identical transcriptions. A
   re-photo from another angle is caught only through `group_id`, so labellers
   must group photos of the same receipt by hand (LABELING.md).
6. **Hand labels have no boxes.** Our own receipts get text, rows, items and
   fields but no polygons, so text *detection* cannot be scored on them; only
   recognition and the later stages can.
7. **First run downloads about 1–1.5 GB** (large Parquet row groups); later runs reuse local images.
8. **New dependency:** `pyarrow` (dataset preparation only; reason in `backend/README.md`).
9. **Format inspection used two test rows** (CORD test row 0, plus the
   duplicate cross-checks above), reading annotation structure only. No
   parsing rules exist yet, so nothing has been tuned on test data.
