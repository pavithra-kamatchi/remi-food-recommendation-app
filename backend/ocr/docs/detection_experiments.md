# EasyOCR detection-parameter experiments (Phase 7A)

**Question.** Can changes to EasyOCR's *detection* parameters fix the baseline's
main failures before we write any custom preprocessing? Those failures are:

- missed single characters and quantities;
- whole price columns merged into one box;
- 48.3% end-to-end error on UniqueData grocery items.

**Answer.** Partly, yes. `min_size=5` together with `mag_ratio=1.5` changes
results on the 40 development receipts as follows:

- UniqueData item error falls from 48.3% to **35.0%**.
- Detection of single-character regions improves by 12.5 points on SROIE and 20.0
  points on CORD.
- CORD quantity detection rises from 45.5% to 62.1%.
- No guarded metric gets worse.

It costs about 1.3× CPU time on SROIE and CORD and 2.1× on UniqueData. Column
merges are only partly fixed. A detector-only diagnostic shows they come mainly
from CRAFT's *link* map, so `link_threshold`, not box grouping, is the right lever.

Facts about this run:

- Run on 2026-12-09, on CPU, with EasyOCR 1.7.2.
- **Only development receipts were used. The 38 held-out test receipts were not
  read.** The runner refuses any id outside the dev split and has no override.
- The baseline engine's default behaviour is unchanged. Re-running it on all 40
  dev receipts reproduced the cached predictions exactly (40/40).
- All outputs are in `ocr/results/detection_experiments/`, which Git ignores.

## 1. How the parameters work in the installed EasyOCR 1.7.2

This section comes from reading the installed source, not the documentation:
`easyocr.py` (`readtext` and `detect`), `detection.py` (`test_net` and
`get_textbox`), `imgproc.py` (`resize_aspect_ratio`), `craft_utils.py`
(`getDetBoxes_core`) and `utils.py` (`group_text_box`). The pipeline runs these
steps in order:

1. **Resize for CRAFT.** The long side becomes `min(mag_ratio × long side,
   canvas_size)`, padded to a multiple of 32. The recognizer always reads the
   original-resolution grey image, so resizing affects only detection.
2. **CRAFT** produces two half-resolution maps: a *region* map (how likely each
   pixel is the centre of a character) and an *affinity* (link) map (how likely
   it lies between two characters of the same word).
3. **Components.**
   - `region > low_text` OR `link > link_threshold` gives a binary mask.
   - The mask is split into 4-connected components, and components under 10
     map pixels are dropped.
   - A component is kept only if its *peak* region score is at least
     `text_threshold`.
   - Each component is dilated and wrapped in a minimum-area rectangle. Each
     component becomes one box.
4. **Grouping.**
   - Boxes steeper than `slope_ths` are "free" (rotated) boxes and are never
     merged.
   - Horizontal boxes are sorted by centre and split into lines (`ycenter_ths`).
   - Within a line, neighbours are merged left to right (`height_ths`,
     `width_ths`).
   - `add_margin` pads every box.
5. **Size filter.** A final box survives only if its longer side is **greater
   than** `min_size` pixels in the original image.
6. **Recognition** of each box.

