# Remmi backend

Python backend for Remmi: **FastAPI server** with SQLite database, JWT authentication,
receipt OCR (EasyOCR), fridge photo detection (YOLOv11), hybrid recommendation engine
(TF-IDF + collaborative filtering), community recipe sharing, and evaluation suite.

```
backend/
├── .python-version        # 3.13 (read by pyenv / uv if you use them)
├── pyproject.toml         # pytest configuration
└── ocr/                   # OCR component (Python package `ocr`)
    ├── requirements.in    # direct dependencies (edit this)
    ├── requirements.txt   # fully pinned lock file (install from this)
    ├── dataprep/          # dataset preparation, annotation schema, split checks
    ├── data/              # dataset images: receipts/, packaging/  (not in git)
    ├── annotations/       # ground-truth labels, manifests, labelling templates
    ├── docs/              # dataset documentation
    ├── results/           # experiment outputs (not in git)
    └── tests/             # pytest suite
```

## Environment setup

Requirements: **Python 3.13** and about 1.5 GB of disk space (PyTorch is most of
it). Tested on macOS (Apple Silicon); the same steps work on Linux and Windows.

```sh
cd backend
python3.13 -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install --upgrade pip
pip install -r ocr/requirements.txt
```

No Python 3.13? On macOS: `brew install python@3.13`. Otherwise download it from
[python.org](https://www.python.org/downloads/).

### Verify the environment

```sh
cd backend
source .venv/bin/activate
pytest
```

The suite checks that every dependency imports and that its basic operations
work (NumPy/Pillow conversion, OpenCV colour conversion and resizing, PyTorch on
the CPU and on Apple's GPU when available, torchvision ops, EasyOCR import).
It also checks the dataset preparation code: the annotation schema, the
converters (on small synthetic inputs), and split integrity. Tests that need
prepared datasets are skipped until `python -m ocr.dataprep all` has been run
(see [`ocr/docs/datasets.md`](ocr/docs/datasets.md)). The OCR engine tests use a
fake reader, except one `models` test that runs the real models on a synthetic
image (see [`ocr/docs/ocr_baseline.md`](ocr/docs/ocr_baseline.md)).

One test also loads EasyOCR's model weights. It is **skipped** until the weights
have been downloaded once. To download them (about 100 MB, saved to
`~/.EasyOCR/model/`, outside the repo):

```sh
python -c "import easyocr; easyocr.Reader(['en'], gpu=False)"
```

### GPU acceleration

EasyOCR takes a `gpu` argument:

| Machine | Value | Notes |
| --- | --- | --- |
| Apple Silicon Mac | `gpu="mps"` | Uses the Mac's GPU through PyTorch's Metal (MPS) backend |
| NVIDIA GPU (Linux/Windows) | `gpu=True` | Needs a CUDA build of PyTorch; see below |
| Anything else | `gpu=False` | CPU only; works everywhere, slower |

The pinned `torch` wheel is a CPU build on Linux and Windows. For CUDA, install
the CUDA build first, following [pytorch.org](https://pytorch.org/get-started/locally/),
then install the rest of `ocr/requirements.txt`.

## Updating dependencies

1. Edit `ocr/requirements.in`.
2. Rebuild the environment and regenerate the lock file:
   ```sh
   rm -rf .venv && python3.13 -m venv .venv && source .venv/bin/activate
   pip install --upgrade pip
   pip install -r ocr/requirements.in
   pytest
   pip freeze > ocr/requirements.txt   # then restore the header comment
   ```
3. Commit both files together.

## Design decisions

**One virtual environment for the backend, in `backend/.venv`.** Keeping the
environment inside `backend/` keeps the Python tooling next to the Python code
and away from the iOS project. It is git-ignored, so every developer creates their own.

**Requirements owned by the component (`ocr/requirements.*`).** PyTorch is
large. If teammates add backend components that don't need it, such as an API
server or the recommender, they can keep their own requirements files instead
of inheriting it. A shared `backend/requirements.txt` that includes each
component's file (`-r ocr/requirements.txt`) can be added once those
components exist.

**Two requirements files.** `requirements.in` lists the eight packages we
actually use, with version ranges. `requirements.txt` is the output of
`pip freeze` and pins all 31 packages, including transitive ones such as SciPy
and scikit-image. Installing from the lock file gives everyone the exact versions
that were tested. The `.in` file keeps the intent readable and makes upgrades deliberate.

**Python 3.13.** It is installed on our development machine, and every dependency
publishes ready-built wheels for it, so nothing compiles from source. It is
pinned in `.python-version` so everyone uses the same interpreter.

**`opencv-python-headless` rather than `opencv-python`.** EasyOCR itself
requires the headless build. Installing the GUI build as well would put two
competing copies of the `cv2` module in the environment. We process images in
code and never open OpenCV windows, so the headless build loses nothing.

**EasyOCR pinned exactly to 1.7.2.** It is the latest release but dates from 2024,
older than the PyTorch, NumPy, OpenCV and Pillow versions we run it with. It
was verified end to end with this exact set, so any EasyOCR upgrade should be
re-verified the same way.

**pyarrow, for dataset preparation only.** SROIE and CORD are distributed
on Hugging Face as Snappy-compressed Parquet files, which the standard library
cannot read. The Hugging Face web viewer serves only re-compressed copies of
the images (about half the original size for the SROIE sample checked), which
would skew OCR results. pyarrow reads the original bytes. Combined with HTTP range
requests, it downloads only the parts of each file that hold the selected rows.
It has no dependencies of its own.

**Tests inside the component (`ocr/tests/`).** Each backend component keeps
its own tests. `pyproject.toml` adds `backend/` to the import path, so
`import ocr` works without packaging or installing anything.

## Known issues

- **EasyOCR uses a deprecated PyTorch API on the CPU.** With `gpu=False`,
  EasyOCR 1.7.2 quantizes its recognizer with `torch.quantization.quantize_dynamic`,
  which PyTorch 2.15 marks as deprecated (the warnings appear in `pytest`
  output). It works with the pinned PyTorch. If a future PyTorch removes the API,
  pass `quantize=False` to `easyocr.Reader` or keep PyTorch pinned. The `gpu="mps"`
  path does not use it.
- On Apple Silicon, PyTorch prints a harmless `pin_memory ... not supported on
  MPS` warning when EasyOCR runs on the GPU.
