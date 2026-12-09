"""Image input and preprocessing (ocr/preprocess.py), the engine's array route, and Phase 7B cache isolation.

Synthetic images only. One `models` test runs the real EasyOCR models (skipped without weights).
"""

import json
from pathlib import Path

import cv2
import numpy as np
import pytest
from PIL import Image, ImageOps

from ocr import preprocess
from ocr.experiments import config
from ocr.experiments.runner import Runner, preprocessing_spec
from ocr.ocr_engine import ImageNotFoundError, InvalidImageError, OCREngine, UnsupportedImageError

from test_experiments import FAKE_DEFAULTS, KwReader, OUT  # noqa: F401  (fake EasyOCR reader)


def _marker_png(path, w=40, h=24, x=3, y=5, orientation=None):
    """A black image with ONE white pixel at stored (x, y), optionally tagged with an EXIF orientation."""
    a = np.zeros((h, w, 3), np.uint8)
    a[y, x] = 255
    im = Image.fromarray(a)
    if orientation is None:
        im.save(path)
    else:
        ex = Image.Exif()
        ex[0x0112] = orientation
        im.save(path, exif=ex)
    return path


def _where(arr):
    ys, xs = np.nonzero(arr if arr.ndim == 2 else arr[:, :, 0])
    return int(xs[0]), int(ys[0])


# --- EXIF orientation --------------------------------------------------------------------------------------------

@pytest.mark.parametrize("orientation", [1, 2, 3, 4, 5, 6, 7, 8])
def test_exif_orientation_matches_pil_and_the_recorded_matrix(tmp_path, orientation):
    p = _marker_png(tmp_path / f"o{orientation}.png", orientation=orientation)
    img = preprocess.load(p)
    with Image.open(p) as im:
        upright = np.asarray(ImageOps.exif_transpose(im).convert("RGB"))
    assert np.array_equal(img.rgb, upright)  # same pixels as PIL's reference implementation
    assert np.array_equal(img.grey, cv2.cvtColor(upright, cv2.COLOR_RGB2GRAY))
    assert img.info["exif_orientation"] == orientation and (img.info["width"], img.info["height"]) == (40, 24)
    # the matrix sends the stored marker to where it is in the upright arrays, and back
    assert img.from_stored([[[3, 5]]])[0] == [list(map(float, _where(img.rgb)))]
    assert img.to_stored([[list(map(float, _where(img.rgb)))]])[0] == [[3.0, 5.0]]
    assert len(img.steps) == (0 if orientation == 1 else 1)


def test_jpeg_with_exif_rotation_is_handled_not_refused(tmp_path):
    p = tmp_path / "phone.jpg"
    a = np.full((60, 100, 3), 255, np.uint8)
    a[:10, :20] = 0  # dark block in the stored top-left corner
    ex = Image.Exif()
    ex[0x0112] = 6  # display rotated 90 degrees clockwise, as iPhone JPEGs often are
    Image.fromarray(a).save(p, exif=ex, quality=95)
    img = preprocess.load(p)
    assert img.size == (60, 100)  # upright: width and height swap
    # rotating 90 degrees clockwise: the 20 x 10 block becomes 10 wide x 20 tall in the top-right corner
    assert img.grey[:20, -10:].mean() < 60 and img.grey[-20:, :10].mean() > 200
    with pytest.raises(UnsupportedImageError):  # the unchanged baseline engine still refuses it
        from ocr.ocr_engine import inspect_image

        inspect_image(p)


# --- decoding and validation -------------------------------------------------------------------------------------

def test_missing_garbage_truncated_and_unsupported_inputs(tmp_path):
    with pytest.raises(ImageNotFoundError):
        preprocess.load(tmp_path / "nope.jpg")
    (tmp_path / "junk.jpg").write_bytes(b"not an image at all")
    with pytest.raises(InvalidImageError):
        preprocess.load(tmp_path / "junk.jpg")
    good = tmp_path / "good.jpg"
    Image.new("RGB", (200, 100), "white").save(good)
    (tmp_path / "cut.jpg").write_bytes(good.read_bytes()[:200])
    with pytest.raises(InvalidImageError):
        preprocess.load(tmp_path / "cut.jpg")
    Image.new("RGB", (20, 20)).save(tmp_path / "a.gif")
    with pytest.raises(UnsupportedImageError):
        preprocess.load(tmp_path / "a.gif")
    Image.fromarray(np.zeros((8, 8), np.uint16)).save(tmp_path / "deep.png")
    with pytest.raises((UnsupportedImageError, InvalidImageError)):
        preprocess.load(tmp_path / "deep.png")


