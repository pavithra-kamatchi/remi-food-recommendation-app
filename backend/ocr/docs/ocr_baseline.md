# Baseline OCR engine (Phase 4)

`ocr/ocr_engine.py` runs EasyOCR's pretrained English models on an image, with
no changes, and saves every prediction as JSON. Later improvements
(preprocessing, row reconstruction, parsing) are measured against this
baseline. It does no preprocessing, filtering, correction, row merging or
evaluation.

## How the pipeline works

```
image file ─► EasyOCR loader ─► CRAFT detector ─► box grouping ─► crop each box ─► recognizer ─► [(polygon, text, confidence), ...]
              (pretrained library code, default parameters, untouched)                                 │
                                                                     ocr_engine.py: validate input, time, record, serialise to JSON
```

**1. Loading (EasyOCR).** `readtext(path)` reads the file twice: in colour
with scikit-image for the detector, and in greyscale with OpenCV for the
recognizer.

**2. Detection: CRAFT (pretrained, `craft_mlt_25k.pth`).** CRAFT (Character
Region Awareness for Text detection) is a VGG-16-based fully convolutional
network. The image is resized so its longer side fits `canvas_size=2560`.
CRAFT then predicts two heat maps: how likely each pixel is to be the centre
of a character (region score), and how likely it is to lie between two
characters of the same word (affinity score). EasyOCR thresholds these maps
(`text_threshold=0.7`, `low_text=0.4`, `link_threshold=0.4`) and finds the
connected components, giving word-level boxes. It then merges nearby boxes on
the same line into longer horizontal boxes (`slope_ths`, `ycenter_ths`,
`height_ths`, `width_ths`, `add_margin`) and drops boxes smaller than
`min_size=20` px. Steeply tilted text stays as separate 4-point "free" boxes.

**3. Recognition: `english_g2` (pretrained).** Each box is cut from the
greyscale image, straightened if it was a free box, and resized to a height
of 64 px. A CRNN-style network reads it: a convolutional feature extractor, a
bidirectional LSTM over the horizontal sequence, and a CTC output over 96
characters (digits, ASCII punctuation, space, €, A–Z, a–z) plus the CTC blank. `decoder="greedy"`
picks the most likely character at each step. The **confidence** is
EasyOCR's own score derived from those character probabilities. It is not a
calibrated probability. A crop whose confidence falls below `contrast_ths=0.1` is
re-read with its contrast boosted (`adjust_contrast=0.5`), and the more
confident of the two readings is kept.

**What is pretrained and what is ours.**

| Part | Owner | Changed? |
| --- | --- | --- |
| CRAFT weights, recognizer weights | EasyOCR (pretrained by its authors) | No: loaded as published. SHA-256 recorded in every result |
| Loading, resizing, thresholds, box merging, the `min_size` filter, decoding | EasyOCR library code | No: library defaults, all recorded in `engine.readtext_params` |
| int8 quantization of the recognizer on CPU | EasyOCR default (`quantize=True`) | No: recorded as `recognizer_int8_quantized` |
| Input validation, device choice, loading the models once, timing, version/hash records, JSON output, CLI, test-split guard | **ours** (`ocr_engine.py`) | Does not alter predictions |

So "unmodified" means EasyOCR exactly as a user of the library gets it by
default. We add no thresholds of our own, but EasyOCR's own defaults
(`min_size`, the detection thresholds) still decide which regions exist.

## Running it

```
cd backend && source .venv/bin/activate
python -m ocr.ocr_engine ocr/data/receipts/sroie/images/sroie-train-0058.jpg            # CPU baseline
python -m ocr.ocr_engine ocr/data/receipts/sroie/images/sroie-train-0058.jpg --device mps
python -m ocr.ocr_engine some/photo.jpg --out /tmp/photo.json --image-id my-photo
```

- The default output is `ocr/results/ocr_baseline/<device>/<image id>.json`
  (git-ignored).
