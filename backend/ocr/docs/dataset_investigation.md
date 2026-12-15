# OCR dataset investigation and proposals (Phase 2)

Status: **for team review**. Nothing has been downloaded into the repo, labelled
or implemented. Investigated 2026-12-08.

Contents:
1. [Method](#1-method)
2. [Hugging Face: UniqueData/ocr-receipts-text-detection](#2-hugging-face-uniquedataocr-receipts-text-detection)
3. [ExpressExpense SRD](#3-expressexpense-srd)
4. [Can we reuse the existing annotations?](#4-can-we-reuse-the-existing-annotations)
5. [Recommendation](#5-recommendation)
6. [Proposed annotation schema](#6-proposed-annotation-schema)
7. [Development / test split](#7-development--held-out-test-split)
8. [Expiration-date dataset](#8-expiration-date-dataset)
9. [Decisions needed](#9-decisions-needed)

---

## 1. Method

- **Hugging Face (HF):** read the dataset API metadata, file list, README,
  loader script and the full `annotations.xml` (all 20 images). Streamed the
  start of `images.tar.gz` and stopped after 6 images (0, 1, 2, 3, 4, 6), then
  drew the provided boxes onto them.
- **ExpressExpense (EE):** read the download page. Read the zip's file index
  with HTTP range requests (about 15 KB of the 19.2 MB archive), then fetched 6
  images chosen across the file-size range (smallest, median, largest and
  points between).
- Samples were kept outside the repo and are not committed.

"Verified" below means checked against the actual files. "Stated" means it
comes from the provider's description and was not checked.

## 2. Hugging Face: UniqueData/ocr-receipts-text-detection

| Aspect | Finding |
| --- | --- |
| Size | **20 images** (verified). The README calls it a free sample of a larger dataset sold commercially. |
| Access | Public, not gated. About 54 MB: `images.tar.gz` (14 MB), `boxes.tar.gz` (40 MB, rendered box visualisations), `annotations.xml`, `receipts.csv` (just ids and filenames). |
| Format | JPEG. **`0.jpg` is actually a WebP file** with a `.jpg` extension (verified), and one file uses an upper-case `.JPG`. Resolution ranges from 450×600 to 2268×4032 (verified from the XML). |
| Image quality | Real phone photos (verified on 6 images): hands and fingers in frame, wood and paper backgrounds, curled paper, slight rotation, some low resolution. |
| Stores | 13 Walmart, 2 Whole Foods, and one each of Trader Joe's, Costco, WinCo and SPAR (verified from the labels). **One image is not grocery:** a crêpe restaurant in Jakarta priced in rupiah (image 6). All the others are in English and in dollars. Mostly US, with 2010–2020 dates visible. |
| Annotations | CVAT XML. 254 shapes: 20 `receipt` polygons (paper outline), 20 `shop`, 19 `date_time`, 19 `total`, 176 `item` (verified). Each box is an axis-aligned rectangle (`xtl, ytl, xbr, ybr`) with an optional `rotation` in degrees and a `text` attribute. |
| What an `item` is | **A whole printed line, verbatim**, sometimes spanning two lines when a quantity line follows. Examples from the file: a name, barcode, tax flag and price; or a name and price followed by `3EA @ 0.29/EA`. The name, quantity and price are **not** separated. |
| Completeness | On the images checked, every item line has a box (for example, one receipt printing "# ITEMS SOLD 26" has 28 item boxes, including a voided line and a discount line). **No other text is transcribed:** addresses, subtotal, tax, payment and footer lines have no boxes or text. No word-level boxes. |
| Label quality | Mostly accurate, with some errors: the store typo "Waalmart" (image 2), boxes visibly offset from the text on image 3, and a few doubtful transcriptions (for example `250` where the receipt probably prints `2.50`; not confirmed). |
| Duplicates | **Images 7 and 16 appear to be the same receipt**: identical items and the same total (verified from annotations only; images not viewed). |
| Splits | The loader exposes a single `train` split containing all 20 images. There is no validation or test split. |
| Watermarks | Image 6 has a **"TrainingData.pro" watermark across the text** (verified). The other 14 images were not inspected. |
| Personal data | Some receipts show cardholder names, cashier names and partial card numbers (verified on samples). |
| Licence | **CC BY-NC-ND 4.0** (verified in the metadata). Non-commercial use is fine for a course. **NoDerivatives** means adapted versions (such as cropped or preprocessed images, or our extended annotations) must not be *shared*. Our repo is **public**, so they must not be committed. This is our reading of the licence, not legal advice. |

## 3. ExpressExpense SRD

| Aspect | Finding |
| --- | --- |
| Size | **200 images** (verified from the zip index). Single zip, 19.2 MB, md5 published. |
| Access | Direct public download, no account. |
| Format | JPEG only (verified). File sizes from 9 KB to 3.4 MB. Of the 6 samples, resolutions ranged from **250×250** to 3024×4032. The page claims every image exceeds 600 px; the 250×250 and 348×348 samples **contradict** that. |
| Image quality | Real phone photos (verified on 6): tables, trays and holders as backgrounds, uneven lighting, faded thermal print. Several are **cropped**, missing the header or footer, which contradicts "each receipt is shown in entirety". |
| Domain | **Restaurant receipts**, as the page itself says, and confirmed on all 6 samples: menu items, servers, tables, tips. Includes a French receipt in euros and one with Chinese item names. **Not grocery receipts.** |
| Annotations | **None** (verified: the zip contains only the 200 images). Every label would have to be made by us. |
| Splits | None. |
| Licence | **MIT** (stated on the page); requests citation of ExpressExpense.com. MIT does allow redistributing derived annotations. |
| Duplicates | Not checked: needs all 200 images. |

## 4. Can we reuse the existing annotations?

| Evaluation target | HF (20) | EE (200) |
| --- | --- | --- |
| 1. Raw OCR text recognition | **Partly.** Only the item, store, date and total lines are transcribed, so text recognition can be scored on those lines but not on whole receipts. The other text would need labelling for full-page scoring. | No: everything needs labelling |
| 2. Row reconstruction | **Partly.** Item boxes are row-level, but rows with two printed lines are merged into one box, and non-item rows are missing. | No |
| 3. Grocery item extraction | **Partly.** Item rows are identified, but the clean product name must be separated from barcodes, tax flags and prices by hand. Non-food items (lint roller, earbuds) need a flag. | No, and the items are menu dishes, not groceries |
| 4. Quantity extraction | **No.** Quantities sit inside the raw line text (`2 @ 0.49`, `0.41 lb @ 1 lb /0.49`) and need labelling as separate fields. | No |

So **neither dataset can be used as-is** for our four evaluations. HF gives a
head start on locating item rows and providing their verbatim text; EE gives
nothing but images.

## 5. Recommendation

**Primary evaluation data: our own grocery receipts plus the HF sample.**

1. **Self-collected grocery receipts (core set).** The team photographs real
   receipts from the stores Remmi's users actually shop at. This is the only
   option that matches our domain, is free of licensing restrictions, and can
   include diversity we control: stores, receipt lengths, lighting and
   crumpled paper. **Suggested target: 40–60 receipts** from at least 5 store
   chains. Each team member contributing 10–15 receipts is realistic.
2. **HF sample (19 usable images).** Exclude the restaurant receipt (image 6)
   and keep the 7/16 pair together, effectively one receipt. It adds Costco,
   WinCo, SPAR and Whole Foods layouts, and the existing item rows speed up
   labelling. **Keep everything derived from it out of the public repo**
   (licence).
3. **ExpressExpense: do not use for now.** It is restaurant data with no
   labels, so it would need all 200 images labelled to measure something we
   don't need. If we later want a robustness test for steps 1–2 (raw OCR and
   row reconstruction) on unfamiliar layouts, label a **small random subset
   (about 20)** for those two levels only.

Tradeoff: own collection costs effort per receipt, but every labelled receipt
counts toward all four evaluations. Labelling EE costs the same effort and
helps only two of them.

**Not investigated here, worth a quick look before deciding:** public receipt
datasets that already include **full transcriptions with word or line boxes**,
such as SROIE (ICDAR 2019) and CORD. They are not grocery datasets (Malaysian
store receipts and Indonesian restaurant receipts respectively, as commonly
described), but they are often used with LayoutLM. Their contents and licences
were **not verified** in this investigation.

## 6. Proposed annotation schema

One JSON file per image in `annotations/receipts/<image_id>.json`, with
independent layers so each evaluation level can be scored separately and
errors at one level don't hide performance at the next.

```jsonc
{
  "schema_version": "0.1",
  "image": {
    "id": "self-0001",                 // stable id; filename stem in data/receipts/
    "source": "self | hf-uniquedata | expressexpense",
    "source_ref": "images/3.jpg",      // original name/path within the source
    "sha256": "…",                     // of the image file as stored, for deduplication
    "width": 0, "height": 0,           // pixels, after EXIF orientation is applied
    "store_chain": "walmart",          // lower-case canonical chain name
    "group_id": "self-trip-07",        // physical receipt / shopping trip (see §7)
    "flags": ["watermark", "non_grocery", "cropped", "low_resolution"]
  },

  // Level 1, raw OCR: every visible text segment, as printed.
  "segments": [
    {
      "id": "s12",
      "polygon": [[x1,y1],[x2,y2],[x3,y3],[x4,y4]],  // clockwise from top-left, pixels
      "text": "…",                     // verbatim, including typos/abbreviations printed on paper
      "legible": true                  // false → excluded from text scoring, kept for detection
    }
  ],

  // Level 2, row reconstruction: printed rows as ordered groups of segments.
  "rows": [
    {
      "id": "r5",
      "segment_ids": ["s11", "s12"],   // left-to-right
      "role": "item | item_detail | header | store | date | subtotal | tax | total | payment | other"
    }
  ],                                   // listed top-to-bottom = reading order

  // Levels 3 and 4: purchased items.
  "items": [
    {
      "id": "i3",
      "row_ids": ["r5", "r6"],         // the main row, plus a detail row such as "2 @ 0.49"
      "name_raw": "…",                 // product name exactly as printed, without barcode/flags/price
      "name_normalized": "…",          // optional plain-English name, e.g. for matching to inventory
      "is_food": true,                 // false for lint rollers, bags, fees
      "status": "purchased | voided | discount",
      "quantity": {
        "value": 2,                    // number; 1 when nothing is printed
        "unit": "each | lb | kg | oz | g | l | ml | null",
        "explicit": true,              // false = no quantity printed (value defaulted to 1)
        "source_text": "2 @ 0.49"      // the printed span the quantity came from
      },
      "price": { "line_total": 0.98, "unit_price": 0.49 }  // optional; useful for consistency checks
    }
  ]
}
```

Why this shape:

- **Separate layers.** Raw OCR is scored on `segments` (character and word
  error rate on matched text, detection precision and recall from the polygons).
  Row reconstruction is scored on `rows` (whether the predicted groups of
  segments match the true groups, and the row order). Item extraction is scored
  on `items` against **the true rows**, so a row-grouping mistake doesn't count
  against the item extractor. Quantity is scored per matched item, with
  `explicit` letting us report printed and defaulted quantities separately.
- **Segments rather than full lines.** Receipts often print the name on the left
  and the price far to the right. EasyOCR usually detects these as separate
  pieces, and joining them is exactly the row-reconstruction problem we want to
  measure, so the ground truth must keep them separate.
- **Boxes preserved for LayoutLM.** LayoutLM needs a text piece, a box and a
  label for each token. `segments` (boxes + text) plus `rows.role` and
  `items.row_ids` give that directly. Hand-drawing **word-level** boxes would
  roughly triple the labelling effort, so instead derive word boxes later by
  aligning OCR word detections to our segment text. This can be decided at
  LayoutLM time without relabelling.
- **Polygons, not rectangles.** Receipts are rotated and curled. HF's
  rectangle-plus-rotation boxes convert exactly to 4-point polygons, so its
  annotations carry over without loss.
- **Verbatim and normalised kept apart.** `text` and `name_raw` record what is
  printed, so OCR is never penalised for a store's abbreviation;
  `name_normalized` (optional) serves the app.

Labelling workflow suggestion: **Label Studio** (free, runs locally, supports
polygons with a transcription per region and grouping regions). Export, then
convert to this JSON with a small script. For HF images, first import the
existing boxes so labellers only correct and complete them.

## 7. Development / held-out test split

Neither dataset has a usable split (HF has one `train` split with everything),
so there is none to respect. Proposed rules:

1. **Deduplicate first.** Compare images by file hash and perceptual hash, and
   look for receipts with matching totals and date/time. The HF 7/16 pair is
   the known case.
2. **Split by `group_id`, not by image.** A group is one physical receipt and,
   for our own data, one shopping trip. Re-photos of the same receipt at a
   different angle or lighting always stay together, which prevents the most
   likely leak.
3. **Stratify by store chain.** Roughly **60% development / 40% test**,
   aiming for each common chain to appear in both. Keep **at least one chain
   only in test** (for example one HF chain such as WinCo or SPAR), so we can
   also report performance on a layout never seen during development.
4. **Freeze the test set before building parsers.** Fix the split in a
   committed file (`annotations/receipts/split.json`: image id → `dev`/`test`),
   write it before any parsing rules are tuned, and evaluate on test only for
   final results.
5. **Report the sources separately** (own vs HF), because HF differs in age and
   in having Walmart over-represented (13 of 20).

## 8. Expiration-date dataset

No public dataset was investigated, so this proposes **our own collection**.

**Collection**
- Photograph products from team members' kitchens and from stores (photograph
  only, never buy-to-label). **Target about 60–80 distinct products and
  150–200 photos** (2–3 per product: different angle, distance and lighting).
- Cover the hard cases deliberately:
  - printing methods: ink-jet dot-matrix on cans and bottles, embossed or
    laser-etched dates, printed labels;
  - curved, shiny and transparent packaging;
  - date formats: `MM/DD/YY`, `DD MMM YYYY`, `BEST BY JUN 12 2027`, `EXP`,
    `USE BY`, `SELL BY`, lot/packed-on codes next to the date;
  - **negatives:** photos with no date visible.
- Use a phone camera at the app's real resolution, strip GPS location from
  photo metadata, and keep personal items (mail, faces) out of frame.

**Annotation** (one JSON per image in `annotations/packaging/`)

```jsonc
{
  "schema_version": "0.1",
  "image": { "id": "pkg-0001", "sha256": "…", "width": 0, "height": 0,
             "product_id": "prod-031", "packaging": "can | box | bottle | bag | carton | other",
             "print_method": "inkjet | embossed | laser | label | other" },
  "dates": [
    {
      "polygon": [[x1,y1],[x2,y2],[x3,y3],[x4,y4]],
      "text": "BEST BY 06/12/27",        // verbatim
      "date": "2027-06-12",              // ISO 8601; day omitted if not printed: "2027-06"
      "type": "best_by | use_by | sell_by | expires | packed_on | unknown",
      "is_expiration": true,             // the date Remmi should store
      "legible": true
    }
  ],
  "other_text": [ { "polygon": [[0,0],[0,0],[0,0],[0,0]], "text": "LOT 4471B" } ]  // optional distractors
}
```

The `type` and `is_expiration` fields let us measure whether the system picks
the right date when several appear (for example a packed-on code beside a
best-by date). An empty `dates` list marks a negative example.

**Split:** group by `product_id`, so every photo of a product is on the same
side, using the same 60/40 and freeze-first rules as receipts.

## 9. Decisions needed

1. Adopt **own receipts + HF sample**, and drop ExpressExpense for now?
2. Collection targets: 40–60 receipts and 60–80 packaging products, and who
   collects what?
3. Where do images and HF-derived annotations live? A private team drive, or
   make the GitHub repo private?
4. Approve the schema (version 0.1), and Label Studio as the labelling tool?
5. Take a quick look at SROIE and CORD for full-transcription data before
   committing to labelling?