| Parameter | Default | Step | What it actually does |
| --- | --- | --- | --- |
| `min_size` | 20 | 5 | Drops final boxes whose longer side, margin included, is ≤ `min_size` original pixels. `0` disables the filter. A lone "1" or "x" about 15 px tall is dropped by the default. |
| `mag_ratio` | 1.0 | 1 | Scales CRAFT's input. It is **capped by `canvas_size`**, so it does nothing for images whose long side is ≥ 2560 px and only partly applies above 1707 px. |
| `canvas_size` | 2560 | 1 | Largest long side CRAFT sees. Larger images are *downscaled* to it whatever `mag_ratio` is. |
| `text_threshold` | 0.7 | 3 | Keeps a component only if its peak region score reaches this. Below `low_text` it filters nothing. |
| `low_text` | 0.4 | 3 | Pixel threshold on the region map. Higher gives thinner components and fewer region-map bridges between lines. |
| `link_threshold` | 0.4 | 3 | Pixel threshold on the link map. Higher means fewer link pixels, so characters and words split apart, and **link bridges between lines disappear**. |
| `width_ths` | 0.5 | 4 | Merges same-line neighbours when the horizontal gap is less than `width_ths` × the box height. It only applies to horizontal boxes on the *same line*. (The function's own default is 1.0; `readtext` passes 0.5.) |
| `height_ths` | 0.5 | 4 | Merges only boxes whose heights differ by less than `height_ths` × the mean height. |
| `ycenter_ths` | 0.5 | 4 | Same-line test: a box's centre must lie within `ycenter_ths` × the mean height of the line's mean centre. |

Two consequences follow directly from the code:

- **Grouping cannot split anything.** `width_ths`, `height_ths` and `ycenter_ths`
  only *join* boxes, horizontally, within a line. A column merge is one CRAFT
  component spanning several lines, so it can only be removed in steps 1–3.
- `threshold`, `bbox_min_score`, `bbox_min_size` and `max_candidates` are
  DBNet-only. CRAFT ignores them (`get_textbox(**kwargs)`), so they are excluded.

### Checking the proposed values

- **`min_size=5`: valid.** It is an integer, and step 3 still drops components
  under 10 map pixels, so this does not let through specks of 1–2 px.
- **`mag_ratio=1.5`: valid, but it has no effect on 5 of the 40 dev images**,
  because `canvas_size` caps them. The detector scale is unchanged for:
  - cord-0025 (scale 0.62), cord-0065 (0.78);
  - sroie-0134 (0.88), sroie-0147 (0.92), sroie-0295 (0.36).

  It also applies only partly to cord-0024, cord-0061, sroie-0229, sroie-0515 and
  uniquedata-14 (scales 1.03–1.45). I kept `canvas_size` at its default, so that
  only one parameter changes, and the reports flag the capped images.
- **`link_threshold=0.6`: valid**, within (0, 1).
- **`width_ths=0.3`: valid, but the code predicts the wrong direction.** Lowering
  it means *less* merging, so item lines fragment more. It cannot affect vertical
  column merges. I ran it as specified to test that prediction, which it
  confirmed.

No value needed changing. The validator (`experiments/config.py`) refuses:

- unknown or non-detection parameters;
- thresholds outside (0, 1);
- a non-integer `min_size` or `canvas_size`;
- `text_threshold` below `low_text`.

## 2. Method

**Inference.**

- `OCREngine.predict` gained an optional `readtext_params` argument.
  - When it is omitted, the call is exactly the baseline's `readtext(path)`, with
    no keyword arguments; a unit test asserts this.
  - When it is given, the overrides are passed through, and the result records
    them along with the complete effective parameters.
  - Parameters that change the output's shape (`detail`, `paragraph`,
    `output_format`) are refused.
- One model is loaded per process and reused for every configuration and image.
- Everything else is held fixed: weights, device (CPU, int8-quantized
  recognizer) and the evaluation code.

**Cache identity** (`experiments/runner.py`).

- A cached prediction is reused only if every field matches:
  - the image's sha256;
  - the device;
  - the EasyOCR and torch versions;
  - the detector and recognizer weight hashes;
  - the int8 flag;
  - **all** `readtext` parameters.
- File names carry a prefix of the identity hash, and the full identity is
  compared on load.
- For the baseline configuration, the Phase 6 cache is reused only after the
  identity recorded in each file is checked to match. It did, for all 40 files.

**Evaluation.**

- The evaluation code from Phases 5–6 is used **unchanged**. That covers
  normalisation, reading order, polygon matching at ≥ 0.5 overlap, and the
  dataset rules.
