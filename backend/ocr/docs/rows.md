# Spatial receipt reconstruction: physical rows (Phase 8)

**Question.** OCR returns loose text boxes. One printed receipt line is often split into several boxes:
description, product code, price. Can we put those boxes back into their printed rows, in reading
order, robustly enough to build item extraction on top?

**Answer: yes, with the adaptive geometric algorithm (`ocr/rows.py: reconstruct`).** It beats a
fixed-tolerance baseline on every grouping measure, on both datasets that have row ground truth:

| 40 dev receipts, selected pipeline | Fixed 10 px baseline | Adaptive |
| --- | --- | --- |
| CORD: pairwise F1 (precision / recall) | 85.3% (100 / 74.4) | **96.4%** (100 / 93.1) |
| CORD: item lines rebuilt exactly | 45/57 (78.9%) | **55/57 (96.5%)** |
| UniqueData: pairwise F1 (precision / recall) | 71.4% (68.5 / 74.5) | **85.2%** (94.0 / 78.0) |
| UniqueData: item lines rebuilt exactly | 42/96 (43.8%) | **65/96 (67.7%)** |
| UniqueData: rows mixing two GT lines | 34 | **13** |
| Time per receipt (mean) | 0.6–2.4 ms | 0.9–7.6 ms |

Facts about this run:

- Run on 2026-12-09, on CPU.
- **Input:** the selected pipeline's cached predictions: image input with EXIF orientation, EasyOCR with
  `min_size=5` and `mag_ratio=1.5`, then merged-column recovery (two-pass stage A). No OCR was re-run
  (0 predictions run, 80 reused).
- Optional preprocessing and short-token re-reading are not enabled.
- **Only development receipts were used; the test split was not read.**
- **Reconstruction never reads annotations.** A test checks that `rows.py` imports only the standard
  library and refers to no annotation data. Ground truth is loaded afterwards, in
  `experiments/rows_eval.py`, for scoring only.
- Rows are **physical printed lines**. A two-line item description stays two rows; joining lines into
  items is a later, semantic step.
- Generated files are in `ocr/results/detection_experiments/rows-full-dev/`, which Git ignores.

## 1. Output

`reconstruct(prediction)` and `baseline(prediction)` return the following, and never modify the input
(they work on a deep copy):

```
{schema: "receipt-rows/1", algorithm, params, image, angle_deg, median_text_height,
 num_detections, num_rows, num_ambiguous, seconds,
 assignment: {detection_id: row_id},
 rows: [{row_id: "r0", reading_order: 0, kind: "row" | "ambiguous",
         text,                         # member texts joined by single spaces, left to right; nothing edited
         detection_ids, polygon,       # row band in image coordinates
         confidences, mean_confidence, sources,      # sources: pass1 / pass2 / pass2_reread
         flags,                        # tall_box, competing_rows, mixed_heights
         detections: [{id: "p<index>", text, confidence, source, pass1_index, replaces, polygon,
                       reading_order}]}]}
```

Guarantees:

- Every detection belongs to exactly one row. `_finish` raises an error if any is missing or duplicated.
- Text is only joined, never altered.
- The ids `p<index>` match the prediction's `index` field and the evaluation's region ids.
- Two-pass provenance (`source`, `pass1_index`, `replaces`) is carried through unchanged.

## 2. The adaptive algorithm

### 2.1 Orientation

EasyOCR mostly returns **axis-aligned** rectangles, even around tilted text. Their edges are exactly
horizontal, so they carry no tilt information. The first version of this module measured box edges,
and it therefore reported 0° on every receipt. The orientation now comes from two kinds of evidence:

- **rotated ("free") boxes**: the angle of their top edge, weighted by its length;
- **pairs of axis-aligned boxes on one line**: for each box, take its nearest right-hand neighbour
  that overlaps it vertically by at least half the smaller box, has a height within 1.5×, and is
  separated by a gap of at most 3 median heights. The pair contributes the angle of the line joining
  their centres, `atan2(Δy, Δx)`, weighted by the centre distance.

The **global angle θ** is the weighted median of these samples (0 if there are fewer than 3), clipped
to ±20°. All later geometry uses the receipt frame `u = x cos θ + y sin θ` (along the lines) and
`v = −x sin θ + y cos θ` (across them).