def test_heic_is_refused_with_advice_to_send_jpeg(tmp_path):
    p = tmp_path / "IMG_0001.HEIC"
    p.write_bytes(b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00mif1heic" + b"\x00" * 64)
    with pytest.raises(UnsupportedImageError, match="JPEG"):
        preprocess.load(p)
    assert preprocess.is_heif(b"\x00\x00\x00\x1cftypmif1") and not preprocess.is_heif(b"\xff\xd8\xff\xe0" + b"\0" * 8)


@pytest.mark.parametrize("mode", ["L", "RGBA", "RGB"])
def test_grey_and_alpha_images_decode_to_rgb_and_grey(tmp_path, mode):
    p = tmp_path / f"m.{mode}.png"
    Image.new(mode, (30, 20), 128 if mode == "L" else (128, 128, 128, 255)[: len(mode)]).save(p)
    img = preprocess.load(p)
    assert img.rgb.shape == (20, 30, 3) and img.grey.shape == (20, 30)
    assert img.rgb.dtype == img.grey.dtype == np.uint8 and img.steps == ()


def test_loading_never_modifies_the_file(tmp_path):
    p = _marker_png(tmp_path / "keep.png", orientation=6)
    before = p.read_bytes()
    for m in preprocess.METHODS:
        preprocess.run(p, m)
    assert p.read_bytes() == before


# --- geometry --------------------------------------------------------------------------------------------------

def test_rotation_keeps_the_whole_image_and_inverts_exactly():
    w, h = 300, 500
    M, nw, nh = preprocess.rotation(w, h, 7.0)
    corners = [[0, 0], [w - 1, 0], [w - 1, h - 1], [0, h - 1]]
    out = preprocess.apply(M, corners)
    assert all(-1e-6 <= x <= nw - 1 + 1e-6 and -1e-6 <= y <= nh - 1 + 1e-6 for x, y in out)  # nothing cropped
    back = preprocess.apply(np.linalg.inv(M), out)
    assert np.allclose(back, corners)
    img = preprocess.Image(rgb=np.zeros((h, w, 3), np.uint8), grey=np.zeros((h, w), np.uint8), info={})
    rotated = img._then(np.zeros((nh, nw, 3), np.uint8), np.zeros((nh, nw), np.uint8), {"op": "t"}, M, 0)
    poly = [[10, 20], [110, 20], [110, 40], [10, 40]]
    assert np.allclose(rotated.to_stored(rotated.from_stored([poly]))[0], poly)


def test_rotation_matrix_moves_pixels_like_warp_affine():
    w, h = 120, 80
    a = np.zeros((h, w), np.uint8)
    a[30, 90] = 255
    M, nw, nh = preprocess.rotation(w, h, 5.0)
    r = cv2.warpAffine(a, M[:2], (nw, nh), flags=cv2.INTER_NEAREST)
    (x, y), = preprocess.apply(M, [[90, 30]])
    ys, xs = np.nonzero(r)
    assert abs(xs.mean() - x) <= 1 and abs(ys.mean() - y) <= 1


# --- deskew and its safeguards ---------------------------------------------------------------------------------

def _text_lines(w=700, h=900, skew=0.0):
    """White page with rows of dark 'words' (dashed bars), then rotated by `skew` degrees."""
    g = np.full((h, w), 255, np.uint8)
    rng = np.random.default_rng(0)
    for y in range(60, h - 60, 36):
        x = 60
        while x < w - 120:
            ln = int(rng.integers(25, 90))
            g[y:y + 14, x:x + ln] = 30
            x += ln + int(rng.integers(12, 30))
    if skew:
        M = cv2.getRotationMatrix2D((w / 2, h / 2), skew, 1.0)
        g = cv2.warpAffine(g, M, (w, h), borderValue=255)
    return g


def _img(g):
    return preprocess.Image(rgb=np.repeat(g[:, :, None], 3, 2), grey=g, info={"path": "synthetic"})


def test_deskew_levels_a_skewed_page_and_records_an_invertible_transform():
    img = preprocess.deskew(_img(_text_lines(skew=3.0)))
    st = img.steps[-1]
    assert st["apply"] and abs(st["angle"] + 3.0) <= 0.3, st  # undoes the 3 degree skew
    assert img.size != (700, 900)  # expanded canvas
    assert preprocess.estimate_skew(img.grey)["apply"] is False  # now level: a second pass does nothing
    poly = [[100, 100], [300, 100], [300, 130], [100, 130]]
    assert np.allclose(img.to_stored(img.from_stored([poly]))[0], poly)


@pytest.mark.parametrize("g,reason", [
    (np.full((400, 300), 255, np.uint8), "ink fraction"),               # blank: nothing to measure
    (_text_lines(skew=0.2), "rotation unnecessary"),                    # already level enough
    (_text_lines(skew=15.0), "search limit"),                           # beyond the trusted range
])
def test_deskew_safeguards_leave_the_image_untouched(g, reason):
    img = _img(g)
    out = preprocess.deskew(img)
    assert out.steps[-1]["apply"] is False and reason in out.steps[-1]["reason"]
    assert out.rgb is not None and np.array_equal(out.grey, img.grey) and np.array_equal(out.forward, np.eye(3))


def test_deskew_rejects_unstructured_noise():
    g = np.where(np.random.default_rng(1).random((500, 400)) < 0.05, 0, 255).astype(np.uint8)
    est = preprocess.estimate_skew(g)
    assert est["apply"] is False and "prominence" in est["reason"]  # random fluctuations, no dominant angle


# --- other methods: output validity ----------------------------------------------------------------------------

def test_clahe_and_threshold_outputs_are_valid_and_geometry_free():
    g = _text_lines()
    g = (g * 0.3 + 120).astype(np.uint8)  # low contrast
    img = _img(g)
    c = preprocess.clahe(img)
    assert c.grey.shape == g.shape and c.rgb.shape == (*g.shape, 3) and c.grey.dtype == np.uint8
    assert c.grey.std() > g.std()  # contrast increased
    assert np.array_equal(c.forward, np.eye(3)) and c.steps[-1]["op"] == "clahe"
    t = preprocess.adaptive_threshold(img)
    assert set(np.unique(t.grey)) <= {0, 255} and np.array_equal(t.rgb[:, :, 0], t.grey)
    assert t.steps[-1]["block"] % 2 == 1 and np.array_equal(t.forward, np.eye(3))
    assert preprocess.block_size(600, 1000) == 15 and preprocess.block_size(2448, 2475) == 61


# --- engine array route and baseline preservation ----------------------------------------------------------------

@pytest.fixture
def engine():
    KwReader.calls = []
    return OCREngine(device="cpu", reader_factory=KwReader)


def test_predict_arrays_validates_inputs_and_restores_easyocr(engine):
    import easyocr.easyocr as eo

    original = eo.reformat_input
    with pytest.raises(UnsupportedImageError):
        engine.predict_arrays(np.zeros((5, 5), np.uint8), np.zeros((5, 5), np.uint8), {})
    with pytest.raises(UnsupportedImageError):
        engine.predict_arrays(np.zeros((5, 5, 3), np.uint8), np.zeros((6, 5), np.uint8), {})
    r = engine.predict_arrays(np.zeros((5, 5, 3), np.uint8), np.zeros((5, 5), np.uint8), {"id": "x"},
                              readtext_params={"min_size": 5}).to_dict()
    assert r["engine"]["readtext_overrides"] == {"min_size": 5} and r["num_detections"] == 2
    assert eo.reformat_input is original  # the temporary input hook is always removed


def test_file_path_baseline_is_unchanged(engine, tmp_path):
    p = tmp_path / "r.jpg"
    Image.new("RGB", (50, 40), "white").save(p)
    engine.predict(p)
    assert KwReader.calls[-1] == {"image": str(p), **FAKE_DEFAULTS}  # still exactly readtext(path)


@pytest.mark.models
def test_array_route_reproduces_the_file_path_route_with_real_models(tmp_path):
    if not (Path.home() / ".EasyOCR" / "model" / "craft_mlt_25k.pth").exists():
        pytest.skip("EasyOCR weights not downloaded")
    from PIL import ImageDraw, ImageFont

    p = tmp_path / "synthetic.jpg"
    im = Image.new("RGB", (420, 160), (250, 245, 230))
    ImageDraw.Draw(im).text((20, 40), "EGGS 12CT 3.49", fill=(20, 20, 60), font=ImageFont.load_default(size=36))
    im.save(p, quality=90)
    e = OCREngine(device="cpu")
    img = preprocess.load(p)
    for params in (None, {"min_size": 5, "mag_ratio": 1.5}):
        a = e.predict(p, readtext_params=params).to_dict()["detections"]
        b = e.predict_arrays(img.rgb, img.grey, {"id": "s", **img.info}, readtext_params=params).to_dict()["detections"]
        assert a == b and len(a) >= 1


# --- cache isolation -------------------------------------------------------------------------------------------

ENV = {"device": "cpu", "easyocr": "1.7.2", "torch": "x", "detector_sha256": "d", "recognizer_sha256": "r",
       "recognizer_int8_quantized": True}


def test_preprocessing_is_part_of_the_cache_identity_and_absent_otherwise():
    plain = config.identity("img", ENV, FAKE_DEFAULTS)
    assert config.identity("img", ENV, FAKE_DEFAULTS, None) == plain and "preprocessing" not in plain
    specs = [preprocessing_spec({"method": "none"}), preprocessing_spec({"method": "clahe"}),
             preprocessing_spec({"method": "clahe", "params": {"clip_limit": 3.0}}),
             preprocessing_spec({"method": "deskew"}), preprocessing_spec({"method": "adaptive_threshold"})]
    keys = {config.key(config.identity("img", ENV, FAKE_DEFAULTS, s)) for s in specs} | {config.key(plain)}
    assert len(keys) == len(specs) + 1
    assert specs[1]["params"] == preprocess.CLAHE_DEFAULTS and specs[1]["version"] == preprocess.VERSION
    assert specs[3]["version"] == "preprocess/1+deskew2"  # a changed algorithm never reuses old predictions
    with pytest.raises(ValueError):
        preprocessing_spec({"method": "sharpen"})


def test_runner_maps_polygons_back_and_caches_preprocessing_separately(tmp_path, monkeypatch, engine):
    import easyocr
    import torch

    env = {**ENV, "easyocr": easyocr.__version__, "torch": torch.__version__, "detector_sha256": None,
           "recognizer_sha256": None}
    monkeypatch.setattr(config, "current_environment", lambda device: env)
    monkeypatch.setattr(config, "readtext_defaults", lambda: dict(FAKE_DEFAULTS))
    r = Runner("cpu", log=lambda *a: None, engine_factory=lambda d: engine, pred_dir=tmp_path / "preds",
               baseline_dir=tmp_path / "base")
    p = tmp_path / "skewed.png"
    Image.fromarray(_text_lines(skew=3.0)).save(p)
    from ocr.ocr_engine import _sha256_file

    s = {"id": "s-1", "split": "dev", "dataset": "sroie", "image_file": str(p), "image_sha256": _sha256_file(p)}
    plain, _ = r.predict("cfg", {"min_size": 5}, s)
    pre, how = r.predict("pre_deskew", {"min_size": 5}, s, {"method": "deskew"})
    assert how.startswith("ran") and r.predict("pre_deskew", {"min_size": 5}, s, {"method": "deskew"})[1] == "cached"
    assert "preprocessing" not in plain and pre["preprocessing"]["spec"]["method"] == "deskew"
    assert pre["preprocessing"]["steps"][-1]["apply"] is True
    M = np.array(pre["preprocessing"]["forward_matrix"])
    for d in pre["detections"]:  # file-coordinate polygon = inverse transform of the processed polygon
        assert np.allclose(d["polygon"], preprocess.apply(np.linalg.inv(M), d["polygon_processed"]))
        assert not np.allclose(d["polygon"], d["polygon_processed"])
    assert (pre["image"]["width"], pre["image"]["height"]) == (700, 900)  # file size, not the rotated canvas
    files = sorted(p.parent.name for p in (tmp_path / "preds").rglob("*.json"))
    assert files == ["cfg", "pre_deskew"]
    # a different preprocessing parameter is a different prediction
    assert r.predict("pre_deskew", {"min_size": 5}, s, {"method": "deskew", "params": {"min_angle": 1.0}})[1].startswith("ran")
    saved = json.loads(next((tmp_path / "preds" / "pre_deskew").glob("*.json")).read_text())
    assert config.identity_of_prediction(saved)["preprocessing"]["method"] == "deskew"
