# Baseline EasyOCR: visualization and evaluation (Phases 5–6)

The unmodified EasyOCR baseline (`ocr_engine.py`, CPU) was run on all **40
development images**: 15 SROIE, 15 CORD and 10 UniqueData. Run on 2026-12-09.
**No test-split image was used.** The CLI and the experiment runner both refuse
the test split. Generated files are in `ocr/results/` (git-ignored, local only).

## 1. Methodology

### Text normalization (applied identically to ground truth and prediction)

| Level | Definition | Why |
| --- | --- | --- |
| strict | texts exactly as given, regions joined with one space | what EasyOCR literally output |
| normalized | Unicode NFKC, upper-case, whitespace runs → one space, trimmed; punctuation kept | SROIE's ground truth is upper-cased even where the receipt is mixed-case, so strict CER on SROIE mostly measures case |

Raw predictions are never changed. Both levels are computed and reported.

### Reading order

Whole-receipt scores need each side flattened into one string. Both sides use
the same rule (`evaluation/text.py`):

1. Sort regions by vertical centre.
2. Group them into lines: a region joins a line if its centre is within half a
   region height of the line's mean centre.
3. Order the lines top to bottom, and the regions within a line left to right.
4. Join everything with spaces.

This is an evaluation convention, not row reconstruction. Ordering differences
still affect CER and WER, so an order-independent **bag-of-words**
recall/precision is reported alongside.

### Levenshtein distance, CER and WER

The edit distance between a reference *a* and a hypothesis *b* is the minimum
number of single-element substitutions, deletions and insertions that turn *a*
into *b*. It is computed by dynamic programming, where `D[i][j]` is the
distance between the first *i* elements of *a* and the first *j* of *b*:

```
D[i][0] = i,   D[0][j] = j
D[i][j] = min( D[i-1][j] + 1,                    deletion
               D[i][j-1] + 1,                    insertion
               D[i-1][j-1] + [a_i != b_j] )      match / substitution
```

The cost is O(|a|·|b|) time and O(|b|) memory (`evaluation/metrics.py`).

- **CER** = character edit distance ÷ reference characters.
- **WER** = the same over whitespace-separated words.

Both can exceed 100% when the hypothesis has many insertions.

- **Corpus-level** rates sum the distances and the reference lengths over all
  images, so long receipts weigh more.
- **Per-image** rates are averaged with every receipt weighted equally.
- An empty reference has no defined rate and is reported as `n/a`, never 0.
- An empty prediction against a non-empty reference scores exactly 100%.
- Images without ground truth are reported as "not evaluated", never silently
  dropped.

### What each dataset's annotation supports

