# Image input and preprocessing (Phase 7B)

**Question.** Do classic image preprocessing methods help on top of the detection
configuration chosen in Phase 7A (`min_size=5`, `mag_ratio=1.5`)? The methods
tested were CLAHE contrast enhancement, adaptive thresholding and deskewing.

**Answer: no, not with the parameters tested.**

- None of the three methods met the selection rule on the 12-receipt development
  subset.
- CLAHE and adaptive thresholding made grocery-item recognition clearly worse.
- Deskewing was neutral overall: it helped one photo and hurt two.

**Recommended pipeline:** keep the Phase 7A configuration with **no optional
preprocessing**. Use the new input module (`ocr/preprocess.py`) for decoding,
validation and EXIF orientation.

Facts about this run:

- Run on 2026-12-09 on CPU, with EasyOCR 1.7.2 and the Phase 7A configuration.
- **Only development receipts were used; the 38 held-out test receipts were not
  read.**
- No run on all 40 dev receipts was done, because no method qualified.
- Generated files are in `ocr/results/detection_experiments/preprocess-subset-cpu/`,
  which Git ignores.

## 1. Image input (`ocr/preprocess.py`)

### Decoding identical to the baseline's

From a file path, EasyOCR decodes the image twice:

- the detector gets an **RGB** image from `easyocr.imgproc.loadImage`
  (scikit-image);
- the recognizer gets a **grey** image from `cv2.imread(IMREAD_GRAYSCALE)`.

EasyOCR's own numpy-array input is *not* equivalent. It treats a 3-channel array
as BGR, so it would give the detector the wrong channel order and compute
greyscale with the wrong weights.

`preprocess.load` therefore reproduces the path decoding exactly, using the same
two decoders. `OCREngine.predict_arrays` then hands that pair to the
**unchanged** `readtext`, through a temporary, locked hook on
`easyocr.easyocr.reformat_input`.

This route was checked twice:

- **12 dev receipts:** the array route with no preprocessing gave detections
  identical to the cached Phase 7A control on 12 of 12 images.
- **Real-model unit test:** the array route matches the path route with both the
  default and the Phase 7A parameters.

The file-path `predict` is unchanged: a unit test asserts it still calls exactly
`readtext(path)`.

### Validation

`load` raises the engine's existing error types:

| Input | Result |
| --- | --- |
| Missing file | `ImageNotFoundError` |
| Undecodable, truncated, or the two decoders disagree on size | `InvalidImageError` |
| A format other than JPEG, MPO, PNG, WEBP or BMP | `UnsupportedImageError` |
| More than 8 bits per channel | `UnsupportedImageError` (`InvalidImageError` if decoding fails first) |
| HEIC/HEIF, recognised by its `ftyp` brand | `UnsupportedImageError`, with a message asking for JPEG |

The original file is only ever read; a test checks its bytes are unchanged.

### EXIF orientation

The baseline engine *refuses* EXIF-rotated images, because EasyOCR's two loaders
disagree about orientation. `load` handles them properly:

1. Both decoders read the stored pixels without applying orientation; OpenCV's
   auto-rotation is turned off.
2. Pillow's EXIF transpose for the orientation value (1–8) is applied identically
   to the RGB and grey arrays.
3. The geometric transform is recorded.

Tests check all 8 orientations pixel-for-pixel against
`PIL.ImageOps.exif_transpose`, and check the recorded matrix against the position
of a single marker pixel. None of the 78 dataset images (40 dev, 38 test) carries
an orientation tag, so this matters mainly for our own iPhone photos.

### Coordinate systems

There are two:

- **Stored:** the file's pixel grid, decoded without EXIF. All annotations and
  all cached predictions use it.
- **Processed:** the arrays given to OCR, upright and possibly deskewed.

Every `preprocess.Image` carries `forward`, a 3×3 affine matrix (stored →
processed, pixel-centre convention), built up step by step, plus a log of the
steps. The runner maps every OCR polygon back with the inverse matrix **before**
spatial evaluation. Each saved prediction keeps both `polygon` (file coordinates)
and `polygon_processed`, along with the matrix. Rotation uses an enlarged canvas
so that nothing is cropped. Round trips and agreement with `cv2.warpAffine` are
tested.