- Measures added on top of the same matching (`experiments/measures.py`):
  - **Short tokens:** ground-truth regions that are one character after
    normalisation. SROIE and CORD only; UniqueData transcribes whole lines.
    *Detected* means the region belongs to some matched group.
  - **Quantities:** CORD regions labelled `menu.cnt`, `menu.sub.cnt`,
    `total.menuqty_cnt` or `total.menutype_cnt`. No other dataset labels
    quantities.
  - **Unmatched predictions:** SROIE and CORD, where the ground truth is complete.
  - **Column merges:** a predicted box that is:
    - vertical (thicker than it is long, which no text line is);
    - at least 3× the image's median ground-truth line thickness;
    - running fully across at least 2 ground-truth lines.

    A looser 2× rule flagged ordinary one-line boxes, because EasyOCR boxes carry
    margins and receipt lines are tightly spaced. The final rule matches the
    known failures, and found a fourth one (uniquedata-01).
- **Latency.** The Phase 6 cached timings were measured under heavier machine
  load: re-running the identical baseline was up to 5× faster per image. So the
  baseline latency used here is a **same-session re-run** of the unchanged
  baseline (`python -m ocr.experiments repro --all`; identical detections on 40/40
  images). These are single wall-clock runs, so differences under about 20% are
  noise.

**Subset.** Four dev receipts per dataset were fixed from the baseline results
before any experiment ran (`config.SUBSET`):

| Dataset | Receipts | Why |
| --- | --- | --- |
| CORD | 0041, 0011, 0014, 0034 | the most missed short tokens (22); missed quantities (8); merge-heavy (10 merge groups); relatively clean (11% error) |
| SROIE | 0330, 0134, 0618, 0502 | the most missed short tokens (17); downscaled long receipt with misses and merges; 5 single-character misses; clean (11% error, nothing missed) |
| UniqueData | 03, 09, 14, 02 | the three known column-merge failures; a relatively clean photo (6% item error) |

**Selection rule** (in `experiments/report.py`, fixed before any results).

- A configuration is *promising* if it meets at least one of these:
  - it lowers UniqueData item end-to-end error by ≥ 1 point;
  - it raises short-token or CORD quantity detection by ≥ 2 points.
- It must also not worsen any of the following by more than 1 point:
  - SROIE or CORD full-text error;
  - SROIE or CORD end-to-end region error;
  - UniqueData other-labelled error;
  - item error;
  - short-token coverage.
- Latency above 1.5× the baseline is flagged as a cost, not a veto.
- Confidence scores play no part in the rule.
- Promising single changes are combined into **one** configuration. That one, or
  the best single change, is then run on all 40 dev receipts.

## 3. Subset results (12 receipts)

Changes against the baseline are in percentage points. Full tables are in
`results/detection_experiments/subset-cpu/comparison.md`.

| Config | UniqueData item error | Column merges (GT lines inside) | SROIE short-token detection | CORD short-token detection | CORD quantity detection | SROIE / CORD full-text error | CPU time vs baseline (SROIE / CORD / UniqueData) | Rule |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| baseline | 54.5% | 13 (66) | 32.5% | 26.9% | 26.1% | 22.2% / 16.1% | 1 / 1 / 1 | – |
| `min_size=5` | 53.0% (−1.6) | 13 (66) | 52.5% (+20.0) | 30.8% (+3.8) | 34.8% (+8.7) | −0.5 / −0.4 | 1.2 / 0.9 / 1.3 | promising |
| `mag_ratio=1.5` | **39.7% (−14.9)** | 13 (59) | 35.0% (+2.5) | 28.8% (+1.9) | 30.4% (+4.3) | −1.1 / +0.9 | 2.2 / 2.6 / 1.5 | promising, slow |
| `link_threshold=0.6` | 44.6% (−10.0) | **4 (16)** | 30.0% (−2.5) | 26.9% (0) | 26.1% (0) | +0.2 / +0.7 | 1.2 / 1.0 / 1.1 | rejected: SROIE short tokens −2.5 (1 of 40) |
| `width_ths=0.3` | 55.5% (+0.9) | 13 (66) | 30.0% (−2.5) | 26.9% (0) | 26.1% (0) | −0.1 / +0.9 | 1.1 / 1.1 / 0.9 | rejected: CORD end-to-end +1.0, UniqueData other +2.0 |
| **`min_size=5` + `mag_ratio=1.5`** | 40.0% (−14.6) | 13 (59) | **55.0% (+22.5)** | **48.1% (+21.2)** | **47.8% (+21.7)** | −1.4 / −1.1 | 2.2 / 2.6 / 1.6 | promising |

