# Start here, Neha: OCR handoff

This page gets you from a fresh clone to scanning a receipt. It also tells you what the OCR pipeline gives you,
and what is left for the NLP side.

The full technical reference is [`docs/handoff.md`](docs/handoff.md). It covers the output schema, how much each
value can be trusted, review flags, recommended integration and known limitations. Read it after this page.

## 1. Get the code and set up

You need Python 3.13 and about 1.5 GB of disk space, most of it PyTorch.

```sh
git clone https://github.com/pavithra-kamatchi/remi-food-recommendation-app.git
cd remi-food-recommendation-app
git switch feature/ocr            # or main, once feature/ocr is merged
cd backend
python3.13 -m venv .venv          # macOS without 3.13: brew install python@3.13
source .venv/bin/activate         # Windows: .venv\Scripts\activate
pip install --upgrade pip
pip install -r ocr/requirements.txt
python -c "import easyocr; easyocr.Reader(['en'], gpu=False)"   # one-time ~100 MB model download to ~/.EasyOCR
pytest                            # tests that need datasets are skipped until the next step
python -m ocr.dataprep all        # optional: downloads SROIE, CORD and UniqueData into Git-ignored folders
```

Run every command from `backend/` with the virtual environment active. Once the datasets are prepared, all 338
tests should pass.

## 2. Scan a receipt

```sh
python -m ocr.scan path/to/receipt.jpg            # readable report
python -m ocr.scan path/to/receipt.jpg --json     # report, then the structured result
```

Each scan writes three files to `ocr/results/scans/<photo name>/`, which Git ignores:

- `<name>.scan.json` holds everything: OCR detections, rows, items, metadata and review flags.
- `<name>.rows.txt` lists the reconstructed rows with the role the parser gave each one.
- `<name>.scan.jpg` is the photo with the items outlined. A red outline means the item needs review.

OCR takes a few seconds per photo on CPU. Parsing takes about 10 ms.

## 3. Use it from code

```python
from ocr import pipeline
result = pipeline.run("receipt.jpg")      # keys: image, prediction, rows, parse, seconds
items = result["parse"]["items"]

# or, from rows you already have:
from ocr.rows import reconstruct
from ocr.parsing import parse
result = parse(reconstruct(prediction))
```

To read results from a program, read `<name>.scan.json` or call these functions. Don't parse the `--json`
output on stdout: it comes after the readable report.

## 4. What you get, and what is yours

For each purchased item, the pipeline gives you:

- the raw OCR text (`text_raw`, `description_raw`, `name_raw`);
- prices, purchased quantity or weight, package size and inventory quantity;
- per-field provenance: whether each value was observed, corrected, inferred or assumed, plus the original OCR
  text and source boxes;
- review flags.

It also gives store, date and totals metadata, and a receipt-level review flag.

**Your side (NLP):**

- product-name normalization and spelling repair;
- ingredient mapping;
- food classification. The current `food` field is a placeholder classifier: replace it.

Product names are never rewritten. `name_evidence.possible_misreads` gives **hints** only (for example, a word
one letter away from a known word); your normalizer should decide.

Read section 5 of [`docs/handoff.md`](docs/handoff.md) before wiring it in. It explains:

- when to trust a package size;
- what an assumed inventory quantity means;
- which discounts to subtract;
- how to handle items flagged for review.

## 5. Status

| Check | Status |
| --- | --- |
| Tests | 338 passing |
| Scanner and `pipeline.run` | Verified from a fresh process |
| JSON interface | Documented in `docs/handoff.md`; minor gaps listed below |
| Secrets, local paths, model weights, virtual environment, outputs | None committed |
| Receipt photos, hand transcriptions, dataset annotations | Not in Git (privacy and licences) |
| Held-out test split (38 receipts) | Never used during development; keep it for final evaluation only |

**Known small gaps (not blocking):**

1. `docs/handoff.md` doesn't list a few keys that are present in the output:
   - item: `item_id`, `features`, `score`;
   - receipt: `schema`, `algorithm`, `image`, `seconds`, `num_items`, `num_uncertain`, `num_review`;
   - store name: `row_id`.
2. `backend/README.md` still describes the backend as only "dataset preparation and baseline EasyOCR engine".
   It is now the full pipeline.
3. `scipy` is used directly but is pinned only in `requirements.txt`, not listed in `requirements.in`.
   Installing works.
4. `metadata.time.text` can keep a trailing space (`"10:52:41 "`). Strip it if you use it.

The main limitations are in section 8 of `docs/handoff.md`:

- only two of our own receipts were tested;
- receipt-level review flags are frequent;
- the `$`-as-digit fix covers dollar-style receipts only;
- name-misread hints catch only some errors.

## 6. Branches

`feature/ocr` is built on `feature/ui` (the iOS app). The plan is to merge `feature/ui` into `main` first, then
`feature/ocr`.

The iOS app still uses mock data, and its **Scan groceries** screen is not yet connected to this pipeline. To run
it, open `ios/Remmi.xcodeproj` in Xcode 16+ and press ⌘R (see the root `README.md`).

## 7. Test receipts

Our own receipt photos and their hand transcriptions are not in Git, because they contain personal details. Ask
Ruby if you need them, and keep them out of Git (`ocr/data/` and `ocr/annotations/` are ignored).
