# Two-pass OCR: targeted recovery of merged columns (Phase 7C)

**Question.** Whole-image preprocessing did not help (see
[`preprocessing.md`](preprocessing.md)). Can a *targeted* second pass help
instead? It keeps the optimized first pass (`min_size=5`, `mag_ratio=1.5`) and
re-runs EasyOCR only on regions that look wrong.

**Answer: yes, modestly, and without regressions.**

| | First pass only | With merged-column recovery (stage A) |
| --- | --- | --- |
| UniqueData item error, 40 dev receipts | 35.0% | **33.0%** (−2.0) |
| UniqueData item detection coverage | 95.8% | 100% |
| Column merges (GT lines inside them) | 15 (81) | 8 (36) |
| Extra time per image | – | 0.0–0.8 s |

SROIE and CORD are unchanged. Re-reading short tokens (stage B) adds 1.3–2.8 s
per image for about 0.1 points more, so it is not recommended.

Facts about this run:

- Run on 2026-12-09 on CPU, with EasyOCR 1.7.2.
- **Only development receipts were used; the test split was not read.**
- **Inference never reads annotations.** They are loaded afterwards, for
  evaluation only; a test checks that the inference module references no
  annotation data.
- The baseline engine and the first-pass configuration are unchanged.
- Generated files are in `ocr/results/detection_experiments/two-pass-*`, which
  Git ignores.

## 1. Algorithm (`ocr/two_pass.py`)

**Pass 1** is the Phase 7A configuration, run on the whole receipt. Its cached
predictions are reused.

**Stage A: merged-column recovery** (adopted).

1. **Flag suspects, using pass-1 output only.** A suspect is a box that is:
   - *vertical*: thicker than it is long (no receipt text line is);
   - at least **3×** the image's median line thickness. That median is taken
     from pass 1's own horizontal boxes, not from annotations.

   This is the evaluation's column-merge rule with the reference measured from
   predictions.
2. **Re-run on a crop.** Crop the suspect, padded by 1 line thickness
   horizontally and half a line thickness vertically. Re-run EasyOCR on the crop
   at the **same scale** (`min_size=5`, `mag_ratio=1.5`) with **stricter
   character linking, `link_threshold=0.6`**. The Phase 7A evidence for this
   choice:
   - on its own, `link_threshold=0.6` cut column merges from 13 to 4 on the
     subset;
   - the score-map diagnostic showed most merges are bridged through CRAFT's
     link map.

   If a column-like box *survives*, there is **one** fallback,
   `low_text=0.5` + `link_threshold=0.6`. In the diagnostic, that pair removed
   every merge in uniquedata-01, 03 and 09.
3. **Select candidates.** Keep crop detections whose centre lies inside the
   suspect, shifted back by the crop offset into image coordinates.
4. **Accept only if every check passes.** This combines spatial, structural and
   confidence evidence:
   - **Structure:** at least 2 boxes, none column-like (each under 2× the median
     line thickness).
   - **Spatial:** together they cover at least 50% of the suspect's height.
   - **Text:** more characters than the suspect.
   - **Confidence:** mean confidence at least the suspect's.

   Otherwise the original box is kept.
5. **Remove duplicates.** A candidate overlapping a *kept* pass-1 box (at least
   half of the smaller box) is dropped, so reliable original detections win.
6. **Record provenance.** Each output box records `source` (`pass1` or `pass2`),
   which pass-1 box it replaced (`replaces`), the crop, the parameters and its
   original `pass1_index`. Each prediction carries a decision log: every
   suspect, every attempt, and why it was accepted or rejected.

**Stage B: short-token re-reading** (evaluated, not adopted).

- **Scope.** Quantities that pass 1 never *detected* cannot be located without
  row structure, which is the next phase. Stage B therefore re-reads *detected*
  tokens of at most 3 characters with confidence below 0.7.
- **Method.** Crop each token with padding of 0.6 line thicknesses, magnify 2×
  with cubic interpolation, and re-read it.
- **Acceptance.** The new reading is accepted only if confidence rises by at
  least 0.15, the new box overlaps the old one (at least half of the smaller
  box), and the text keeps a similar length.

**Experiment.** The same unchanged evaluation and the same Phase 7A selection
rule, relative to the first-pass-only control. Each variant's predictions are
cached under the control's identity plus the two-pass version and
configuration.

## 2. Results

### 12-receipt subset

Full tables are in `two-pass-subset-cpu/comparison.md`.