What each configuration did:

- **`min_size=5`** recovers short tokens: 8 more single characters on SROIE, and
  2 more quantities on CORD. It barely touches reading accuracy, and adds a
  handful of detections.
- **`mag_ratio=1.5`** gives CRAFT 1.5× the linear resolution (2.25× the pixels)
  on small phone photos. Words then separate better and line boxes come out tighter, so the
  recognizer reads them better. On UniqueData, matched-only error fell from 49.7%
  to 34.3%. This is the largest single effect.
- **The two combine more than additively on CORD short tokens.** The
  magnification makes small glyphs large enough to form components, and the
  smaller `min_size` keeps the resulting boxes.
- **`link_threshold=0.6`** is by far the best at removing column merges, and also
  cuts item error by 10 points. Under the rule, it was rejected for losing a
  single SROIE short token. I kept the rule as written rather than relax it after
  seeing results. Section 6 explains why it is still the next candidate.
- **`width_ths=0.3`** behaved as the source code predicted:
  - 102 more SROIE boxes and 81 more UniqueData boxes, as words were no longer
    joined;
  - no effect on column merges;
  - small regressions, including uniquedata-14's item error, up 8.3 points.

### The column-merge images

Item end-to-end error, with the number of column-merge boxes in brackets:

| Image | Baseline | `min_size=5` | `mag_ratio=1.5` | `link_threshold=0.6` | `width_ths=0.3` | combined |
| --- | --- | --- | --- | --- | --- | --- |
| uniquedata-03 | 75.8% (7) | 72.8% (7) | 54.7% (8) | 61.3% (**1**) | 75.9% (7) | 53.5% (8) |
| uniquedata-09 | 42.9% (4) | 42.0% (4) | 28.2% (1) | 34.2% (**1**) | 42.6% (4) | 30.2% (1) |
| uniquedata-14 | 51.6% (2) | 51.6% (2) | 51.6% (3) | 49.5% (2) | 59.9% (2) | 51.6% (3) |

- **Stricter linking does fix most column merges.** In 03 the merges fall from 7
  boxes across 33 lines to 1 across 3; in 09, from 4 across 23 to 1 across 4.
  The overlays (`visualizations/*.columns.jpg`) show the prices and their tax
  flags read line by line.
- **Box grouping (`width_ths`) does nothing** for column merges, as expected.
- **Magnification is inconsistent.**
  - It removes 09's merges, but adds merges in 03.
  - On the full run it introduces merges in 18 and 02, though in both cases only
    down the narrow tax-flag column. The prices next to it are read correctly.
  - In 03 it also loses the "TOTAL 144.02" line.
- **uniquedata-14** (a 2448 px photo, so magnification is almost fully capped)
  improves under none of the configurations.

### Why: the CRAFT score-map diagnostic

`python -m ocr.experiments diagnose` writes
`results/detection_experiments/diagnose_craft_maps.md`. For each image it runs
CRAFT once per magnification, then re-runs EasyOCR's own box extraction on the
*same* maps at several thresholds. Grouping and the recognizer are not applied;
it counts detector components only.