### 2.2 Text height and the unit of distance

An axis-aligned box drawn around text of height t and length w, tilted by δ, has thickness
`T = t cos δ + w sin δ` and length `W = w cos δ + t sin δ`. Solving this pair for t gives

```
t = (T cos δ − W sin δ) / cos 2δ
```

At δ = 3°, a 600 px line box is about 31 px thicker than its text, so this correction matters.

- For axis-aligned boxes, δ = θ; the result is clamped to [0.3 T, T].
- A rotated box already hugs its text, so t = T. (The first version applied the correction to rotated
  boxes too, which shrank their heights to half or less.)

**H = median t** is the unit for every threshold below. This makes the algorithm independent of
resolution and font size; a test checks that a 4× upscaled receipt groups identically.

### 2.3 Ambiguous tall boxes

A box is set aside when either:

- it is vertical (T > W) and t ≥ 2.2 × the median height of the horizontal boxes; or
- t ≥ 3.5 × that median.

Such boxes are usually merged price columns left after stage A. A box like this belongs to several
rows at once, and assigning it to any one of them would be a guess. Each becomes its own row of kind
`ambiguous` with the `tall_box` flag, placed in reading order by its top edge.

### 2.4 Rows as line models

Each row is a line `v = a + b·u` in the receipt frame.

- **Prior slope.** A new row starts with the **local slope** b₀ of the text around it. b₀ is the
  weighted median residual angle (sample angle − θ) of the orientation samples within ±6 H vertically
  (0 if there are fewer than 3), capped at 8°. This handles perspective and curled paper, where the
  tilt changes down the receipt. On one dev receipt the global estimate is 0.9°, but its item lines
  slope by about 4°; with a single global angle, its prices drifted out of their rows.
- **Refit.** After each join, the row is refitted by length-weighted least squares, with the slope
  kept within b₀ ± tan 2°.

Detections are placed **longest first**: long boxes define the lines and short ones attach to them.
Ties are broken by position, so the result does not depend on input order. A detection d joins the
best-fitting row R only if **all** of these hold:

| Test | Condition | Why |
| --- | --- | --- |
| offset | `|v_d − v̂_R(u_d)| / mean(h_d, h_R) ≤ 0.5` | its centre lies on the row's line |
| overlap | `band overlap / min(h_d, h_R) ≥ 0.5` | it shares at least half the smaller height |
| size | `max(h_d, h_R) / min(h_d, h_R) ≤ 2.5` | a 30 px total sits beside a 20 px price; a 50 px header does not join 20 px items |
| no stacking | horizontal overlap with *every* member `< 0.3` of the shorter | two boxes stacked at the same u are different lines |

Otherwise d starts a new row.

