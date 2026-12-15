"""Environment checks: required packages import and their core operations work.

These tests check the installation only. They run no OCR and use no dataset
images; the arrays below are generated in memory.
"""

from pathlib import Path

import pytest


def test_ocr_package_importable():
    import ocr

    assert ocr.__doc__


def test_numpy_and_pillow_round_trip():
    import numpy as np
    from PIL import Image

    array = np.zeros((32, 48, 3), dtype=np.uint8)
    array[:, :24] = 255
    image = Image.fromarray(array)
    assert image.size == (48, 32)
    assert np.array_equal(np.asarray(image), array)


def test_opencv_basic_operations():
    import cv2
    import numpy as np

    bgr = np.zeros((32, 48, 3), dtype=np.uint8)
    bgr[:, :, 2] = 200  # pure red in OpenCV's BGR order
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    assert gray.shape == (32, 48)
    resized = cv2.resize(gray, (24, 16))
    assert resized.shape == (16, 24)


def test_torch_cpu_tensor_math():
    import torch

    x = torch.ones(4, 4)
    assert torch.equal(x @ x, torch.full((4, 4), 4.0))


def test_torch_mps_if_available():
    import torch

    if not torch.backends.mps.is_available():
        pytest.skip("Apple Metal (MPS) backend not available on this machine")
    x = torch.ones(4, 4, device="mps")
    assert torch.equal((x @ x).cpu(), torch.full((4, 4), 4.0))


def test_torchvision_matches_torch():
    import torch
    import torchvision

    assert torch.__version__ and torchvision.__version__
    # Importing a torchvision op fails loudly if the two builds are mismatched.
    from torchvision.ops import nms  # noqa: F401


def test_easyocr_importable():
    import easyocr

    assert easyocr.__version__ == "1.7.2"
    assert hasattr(easyocr, "Reader")


EASYOCR_MODEL_DIR = Path.home() / ".EasyOCR" / "model"
ENGLISH_MODELS = ("craft_mlt_25k.pth", "english_g2.pth")


@pytest.mark.models
@pytest.mark.skipif(
    not all((EASYOCR_MODEL_DIR / name).exists() for name in ENGLISH_MODELS),
    reason="EasyOCR English model weights not downloaded (see backend/README.md)",
)
def test_easyocr_reader_loads_models():
    """Load the detector and recognizer weights. Runs no inference."""
    import easyocr

    reader = easyocr.Reader(["en"], gpu=False, download_enabled=False, verbose=False)
    assert reader.detector is not None
    assert reader.recognizer is not None