- If the image is a prepared dataset sample, it is matched by sha256 to the
  manifests. Its sample id becomes the image id, and its dataset and split are
  recorded.
- **Images in a held-out test split are refused** unless `--allow-test` is
  given. That flag is for final evaluation only.
- Exit codes: `0` success; `2` bad input (missing, not an image, unsupported
  format, EXIF-rotated, test split); `3` model weights or device unavailable;
  `4` EasyOCR failed during inference.
- Weights are expected in `~/.EasyOCR/model/`. Downloading is off by default
  so runs never fetch models silently. Pass `--download` once, or see
  `backend/README.md`.

## Public interface

```python
from ocr.ocr_engine import OCREngine, inspect_image, OCRError

engine = OCREngine(device="cpu")      # "cpu" (default, the baseline) or "mps"
                                      # options: model_dir=..., download_enabled=False
result = engine.predict(path, image_id=None)   # -> OCRResult; reuse `engine` for every image
result.detections                     # [Detection(index, polygon, text, confidence)], EasyOCR's order
result.to_dict() / result.to_json() / result.save(path)
inspect_image(path)                   # validation + {path, width, height, format, sha256}
```

| Exception (all subclass `OCRError`) | When |
| --- | --- |
| `ImageNotFoundError` | path missing or not a file |
| `InvalidImageError` | not decodable: corrupt, truncated, empty, or an unknown format such as HEIC |
| `UnsupportedImageError` | a real image but not JPEG/MPO/PNG/WEBP/BMP, or it carries an EXIF rotation |
| `ModelUnavailableError` | weights missing (downloads off) or failed to load |
| `DeviceUnavailableError` | `mps` requested but not available |
| `InferenceError` | EasyOCR raised on a valid image, or returned something malformed |

`OCREngine(device=...)` with any other device name raises `ValueError`.

### Result JSON (`ocr-result/0.1`)

```jsonc
{
  "schema": "ocr-result/0.1",
  "image":  {"id", "path", "width", "height", "format", "sha256", "dataset"?, "split"?},
  "engine": {"library": "easyocr", "languages": ["en"], "device": "cpu",
             "versions": {"easyocr", "torch", "torchvision", "python", "platform"},
             "torch_num_threads": 4,
             "detector":   {"name": "craft", "weights": "craft_mlt_25k.pth", "sha256"},
             "recognizer": {"name": "english_g2", "weights": "english_g2.pth", "sha256"},
             "recognizer_int8_quantized": true,
             "readtext_params": { /* every EasyOCR default used */ }},
  "timing": {"inference_seconds", "model_load_seconds", "call_index", "note"},
  "run":    {"created_at", "argv"},
  "num_detections": 42,
  "detections": [{"index": 0, "polygon": [[x, y] x4], "text": "…", "confidence": 0.83}]
}
```

- Polygons are EasyOCR's 4 points in original-image pixels. Merged horizontal
  boxes have integer corners (top-left, top-right, bottom-right, bottom-left);
  free boxes may have float coordinates. Values are written exactly as
  returned. NumPy numbers become plain JSON numbers without rounding.
- Every detection is kept, including empty text and confidences near zero.
- `inference_seconds` times only the `readtext` call. It excludes model
  loading and our input validation.

## Design decisions

- **One `Reader` per engine.** Model loading takes 3–6 s here. `OCREngine`
  creates the reader once in `__init__`, and `predict` reuses it.
  `reader_factory` lets tests substitute a fake reader.
- **CPU is the reference baseline.** On CPU, EasyOCR quantizes the recognizer
  to int8; on MPS it doesn't. So the two devices can differ slightly. Every
  result records the device and the quantization flag. Compare results only
  within one device.
- **The file path goes to EasyOCR,** not an array we decoded ourselves.
  Decoding with our own code would mean choosing colour order and alpha
  handling, which would quietly be preprocessing. We only open the file
  beforehand to validate it and record its facts.