| Dataset | Annotation coverage (inspected) | Evaluated |
| --- | --- | --- |
| SROIE | Region-level boxes and transcriptions of the printed text, upper-cased. **Defect found:** every transcription is cut at its first comma (0 of 1,536 regions contains one; the same receipts' entity fields do), so e.g. `12, JALAN TAMPOI 7/4,…` is annotated as `12`. Handwritten marks are not annotated. | Full-text CER/WER; region matching. A labelled sensitivity score cuts predictions at the first comma, the same way. |
| CORD | Word-level boxes for every printed word inside the receipt outline, including separator rows (`-----`). Blurred private areas are `dontcare`, with no text. | Full-text and region matching, after setting aside predictions centred outside the receipt outline (1) or inside `dontcare` areas (8). These are counted, not hidden. |
| UniqueData | Only item, store, date-time and total **lines**. Addresses, tax and payment lines are not transcribed. | **No full-text score.** Region matching only: item lines and other labelled lines reported separately. Predictions elsewhere are not penalised. |

### Spatial matching (`evaluation/matching.py`)

**Linking.** A ground-truth region and a predicted region are linked when the
smaller of the two lies mostly inside the larger:
`area(g ∩ p) / min(area(g), area(p)) ≥ 0.5`. Areas are exact polygon
intersections (Sutherland–Hodgman clipping).

**Groups.** Connected components of these links form groups, classified as:

| Group | Meaning |
| --- | --- |
| 1:1 | one ground-truth region, one prediction |
| split | one ground-truth region, several predictions |
| merge | several ground-truth regions, one prediction |
| many | several of each |

Each side of a group is joined in reading order and compared.

**Why exact polygons.** Axis-aligned boxes were tried first and rejected. A
600 px line rotated 2° gets a bounding box two rows tall, which chained one
UniqueData receipt into a single 18-line × 42-prediction group. A unit test
covers this case.

**Missed ground truth** (no linked prediction) is counted as a detection
failure, and its text counts as deleted in end-to-end scores. **Unmatched
predictions** count as insertions only where the ground truth is complete
(SROIE, CORD).

**Reported figures:**

- **Detection coverage:** matched ground-truth regions, and matched
  ground-truth characters, as a share of all ground truth.
- **Precision:** complete ground truth only.
- **Recognition CER, matched only:** conditional on detection.
- **End-to-end CER:** matched errors plus missed text, plus spurious text where
  the ground truth is complete.

## 2. Results (40 dev images, CPU, normalized text unless stated)

### Full-text accuracy

| Dataset | Images | CER strict | CER normalized | WER | Per-image CER mean / median | Bag-of-words recall / precision |
| --- | --- | --- | --- | --- | --- | --- |
| SROIE | 15 | 44.2% | **23.4%** | 62.9% | 23.4% / 20.0% | 54.6% / 49.8% |
| CORD | 15 | 21.9% | **21.2%** | 65.8% | 21.6% / 18.5% | 51.6% / 49.9% |
| UniqueData | 10 | n/a (partial ground truth) | | | | |

SROIE sensitivity, with predictions cut at the first comma like its ground
truth: full-text CER 20.9%, WER 57.6%.

### Region level

| Dataset / regions | GT regions | Detection coverage (regions / chars) | Precision | 1:1 / split / merge / many | Recognition CER (matched only) | End-to-end CER | Exact groups |
| --- | --- | --- | --- | --- | --- | --- | --- |
| SROIE / all | 782 | 93.7% / 99.3% | 97.3% | 580 / 118 / 11 / 6 | 23.1% (comma-cut: 20.1%) | 24.7% | 241 / 715 |
| CORD / all | 470 | 83.4% / 95.2% | 96.1% | 183 / 11 / 73 / 6 | 15.3% | 20.1% | 133 / 273 |
| UniqueData / items | 118 | 94.1% / 94.1% | n/a | 13 / 63 / 2 / 9 | **45.1%** | **48.3%** | 2 / 87 |
| UniqueData / store, date, total | 28 | 96.4% / 97.1% | n/a | 13 / 14 / 0 / 0 | 29.8% | 31.8% | 6 / 27 |

### Confidence and time

| Dataset | Detections | Mean confidence | Confidence < 0.5 | Inference s/image mean / median |
| --- | --- | --- | --- | --- |
| SROIE | 937 | 0.67 | 249 (26.6%) | 14.4 / 6.5 |
| CORD | 316 | 0.66 | 93 (29.4%) | 23.9 / 16.2 |
| UniqueData | 780 | 0.55 | 351 (45.0%) | 8.5 / 3.1 |

- Total CPU inference time was 659 s. The model was loaded once; 37
  predictions were run and 3 reused from Phase 4.
- Time grows with image size: the 2304×4096 and 4961×7016 images took about
  60–70 s.
- Single runs on a laptop: indicative, not benchmarks.

**Does confidence mean anything?** Partly. For 1:1 matches, the share of
exactly correct regions and the CER by confidence band were:

| Dataset | ≥ 0.8 | 0.5–0.8 | < 0.5 |
| --- | --- | --- | --- |
| CORD | 79% exact, CER 5.1% | 44%, 15.6% | 21%, 46% |
| SROIE | 62%, 6.6% | 33%, 17.4% | 10%, 34% |

Confidence ranks errors usefully, but even "high" confidence is wrong 20–40%
of the time. Treat it as a ranking signal, not a probability.

## 3. Error analysis (`results/baseline_eval/dev-cpu/error_analysis.json`)

### Detection failures

- **Short tokens are missed.**
  - CORD: 63 of 78 missed regions are a single character, mostly item
    quantities (`menu.cnt`: 32 of 78) and separator rows (31).
  - SROIE: 42 of 49 missed regions are a single character, typically the
    quantity `1` next to an item.
  - For grocery receipts, **quantities are exactly what we need and exactly
    what CRAFT drops.** The cause is EasyOCR's `min_size=20` and small
    isolated glyphs.
- **Columns merged across lines (UniqueData 03, 09, 14).** On three of ten
  grocery photos, the whole price column became one tall region, read as `H`
  (conf 0.14) or `1`. Every price on those receipts is lost.
- **Unannotated text is detected correctly:** for example, handwritten
  `A03136` on SROIE (read as `Yxo3126`) and Walmart slogans on UniqueData.
  This is not an error. It shows that precision on partially annotated data
  can't be judged.

### Segmentation (split and merge)

- **SROIE: 118 splits.** One annotated region was read as several pieces,
  usually a label and its value or long lines broken at wide gaps.
- **CORD: 73 merges.** EasyOCR joins words that CORD annotates separately, for
  example `Sapi Sambal Matah` as one box. Merging is harmless for reading, but
  it fixes how row reconstruction must work.
- **UniqueData items: 63 of 87 groups are splits.** Name, code and price are
  separate boxes, so row reconstruction is required to rebuild an item line.

### Recognition failures (matched groups with errors, by first explaining category)

| Category | SROIE | CORD | UniqueData items |
| --- | --- | --- | --- |
| exact | 163 | 125 | 2 |
| case only | 78 | 8 | 0 |
| whitespace only | 30 | 25 | 0 |
| look-alike characters only (O/0, I/1/l, S/5, …) | 103 | 40 | 1 |
| punctuation only | 67 | 12 | 1 |
| other (genuine misreads, missing parts) | 274 | 63 | 83 |

- **Most frequent substitutions:**
  - CORD: `0→O` (37), `,→space` (11), `0→D` (9), `1→I` (8).
  - SROIE: `.→,` (57), `0→O` (28), `.→space` (28), `:→;` (21).
- **Digits read as letters and decimal separators mangled hurt prices
  directly:** `10.OOO`, `16, 000`, `35. 000`, `Subtota]`.
- **Low-resolution, blurred or distressed fonts fail badly:**
  - CORD-0068: `TOTAL` → `10 |AL`, `Mandarin` → `Manaa`, `26,000` split into
    `26` + `ao`.
  - SROIE-0229 (dot-matrix-like print): `Unit G-5B, Ground Floor` →
    `Uri &-66, Gund Flcdr`.
- **UniqueData items:** 1,181 of 1,580 edit operations are **deletions**.
  Large parts of item lines (prices, codes) are missing or merged away, rather
  than misread. Codes and names that are read have look-alike errors in digits
  (`9→8`, `5→6`, `0→O`).

## 4. Limitations

- Small samples (15 / 15 / 10 images). Differences of a few points are noise.
- SROIE's ground truth is truncated at commas (shown above), and some regions
  probably have small transcription errors. Its CER is an upper bound on the
  true error.
- UniqueData's ground truth is partial, and its item boxes sometimes cover two
  printed lines. Its numbers describe annotated lines only. It cannot score
  full-receipt accuracy or false positives.
- The reading-order convention is simple. On tilted photos, CER/WER include
  ordering effects; bag-of-words numbers separate them.
- WER is harsh here: one missing space or one look-alike character ruins a
  whole token, so WER is about 3× CER.
- Timings are single CPU runs on a laptop, with no control for other load;
  expect variance.
- Matching thresholds (overlap 0.5) and the reading-order tolerance are fixed
  conventions. Other choices shift numbers slightly but not the conclusions.

## 5. What this suggests investigating next

1. **Detection of small tokens and columns:** lower `min_size`, tune
   `text_threshold`/`low_text`/`link_threshold`, and try `canvas_size` and
   `mag_ratio` (upscaling small receipts). Target: recover single-character
   quantities and stop price columns merging. Measure on dev with these exact
   metrics.
2. **Image preprocessing for photos:** deskew/rotation (UniqueData),
   contrast and binarisation for faded or dotted print (CORD-0068,
   SROIE-0229), and handling EXIF orientation and HEIC for our own photos.
3. **Constrained recognition for numeric fields:** `allowlist` for price
   regions, or correcting look-alikes only in numeric contexts (`O→0`,
   `,`/`.` decimal handling) during parsing. Many errors are look-alike or
   punctuation errors that a parser can fix without changing OCR.
4. **Row reconstruction** is unavoidable: grocery items arrive as 2–4
   separate boxes per line.
5. **Labelling our own receipts** with full-line text: UniqueData can't
   measure full-receipt accuracy or quantity extraction, and SROIE's labels are
   defective.
6. **Use confidence as a review trigger in the app**, not as a filter: below
   0.5, most regions are wrong.

## 6. Reproducing

```
cd backend && source .venv/bin/activate
python -m ocr.evaluation run --split dev                 # cached predictions are reused
python -m ocr.evaluation run --split dev --visualize sroie-train-0229 cord-validation-0068
python -m ocr.visualize ocr/results/ocr_baseline/cpu/uniquedata-09.json
```

Outputs: `results/ocr_baseline/cpu/<id>.json` (raw predictions),
`results/baseline_eval/dev-cpu/{per_image.json, aggregate.json, aggregate.md, error_analysis.json}`,
and `results/visualizations/<id>.jpg`.