### HEIC: decided against a HEIC decoder

The iOS app (`ios/Remmi`) has a scan screen but **no capture or upload code
yet**. When that is written, the simplest reliable option is for the app to
upload JPEG, for example with `UIImage.jpegData(compressionQuality:)` or a
PhotosPicker item loaded as JPEG. Then:

- the backend needs no HEIC decoder (`pillow-heif` isn't installed, and adding it
  would bring in a native libheif dependency);
- the backend still refuses HEIC with a clear message, so a mistake fails loudly
  instead of silently.

JPEGs from iOS may store the camera's raw pixel orientation plus an EXIF
orientation tag, rather than rotated pixels. `load` handles both. The frontend
was not modified.

## 2. Preprocessing methods

The parameters are reasonable starting values, not tuned; there was no grid
search.

### CLAHE: Contrast Limited Adaptive Histogram Equalization

- **How it works.** The image is divided into tiles, and each tile's histogram
  is equalised. Each histogram is first clipped at `clip_limit` times the mean
  bin count, and the excess is spread out, which limits noise amplification.
  Tiles are blended bilinearly.
- **Where it is applied.** On luminance only: the LAB L channel of the RGB image
  (for the detector) and the grey image (for the recognizer). Colour is kept.
- **Parameters.** `clip_limit=2.0`, `tile_grid=8` (an 8 × 8 grid of tiles).
- **Target failure.** Faded or low-contrast print. In the baseline, for example,
  CORD-0068 read `TOTAL` as `10 |AL`, and SROIE-0229 had faded dot-matrix text.

### Adaptive thresholding

- **How it works.** Each pixel becomes white if it is brighter than the
  Gaussian-weighted mean of its `block` × `block` neighbourhood minus `c`, and
  black (ink) otherwise. Unlike a single global threshold, this copes with
  shadows and uneven lighting.
- **Parameters.**
  - `block`: an odd number of pixels equal to 2.5% of the shorter image side,
    with a minimum of 15. That is a few character heights on these receipts:
    15 px on a 600 px photo, 61 px on a 2448 px one.
  - `c=10`.
- **Target failure.** Uneven lighting, creases and shadows in phone photos, and
  background texture behind the text.

### Deskew: projection-profile skew estimation, with safeguards

- **Building a text mask.** Downscale to at most 1000 px on the long side, then
  apply a local mean threshold (inverted) to get an ink mask. A local threshold
  avoids treating dark table backgrounds as ink.
- **Scoring an angle.** Rotate the mask by that angle. Compute each row's ink
  density: ink pixels divided by image pixels in that row, ignoring rows less
  than half covered by the image. The score is the sum of squared differences
  between adjacent rows. When text lines are level, rows alternate sharply
  between inked and empty, and the score peaks.
- **Searching.** Try −10° to +10° in 0.5° steps, then refine to 0.1° around the
  best.
- **Rotating.** Rotate both arrays by the best angle about the centre, onto an
  enlarged canvas, with replicated borders and cubic interpolation.

Every safeguard leaves the image untouched and records why:

| Safeguard | Condition | Why |
| --- | --- | --- |
| Ink fraction | outside 0.5%–35% | too little or too much ink to define text rows |
| Search limit | optimum at ±10° | an optimum at the edge of the range is unreliable, or the photo is rotated more than deskew should handle |
| Minimum angle | under 0.5° | rotating costs interpolation blur for no benefit |
| Profile gain | less than 5% above the 0° score | no clear text-line alignment |
| Peak prominence | best score under 1.5× the median over all angles | no dominant angle (see below) |
| Ambiguity | an angle at least 2° away scores within 2% of the best | two competing orientations |

The deskew was fixed twice before any result was used:

- **Density instead of raw row sums.** A unit test on pure noise exposed a bias.
  Rotating within a fixed frame leaves empty corner triangles, and their ramps
  scored highly at small non-zero angles. Measuring row *density* removes them.
- **The prominence safeguard.** Pure noise still produced a peak up to 32% above
  the median, while real receipts on the dev subset scored at least 1.9× and
  synthetic pages at least 35×.