| | Control | Stage A | Stage A + B |
| --- | --- | --- | --- |
| UniqueData item error | 40.0% | **37.7% (−2.2)** | 37.6% (−2.4) |
| UniqueData item coverage | 92.8% | 100% | 100% |
| Column merges (GT lines inside) | 13 (59) | 8 (36) | 8 (36) |
| SROIE / CORD full-text error | 20.7% / 15.0% | 20.6% / 15.0% | 20.6% / 15.0% |
| CORD quantities: detected / read exactly | 47.8% / 26.1% | unchanged | unchanged |
| Extra time per image, SROIE / CORD / UniqueData | – | 0.1 / 0.0 / 0.4 s | 1.9 / 0.2 / 3.9 s |

### All 40 dev receipts

Run as a check because the subset gain was concentrated in one image. Full
tables are in `two-pass-full-dev-cpu/comparison.md`.

| | Control | Stage A | Stage A + B |
| --- | --- | --- | --- |
| UniqueData item error | 35.0% | **33.0% (−2.0)** | 32.9% (−2.1) |
| UniqueData item coverage | 95.8% | 100% | 100% |
| UniqueData column merges (GT lines inside) | 15 (81) | 8 (36) | 8 (36) |
| SROIE full-text / end-to-end error | 22.6% / 24.2% | unchanged | 22.7% / 24.2% |
| CORD full-text / end-to-end error | 19.9% / 18.5% | unchanged | unchanged |
| Suspects tried / split (all datasets) | – | 16 / 8 | 16 / 8 |
| Extra time per image, SROIE / CORD / UniqueData | – | 0.0 / 0.8 / 0.2 s | 1.3 / 2.8 / 2.8 s |

Where stage A changed the outcome:

- **uniquedata-03: 53.5% → 47.8% item error.** Four column merges split into
  per-line prices ("6.98" 1.00, "9.72" 0.98, "2.60" 0.91, …), which were tall
  boxes read as `M`, `W` or `HI`. Item coverage went from 82% to 100%.
- **uniquedata-18: 33.3% → 29.1%.** Both tax-flag column merges were split.
- **uniquedata-09:** the last merge (`H`, confidence 0.04) split into 4 lines.
  Item error is unchanged.
- **sroie-0134:** a 2-line `8.3` box was split.

Where the checks kept the original, correctly:

- **uniquedata-03, `8` (0.98):** the candidates were less confident.
- **uniquedata-02 and 14:** stricter linking found only one box, or the merge
  survived, so the attempt was rejected. It does not fix every merge.
- **cord-0065, 4 suspects:** tall single glyphs on a large, downscaled image.
  None is a real merge by the evaluation measure, and all were rejected. These
  false alarms cost about 12 s on that image (0.8 s per CORD image on average).

The item *matched-only* error rises slightly (+0.8 points on full dev). That is
expected: lines that were previously missed are now matched, and their imperfect
text counts in the matched-only score. The end-to-end error, which counts misses
too, falls.

Stage B accepted 77 re-reads (24 SROIE, 9 CORD, 44 UniqueData) but moved no
metric meaningfully: about −0.1 points on UniqueData, +0.1 on SROIE end-to-end,
and nothing on quantities. Magnifying an already-detected token rarely changes
what EasyOCR reads.

## 3. Limitations

- The gain is modest (−2 points) and comes from 3 of 10 UniqueData photos. On
  public data, merges are frequent only on tightly printed US thermal receipts.
- When stricter linking alone can't split a merge (uniquedata-14), it stays.
- Suspect detection needs pass 1 to have produced enough horizontal boxes to
  estimate the line thickness.
- The crop is run at `mag_ratio=1.5` of the crop. On images where pass 1 was
  capped by `canvas_size` (≥ 1707 px), the crop is seen at a slightly larger
  scale than in pass 1.

## 4. Recommendation

Adopt **stage A** as the second pass of the OCR pipeline: about −2 points of
item error, 100% item coverage, half the column merges, no regressions, and
0.2 s extra per phone photo. Do **not** adopt stage B.

```
img = preprocess.load(path)                                     # validation, EXIF, HEIC refusal
first = OCREngine.predict_arrays(img.rgb, img.grey, info, readtext_params={"min_size": 5, "mag_ratio": 1.5})
final = two_pass.refine(engine, img, first.to_dict(), {"min_size": 5, "mag_ratio": 1.5}, {"stages": ("A",)})
```

The next step is spatial receipt reconstruction, grouping boxes into rows. That
is also the right place to infer missing quantity positions, which stage B could
not address.

## 5. Reproducing

All commands run from `backend/`:

```bash
.venv/bin/python -m ocr.experiments two-pass          # 12 dev receipts
.venv/bin/python -m ocr.experiments two-pass --full   # all 40 dev receipts
.venv/bin/python -m pytest ocr/tests -q               # 184 passed
```