| Image | Default (0.4 / 0.4) | link 0.6 | link 0.99 (≈ no links) | low_text 0.6 | low_text 0.5 + link 0.6 |
| --- | --- | --- | --- | --- | --- |
| 01 | 4 merges / 15 lines | 0 | 0 | 2 / 7 | 0 |
| 03 | 6 / 30 | 1 / 3 | 2 / 7 | 1 / 4 | **0** |
| 09 | 4 / 26 | 1 / 4 | 0 | 1 / 5 | **0** |
| 14 | 3 / 13 | 2 / 9 | 0 | 1 / 6 | 1 / 6 |

- Most column merges are bridged through the **link map**.
- The rest are bridged through the region map, where raising `low_text` also
  helps.
- `low_text=0.5` with `link_threshold=0.6` removes every merge in 01, 03 and 09
  at the default magnification.
- Note that link 0.99 also fragments words heavily: 03 goes from 190 to 637
  components.

## 4. All 40 dev receipts: `min_size=5` + `mag_ratio=1.5` vs the cached baseline

Full tables are in `results/detection_experiments/full-dev-cpu/comparison.md`. 52
predictions were reused from cache and 28 were run.

| | Baseline | Combined | Change |
| --- | --- | --- | --- |
| **UniqueData items: end-to-end error** | 48.3% | **35.0%** | −13.3 |
| UniqueData items: matched-only error | 45.1% | 32.2% | −12.9 |
| UniqueData items: detection coverage | 94.1% | 95.8% | +1.7 |
| UniqueData store/date/total: end-to-end error | 31.8% | 22.8% | −9.0 |
| UniqueData column merges (GT lines inside) | 17 (81) | 15 (81) | −2 (0) |
| SROIE full-text error / word error | 23.4% / 62.9% | 22.6% / 62.0% | −0.7 / −0.9 |
| SROIE end-to-end region error | 24.7% | 24.2% | −0.5 |
| SROIE short-token detection | 41.7% | 54.2% | +12.5 |
| SROIE unmatched predictions (precision) | 25 (97.3%) | 35 (96.4%) | +10 (−0.9) |
| CORD full-text error / word error | 21.2% / 65.8% | 19.9% / 64.1% | −1.3 / −1.7 |
| CORD end-to-end region error | 20.1% | 18.5% | −1.7 |
| CORD region coverage | 83.4% | 87.7% | +4.3 |
| CORD short-token detection | 25.9% | 45.9% | +20.0 |
| CORD quantities: detected / read exactly | 45.5% / 12.1% | 62.1% / 24.2% | +16.7 / +12.1 |
| CPU s/image, same session (SROIE / CORD / UniqueData) | 8.4 / 8.4 / 6.2 | 11.1 / 10.7 / 13.2 | ×1.3 / ×1.3 / ×2.1 |

The subset results hold on the full development set, and the rule finds no
regressions. Per image, the UniqueData picture is mixed:

| Image | Item error, baseline → combined | What happened |
| --- | --- | --- |
| 01 | 40.3% → 16.3% | all 4 column merges gone |
| 03 | 75.8% → 53.5% | improved, though column merges rose to 8 |
| 09 | 42.9% → 30.2% | merges mostly gone |
| 11 | 29.8% → 18.4% | improved |
| 18 | 39.5% → 33.3% | improved; prices now read on every line |
| 00 | 22.4% → 19.7% | improved |
| 14 | 51.6% → 51.6% | unchanged |
| 02 | 5.5% → 7.9% | worse: the trailing tax flags (`X`, `0`) are no longer read with their lines |
| 13 | 50.0% → 56.7% | worse; one annotated line |
| 15 | 80.0% → 160.0% | worse by the score only (see below); one annotated line |

**uniquedata-15** is an evaluation artefact, not a worse reading. The combined
configuration now reads `DIABETES 0681 13131172H` correctly. A new detection from
an unannotated neighbouring line overlaps the ground-truth line by more than half
its own area, so the matcher adds its text as insertions. This is the documented
behaviour of the matching rule (overlap / smaller area ≥ 0.5) on partial ground
truth, not a new bug. Images 13 and 15 each have a single annotated item line, so
they carry little weight in the corpus rate.