The threshold of 1.5 was set from the noise measurements. The closest real case
is uniquedata-14, at 1.89. The corrected algorithm is versioned (`deskew` v2) in
the cache identity. The first subset run used v1; its deskew predictions were
discarded and the method was re-run with v2. The two versions made the same
apply/skip decision on all 12 receipts, and changed one angle by 0.1°.

- **Target failure.** Tilted phone photos. Rotated lines become rotated "free"
  boxes that EasyOCR never groups, and in the baseline they produced tilted
  boxes that ran across neighbouring lines.

## 3. Method

- **Control:** `min_size=5`, `mag_ratio=1.5` with file-path input and no
  preprocessing. The cached Phase 7A predictions and timings are reused.
- **Variants:** the same detection configuration and model on arrays from
  `preprocess`, one method at a time, on the same 12 dev receipts as Phase 7A.
- **Evaluation:** unchanged, using the same metrics and the same column-merge
  measure. Polygons are mapped to file coordinates before matching.
- **Cache identity:** everything from Phase 7A, plus the preprocessing method,
  its complete parameters, the algorithm version and the input route. Without
  preprocessing the identity is exactly the Phase 7A one, which is why the
  control could be reused.
- **Selection rule:** Phase 7A's rule, applied relative to the control.
  - A method must lower item error by at least 1 point, or raise short-token or
    quantity detection by at least 2 points.
  - It must not worsen any guarded metric by more than 1 point.
  - Latency is total time: decoding plus preprocessing plus OCR.
- **Latency is approximate.** Times come from single runs; differences under
  about 20% are noise. The control's timings are from the Phase 7A session.

## 4. Results (12 dev receipts)

Changes from the control are in percentage points. Full tables, including the
per-image column-merge table and every deskew decision, are in
`preprocess-subset-cpu/comparison.md`.

| | Control | Array route, no preprocessing | CLAHE | Adaptive threshold | Deskew |
| --- | --- | --- | --- | --- | --- |
| UniqueData item error, end to end | 40.0% | 40.0% (0) | 48.4% (+8.5) | 51.2% (+11.2) | 40.9% (+0.9) |
| UniqueData item detection coverage | 92.8% | 92.8% | 89.9% | 94.2% | 89.9% |
| UniqueData store/date/total error | 20.4% | 20.4% | 19.0% (−1.4) | 17.7% (−2.7) | 17.0% (−3.4) |
| UniqueData column merges (GT lines inside them) | 13 (59) | 13 (59) | 12 (65) | 16 (83) | 12 (59) |
| SROIE full-text error | 20.7% | 20.7% | 19.8% (−0.9) | 23.0% (+2.3) | 20.7% (0) |
| SROIE end-to-end region error | 22.2% | 22.2% | 21.0% (−1.2) | 24.1% (+1.9) | 22.2% (0) |
| SROIE single-character detection | 55.0% | 55.0% | 45.0% (−10.0) | 57.5% (+2.5) | 55.0% (0) |
| CORD full-text error | 15.0% | 15.0% | 15.0% (0) | 17.2% (+2.2) | 15.2% (+0.2) |
| CORD end-to-end region error | 13.2% | 13.2% | 13.0% (−0.2) | 16.1% (+3.0) | 13.4% (+0.3) |
| CORD single-character detection | 48.1% | 48.1% | 48.1% | 44.2% (−3.8) | 48.1% |
| CORD quantities: detected / read exactly | 47.8% / 26.1% | same | same | 43.5% / 17.4% | same |
| Images rotated | – | – | – | – | 4 of 12 (cord-0014; uniquedata-03, 09, 14) |
| Decoding + preprocessing, mean s/image | 0 (inside OCR) | 0.0–0.2 | 0.0–0.2 | 0.0–0.2 | 0.1–0.3 |
| **Outcome under the rule** | – | parity check: 12/12 identical | not promising | not promising | not promising |

Why each method was rejected:

- **CLAHE:** item error +8.5 points and SROIE single characters −10 points.
- **Adaptive threshold:** item error +11.2 points, and regressions on SROIE and
  CORD full-text and end-to-end error.
- **Deskew:** no gain on either primary goal; item error +0.9 points.