- **EXIF-rotated photos are refused, not silently mis-read.** EasyOCR's
  colour loader ignores EXIF orientation, while its greyscale loader applies
  it. On such a photo the detector and the recognizer would see differently
  rotated images. None of the prepared images carry a rotation. Our own phone
  photos may, and need normalising in the preprocessing phase.
- **The test-split guard is in the CLI,** not the engine. The engine stays
  generic, and day-to-day use cannot touch test images by accident.
- **EasyOCR quirk (1.7.2):** `Reader(quantize=False)` does not reach the
  detector (a stray comma in EasyOCR turns the setting into a tuple). The
  detector is always "quantized", which changes nothing for CRAFT because it
  has no layers dynamic quantization affects. We keep the default anyway.

## Demonstration on development images

On 2026-12-08, one dev image per dataset: the first dev sample by id in each
manifest. Apple M3, macOS 27, EasyOCR 1.7.2, torch 2.15.0. Outputs are in
`ocr/results/ocr_baseline/{cpu,mps}/` (local only).

| Sample | Size | Detections | Mean conf. | Conf. < 0.5 | CPU time | MPS time* |
| --- | --- | --- | --- | --- | --- | --- |
| sroie-train-0058 | 1080×1527 JPEG | 42 | 0.629 | 14 | 15.8 s | 10.3 s |
| cord-validation-0011 | 907×1280 PNG | 23 | 0.710 | 4 | 10.9 s | 2.5 s |
| uniquedata-00 | 612×1023 WEBP | 48 | 0.810 | 9 | 4.0 s | 1.6 s |

\*Each run was a separate process, so every MPS time includes first-call
warm-up. Times are single runs and noisy: a repeat CPU run of uniquedata-00
took 12.0 s against 4.0 s the first time. They are not benchmarks.

- **Reproducibility:** re-running uniquedata-00 on CPU in a new process gave
  identical detections (text, polygons and confidences).
- **CPU vs MPS:** on these three images the polygons and texts were identical.
  Confidences differed by at most 1.1×10⁻⁵.

Sample predictions (first lines, raw output; nothing scored yet):

- **SROIE:** `'UNIHAKKA INTERNATIONAL SDN BHD'` (0.805),
  `'12, Jalan Tampoi 7/4,Kavasah Perindustrian'` (0.682), `'TAXINVOICE'`
  (0.996), `'Itein'` (0.790), `'Qiy'` (0.483), `'Totat'` (0.524).
- **CORD:** `'Sapi Samba] Matah'` (0.634), `'20,000'` (0.712),
  `'Masi Putih'` (0.585), `'MiIk Shake Coklat'` (0.740), `'10.O0O'` (0.183),
  `'Subtota]'` (0.731).
- **UniqueData:** `'WALAMART'` (0.433), `'SUPERCENTER'` (0.952),
  `'BANANAS '` (0.988), `'OOOOOOOO4011KF'` (0.517),
  `'ST# 5748 OP# 00000158 TEIL14 TR# 03178'` (0.308).

Patterns visible already: letter/digit confusions (`O`/`0`, `I`/`l`, `]`
for `l`), and spaces lost or added (`TAXINVOICE`, `35. 000`). The
horizontal-merging step joins whole lines into one detection in some places
and splits a line into word pieces in others. These are what preprocessing,
row reconstruction and parsing must cope with, and the baseline records them
as they are.

## Limitations

- No accuracy numbers yet: metrics are a later phase. The demonstration shows
  the engine works; it does not show how well.
- EasyOCR's own defaults (`min_size=20`, detection thresholds,
  `canvas_size=2560`) already drop or merge regions. "Raw" means raw EasyOCR
  output, not every pixel of text.
- CPU inference takes several seconds per receipt on this machine. Timings
  depend on load and thread count (recorded as `torch_num_threads`).
- HEIC (the iPhone default) and EXIF-rotated photos are refused until the
  preprocessing phase handles them.
- The confidence score is not calibrated. Don't read 0.5 as 50% correct.