**Why this prevents transitive grouping.** Single-linkage grouping ("join a box if it is close to any
member") chains rows together through intermediate boxes. Here every test is made against the
**whole row's line model**, and the no-stacking test against every member. Two tests cover this:

- **staircase**: boxes each 0.45 H below the previous one. Every adjacent pair would link, yet the
  run is never chained into one row.
- **bridge**: a 1.6 H box straddling two rows. Single linkage would merge both rows through it.

The bridge exposed a second route to chaining, through the refit. A box that fits two rows equally
well joins one of them and then tilts that row's line towards the other. So a detection whose two
best fits differ by less than 0.15 is **held back** until all other detections are placed. It is then
attached to its best row under the final models, **without refitting**, and flagged `competing_rows`.

### 2.5 Reading order

- **Rows**, top to bottom, by `v̂_R` at the receipt's median u. Using one common u means a tilted row is
  compared at the same point as its neighbours.
- **Ambiguous rows**, by their top edge.
- **Detections within a row**, left to right by u.

The sort keys end with the original index, so the order is fully deterministic.

### 2.6 Baseline

The baseline sorts detections by vertical centre. A detection joins the current row if its centre is
within **10 px** of the row's mean centre; otherwise it starts a new row. It has no orientation, scale
or tall-box handling. 10 px is about half a text height in the middle of the dev set's resolutions,
which is what a hand-tuned rule would typically pick.

### 2.7 Constants

These were set from geometry before evaluation, then left alone; there was no grid search:

```
TALL_VERTICAL 2.2, TALL_ANY 3.5, MAX_OFFSET 0.5, MIN_OVERLAP 0.5, MAX_HEIGHT_RATIO 2.5, MAX_U_OVERLAP 0.3,
COMPETING_MARGIN 0.15, MAX_RESIDUAL_TILT 2°, LOCAL_WINDOW 6 H, MAX_LOCAL_TILT 8°, MIN_ANGLE_SAMPLES 3
```

## 3. Evaluation methodology (`experiments/rows_eval.py`)

### 3.1 What the annotations support (inspected before scoring)

| Dataset | Granularity | Used for |
| --- | --- | --- |
| CORD (15) | words, each with CORD's physical `row_id`; complete inside the receipt, except separator lines and blurred `dontcare` areas | all grouping measures |
| UniqueData (10) | **partial** line boxes: item, total, date and store only. An item box can cover two printed lines (item plus "qty @ price"); store logos span several | only item, total and date lines that are geometrically one line, and only the detections in them |
| SROIE (15) | text regions, no row information | descriptive counts and latency only |

The partial annotations are never treated as complete. A UniqueData detection outside every labelled
line is **unassigned** and excluded from scoring, not counted as an error.

### 3.2 Matching detections to ground-truth rows

The matching is done after reconstruction, for scoring only.

- **CORD**
  - A prediction outside the receipt or in a `dontcare` area is *set aside*, as in the OCR evaluation.
  - A prediction *covers* a word when their intersection is at least half the word, or at least half
    the prediction (for a fragment of a word).
  - If the covered words come from one row, the prediction is assigned to that row. If they come from
    several rows, it is *gt_ambiguous* (the box itself spans lines). If it covers no row words, it is
    *unassigned*.
- **UniqueData**
  - A line is eligible if its thickness is at most 1.6× the median of the **lower half** of that
    receipt's labelled-line thicknesses.
  - A prediction's centre is assigned to the eligible line (within its length) whose **midline is
    nearest**, measured in that line's thickness, if within 0.75 thickness.
  - If the two nearest lines are within 0.1 of each other, the prediction is *gt_ambiguous*.

Two of these choices were **revised after a first scoring run**, both after inspecting the ground truth
itself:

- **Nearest midline.** On three receipts the annotated line boxes overlap one another, so a first rule
  ("centre inside the line widened by 25%") marked 162 detections ambiguous.
- **Lower-half median.** On one receipt most item boxes also cover the "qty @ price" line. The
  thicknesses are bimodal there (≈0.66 and ≈1.4 of the median), and a plain-median reference let
  two-line boxes in.

Both rules apply identically to both algorithms. §4.3 shows that the conclusion holds under the
original definitions.

### 3.3 Measures

All measures use detections assigned to exactly one GT row. Set-aside, unassigned and gt_ambiguous
detections are counted separately.

- **Pairwise precision, recall and F1.** Over all pairs of assigned detections in a receipt, a pair
  is *same-row* in the GT and/or in the prediction. Precision is the share of predicted same-row pairs
  that are GT same-row. Recall is the share of GT same-row pairs that were predicted.
- **Merged rows**: predicted rows that contain detections from two or more GT rows.
- **Split rows**: GT rows with at least 2 assigned detections that end up in two or more predicted rows.
- **Reading order**: the share of pairs that the reconstructed sequence puts in the GT order.
  - *Between rows*: pairs from different GT rows (CORD row order; UniqueData lines ordered across their
    median direction).
  - *Within GT rows*: pairs in one GT row, ordered by word position (CORD) or position along the line
    (UniqueData). This is also reported for pairs that share a predicted row.
- **Fragmented item lines rebuilt**: GT item lines with at least 2 assigned detections, all of which
  land in one predicted row that holds nothing else.
- **Item-row text CER**: the normalized text of the predicted row holding most of a GT item line's
  detections, scored against that line's GT text. This includes OCR errors, so read it as a comparison
  between the two algorithms only.
- **Latency**: wall-clock time of the reconstruction call, per receipt.

Tall boxes the adaptive algorithm flags stay in the scoring. A flagged box that the GT places in a row
therefore counts against the adaptive algorithm (as a split), which is conservative.

## 4. Results

### 4.1 Full table (40 dev receipts)

**CORD:** 337 detections. 306 assigned, 3 gt_ambiguous, 18 unassigned (separators), 10 set aside.

| Measure | Baseline | Adaptive |
| --- | --- | --- |
| Pairwise precision | 100.0% | 100.0% |
| Pairwise recall | 74.4% | **93.1%** |
| Pairwise F1 | 85.3% | **96.4%** |
| Merged rows | 0 | 0 |
| Split rows | 32 / 118 (27.1%) | **6 / 118 (5.1%)** |
| Reading order, between rows | 100.0% | 100.0% |
| Reading order, within GT rows | 89.7% | **99.1%** |
| Reading order, pairs in one predicted row | 169/169 | 215/215 |
| Item lines rebuilt exactly | 45/57 (78.9%) | **55/57 (96.5%)** |
| Item-row text CER | 27.0% | **14.2%** |
| Rows / ambiguous rows | 198 / 0 | 159 / 4 |
| Latency, mean / max (ms) | 0.6 / 1.6 | 0.9 / 2.2 |

**UniqueData:** 1,009 detections. 396 assigned, 13 gt_ambiguous, 600 unassigned (unlabelled text).

| Measure | Baseline | Adaptive |
| --- | --- | --- |
| Pairwise precision | 68.5% | **94.0%** |
| Pairwise recall | 74.5% | **78.0%** |
| Pairwise F1 | 71.4% | **85.2%** |
| Merged rows | 34 | **13** |
| Split rows | 44 / 114 (38.6%) | **31 / 114 (27.2%)** |
| Reading order, between rows | 98.5% | **99.5%** |
| Reading order, within GT rows | **93.9%** | 87.7% |
| Reading order, pairs in one predicted row | 447/450 (99.3%) | **471/471 (100%)** |
| Item lines rebuilt exactly | 42/96 (43.8%) | **65/96 (67.7%)** |
| Item-row text CER | 42.9% | **29.4%** |
| Rows / ambiguous rows | 370 / 0 | 384 / 14 |
| Latency, mean / max (ms) | 2.4 / 3.8 | 7.6 / 17.8 |

**SROIE** (no row GT): 976 detections. Baseline 462 rows, adaptive 461 rows, 0 ambiguous. Mean
latency 1.4 ms vs 3.7 ms.

**Ambiguity flags.** Of the 14 tall UniqueData boxes, 13 fall on assigned lines and 1 is
gt_ambiguous. The adaptive algorithm's within-GT-row ordering loss on UniqueData comes **entirely**
from lines it splits: where it keeps a line in one row, the order is 471/471 correct. A split piece is
read in row order, top to bottom, and so can come before a piece to its left.

### 4.2 Where each algorithm fails

These observations come from the side-by-side visualizations
(`rows-full-dev/visualizations/<id>.jpg`: coloured bands are rows numbered in reading order; red
outlines are ambiguous tall boxes) and from per-line diagnostics.

**Fixed baseline**

- **Tilt (2–4°).** A tilted line drifts by more than 10 px across the receipt, so descriptions and
  prices fall into neighbouring bands. This is the main source of its 34 UniqueData merges. On
  uniquedata-01 (−2.4°) the baseline mixes item lines, while adaptive rebuilds all 22 GT pairs exactly.
- **Resolution.** On high-resolution CORD photos, 10 px is less than half a text height, so line
  fragments with small vertical jitter are split. This is the source of its 32 CORD splits.

**Adaptive**

- **Remaining UniqueData splits (31):**
  - 6 are only a flagged tall box separated from its line (by design);
  - 11 are stacked pieces: the GT box covers two printed lines, or overlapping GT boxes. These are
    not errors under the physical-row definition;
  - 14 are side-by-side pieces not joined. They come from receipts with heavy damage: a creased,
    curved receipt (uniquedata-09), a double-printed ("ghosted") receipt (uniquedata-18), and a
    receipt whose price column is printed two lines per box (uniquedata-14).
- **Two-line horizontal boxes.** On uniquedata-14, boxes such as a price spanning two item lines are
  under the 3.5 H tall threshold and wider than they are tall. They join one of the two rows (flagged
  `mixed_heights` when the height ratio exceeds 2) instead of being marked ambiguous.
- **CORD.** 6 splits remain, 5 of them stacked pieces (for example a two-line menu entry under one
  `row_id`).

### 4.3 Sensitivity to the UniqueData evaluation choices

These are the final algorithms re-scored under the earlier GT definitions:

| UniqueData definition | Assigned | Baseline F1 | Adaptive F1 | Rebuilt (baseline → adaptive) |
| --- | --- | --- | --- | --- |
| Final: nearest midline, lower-half reference | 396 | 71.4% | 85.2% | 42/96 → 65/96 |
| Nearest midline, plain-median reference | 446 | 70.0% | 80.2% | 43/108 → 67/108 |
| First: widened band, plain median | 309 | 77.3% | 93.3% | 42/75 → 61/75 |

The absolute values depend on which lines are eligible. The ranking and the size of the gap
(+10 to +16 F1 points) do not.

### 4.4 Development log

The changes to the algorithm were made after looking at its output on the dev set:

1. **Orientation.** Box edges always gave 0° on EasyOCR's axis-aligned boxes; neighbour-pair slopes
   were added.
2. **Height of rotated boxes.** Rotated boxes had the axis-aligned correction applied; this was fixed.
3. **Local slope prior.** Added for perspective and curved paper.
4. **Deferral of competing detections.** Added after the bridge unit test failed.

Measured effect:

- **Height fix** (steps 1–2; scored under the intermediate GT definition): CORD F1 went from 96.2% to
  96.4%.
- **Local slope prior** (step 3; under the final GT definition): UniqueData F1 rose from 75.3% to 85.7%.
- **Deferral** (step 4): 85.7% to 85.2%, which buys the guarantee against bridges.

The fixes target failure modes the task named in advance (tilt, misaligned price columns, transitive
grouping). They are not numeric tuning: no constant was changed after evaluation. Still, the dev set guided them, so the **held-out test set is
the place for an unbiased number.**

## 5. Limitations

- **Physical rows only.** Multi-line items (a description followed by "2 @ 1.82") are separate rows.
  Joining them into one item is the next, semantic step.
- **Severe damage.** Strong curvature, creases and double printing defeat a model of one straight
  line per row (uniquedata-09 and -18).
- **Two-line horizontal boxes** are not detected as ambiguous unless they are taller than 3.5 H.
- **Orientation** is limited to about ±20° globally and ±8° locally. Upside-down or sideways photos
  need EXIF or a separate rotation check (EasyOCR's `rotation_info` is not used).
- **Evaluation coverage.** It is thin: 15 CORD and 10 UniqueData receipts, with UniqueData only
  partially labelled (396 of 1,009 detections scored). SROIE has no row ground truth at all.
- **Item-row CER** mixes OCR errors with grouping errors. Use it only to compare the two algorithms.

## 6. Recommendation

- **Adopt `rows.reconstruct` as the row-reconstruction step** of the pipeline: image input with EXIF →
  EasyOCR (`min_size=5`, `mag_ratio=1.5`) → stage A merged-column recovery → `rows.reconstruct`.
  It costs under 20 ms per receipt.
- Keep the fixed-tolerance baseline only as a reference.
- **For the next phase**, use the row records as they are:
  - read `text` and `detections` in reading order;
  - treat `kind == "ambiguous"` and the `competing_rows` and `mixed_heights` flags as low-trust;
  - keep `pass1_index` and `source` for traceability.
- Before relying on these numbers, confirm them **once** on the held-out test split, with the
  methodology fixed as described here.

## 7. Reproducing

```
cd backend
python -m ocr.experiments rows      # reuses cached predictions; writes results/detection_experiments/rows-full-dev/
python -m pytest ocr/tests/test_rows.py
```

The outputs are `comparison.md` and `comparison.json`, plus for each algorithm
`<algorithm>/per_image.json` (counts and measures) and `<algorithm>/layouts.json` (the full row
records), and `visualizations/<id>.jpg`.