Preprocessing adds 0.3 s per image at most. Total latency changes are within
noise for all three methods.

### What the overlays show

`preprocess-subset-cpu/visualizations/<id>.<method>.jpg` has three panels: the
control on the original, the method's detections on its *processed* image, and
the same detections mapped back onto the original.

- **CLAHE makes column and line merging worse on dense thermal print.** On
  uniquedata-03 it raises the local contrast of closely spaced rows, and CRAFT
  then joins neighbouring lines into multi-line blocks: "HRI CL CHS / HRI 12 /
  HRI CL PEP" becomes one box, and the price column becomes tall blocks. Item
  error goes from 53.5% to 74.6%, and the lines inside column merges from 38
  to 49. Its one mild benefit is on SROIE scans: full-text error −0.9 points,
  end-to-end −1.2. But it also loses 4 of 40 single characters there; small
  glyphs probably merge into neighbouring components.
- **Adaptive thresholding removes the grey-level information both models were
  trained on.** Thin strokes break up, and noise from paper texture and creases
  becomes ink. Errors rise on every dataset: CORD quantities read exactly fall
  from 26.1% to 17.4%, and UniqueData column merges rise from 13 to 16 (lines
  inside from 59 to 83).
- **Deskew works as designed, but the net effect is neutral.**
  - It levels the 4 tilted photos correctly; the processed uniquedata-09 is
    visibly level and loses its last column merge. It leaves the other 8 images
    untouched: all estimated under 0.5° and skipped as "rotation unnecessary".
  - **uniquedata-14:** item error falls from 51.6% to 44.0%, and lines are read
    much more accurately ("VFUS ENG POM 005100024543 F 7.48" was
    `{FIS ENG POT 0051000214 F 7. 48`, and is now nearly exact). But two lines
    are lost: "DAWN ORIG" is no longer detected, and two identical "PKGTAPE"
    lines merge into one box.
  - **uniquedata-03 and 09** get slightly worse (+1.3 and +2.3 points).
  - **cord-0014** (1.4°) is essentially unchanged.
  - Part of the reason the gain is small: `mag_ratio=1.5` already makes EasyOCR
    handle these slight tilts fairly well. Interpolation blur and the enlarged,
    border-replicated canvas also cost something.

## 5. Limitations

- The subset has only 12 receipts, with 69 annotated item lines on its 4
  UniqueData photos. Only 4 of the 12 images are tilted enough to deskew, so the
  deskew result rests on 4 images.
- Only one parameter setting per method was tried, as instructed. A milder CLAHE
  (for example `clip_limit=1.0`), or one applied only to the recognizer's grey
  image, might behave differently. That was not tested.
- These conclusions are about EasyOCR's pretrained CRAFT detector and CRNN
  recognizer, which were trained on natural grey-level images. They may not hold
  for other engines.
- Latency comes from single CPU runs. The control's timings are from the Phase 7A
  session.

## 6. Recommended pipeline

```
preprocess.load(path)                           # validate, decode, apply EXIF orientation (+ refuse HEIC)
  -> OCREngine.predict_arrays(img.rgb, img.grey, info,
                              readtext_params={"min_size": 5, "mag_ratio": 1.5})
  -> img.to_stored(polygons)                    # back to file coordinates (identity without EXIF rotation)
```

- Use no CLAHE, no thresholding and no deskew by default.
- Deskew stays available, with its safeguards, for later re-testing on our own
  tilted iPhone photos, which the public datasets represent poorly.
- For images without EXIF rotation, this pipeline gives exactly the same
  predictions as the Phase 7A configuration on file paths (12/12 identical).

## 7. Reproducing

All commands run from `backend/`:

```bash
.venv/bin/python -m ocr.experiments preprocess                 # control + array_identity + 3 methods, 12 dev receipts
.venv/bin/python -m ocr.experiments preprocess --methods deskew --full   # only if a method qualifies (not run)
.venv/bin/python -m pytest ocr/tests -q                        # 172 passed, 0 failed
```

Predictions are cached in `results/detection_experiments/predictions/pre_<method>/`,
with the preprocessing record and both polygon sets stored in each file.