## 5. Evaluation bug found and fixed

In `evaluation/evaluate.py`, words from unmatched predictions were added to the
end-to-end word counts as `ErrorCounts(words, 0, 0)`. The edit distance was right,
but `hyp_len` was 0 instead of the number of words.

`hyp_len` is never used in any rate or table, so **no reported metric changes**. I
fixed it, added a test, and recomputed the Phase 6 baseline evaluation from cache:
`aggregate.json` and `aggregate.md` are identical to before. Every experiment
output was produced, or regenerated from cache, after the fix.

## 6. Trade-offs and recommendation

**Recommended detection configuration: `min_size=5`, `mag_ratio=1.5`**, all other
parameters at EasyOCR defaults.

- Of the configurations tested, it is the only one that improves both goals,
  across all three datasets, without regressions.
- It is an *opt-in* setting: `OCREngine.predict(path, readtext_params={"min_size": 5, "mag_ratio": 1.5})`.
- The engine's default stays EasyOCR's, so the baseline remains reproducible.

Costs and caveats:

- **CPU time** rises 1.3× on SROIE and CORD and **2.1× on UniqueData phone
  photos**, about 13 s per image on this machine. For an app this is the main
  cost.
- **It only partly fixes column merges** (17 → 15 boxes). Magnification can
  create new merges down narrow tax-flag columns.
- **It adds a few false detections** on SROIE: 10 more unmatched predictions.
- **It doesn't help large photos.** `mag_ratio` has no effect at or above 2560 px
  (uniquedata-14 is unchanged), so for phone images the gain depends on
  resolution.
- **The evidence base is small.** There are 10 UniqueData dev receipts (118 item
  lines), two of which have a single annotated item. Inference is deterministic,
  so the differences come from the configuration, but how far they generalise
  beyond these receipts is uncertain.

Suggested next detection experiment, **not run here**: add stricter linking on
top of the recommendation, either `link_threshold=0.6` or `low_text=0.5` with
`link_threshold=0.6`.

- On its own, `link_threshold=0.6` removed most column merges and cut item error
  by 10 points.
- It was rejected only for losing one SROIE short token, and the diagnostic shows
  it attacks the actual cause of the merges.
- It should be measured on all 40 dev receipts against the recommendation, with
  the same rule.

Not done, as instructed: preprocessing, text correction, row reconstruction and
any work on the test split.

## 7. Reproducing

All commands run from `backend/`. Outputs go to `ocr/results/detection_experiments/`,
which Git ignores.

```bash
.venv/bin/python -m ocr.experiments repro --all          # baseline reproducibility + same-session latency
.venv/bin/python -m ocr.experiments subset               # the four single-parameter configs, 12 receipts
.venv/bin/python -m ocr.experiments subset --combine min_size_5 mag_ratio_1.5
.venv/bin/python -m ocr.experiments full --combine min_size_5 mag_ratio_1.5   # all 40 dev receipts
.venv/bin/python -m ocr.experiments diagnose             # CRAFT score-map diagnostic
.venv/bin/python -m pytest ocr/tests -q                  # 144 tests
```

Outputs, under `ocr/results/detection_experiments/`:

| Path | Contents |
| --- | --- |
| `predictions/<config>/<id>.<key>.json` | Cached predictions; each records its full identity. |
| `subset-cpu/` and `full-dev-cpu/` | `comparison.md` and `comparison.json`; per configuration, `per_image.json`, `extra.json` and `aggregate.json`. |
| `subset-cpu/visualizations/` and `full-dev-cpu/visualizations/` | Side-by-side overlays per receipt, all panels cropped to the same frame. `*.columns.jpg` zooms in on column merges. |
| `baseline_repro.json` | Exact-reproduction check and same-session timings. |
| `diagnose_craft_maps.{md,json}` | The CRAFT score-map diagnostic. |
