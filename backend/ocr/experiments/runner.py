"""Run detection-parameter configurations with one shared OCR model and a strict prediction cache.

Cache rules
  * A prediction is identified by config.identity(): image sha256, device, EasyOCR and torch
    versions, detector and recognizer weight hashes, int8 flag, and the COMPLETE effective readtext
    parameters. The file name carries the first 16 hex digits of its hash and the file stores the
    full identity, which is compared field by field on reuse: a changed config, model or library
    can never silently reuse an old prediction.
  * The baseline configuration reuses results/ocr_baseline/<device>/<id>.json when the identity
    the engine recorded in that file equals the expected one (it does for every dev sample).
  * Only development samples are accepted. The held-out test split is refused, with no override.
"""

from __future__ import annotations

import json
from pathlib import Path

from ocr.dataprep.common import OCR_DIR
from ocr.evaluation.__main__ import load_samples
from ocr.evaluation.evaluate import aggregate, evaluate_sample

from . import config, measures

RESULTS = OCR_DIR / "results"
EXP_DIR = RESULTS / "detection_experiments"
PRED_DIR = EXP_DIR / "predictions"


def preprocessing_spec(preprocessing: dict | None) -> dict | None:
    """Complete, versioned description of a preprocessing step (part of the cache identity)."""
    if preprocessing is None:
        return None
    from ocr import preprocess

    m = preprocessing["method"]
    if m not in preprocess.METHODS:
        raise ValueError(f"unknown preprocessing method {m!r}")
    return {"method": m, "params": dict(sorted({**preprocess.DEFAULTS[m], **(preprocessing.get("params") or {})}.items())),
            "version": preprocess.version(m), "input": "arrays"}


class SplitRefusedError(RuntimeError):
    pass


def dev_samples(ids: list[str] | None = None) -> list[dict]:
    """Dev samples (all, or the given ids in dataset/id order). Any non-dev id is refused."""
    dev = {s["id"]: s for s in load_samples("dev")}
    if ids is None:
        return list(dev.values())
    unknown = [i for i in ids if i not in dev]
    if unknown:
        raise SplitRefusedError(f"not development samples (test split or unknown), refused: {unknown}")
    return sorted((dev[i] for i in ids), key=lambda s: (s["dataset"], s["id"]))


class Runner:
    def __init__(self, device: str = "cpu", log=print, engine_factory=None, pred_dir: Path = PRED_DIR,
                 baseline_dir: Path | None = None):
        self.device, self.log = device, log
        self.environment = config.current_environment(device)
        self.defaults = config.readtext_defaults()
        self._engine, self._engine_factory = None, engine_factory
        self.pred_dir = pred_dir
        self.baseline_dir = baseline_dir if baseline_dir is not None else RESULTS / "ocr_baseline" / device
        self.ran = self.reused = 0

    @property
    def engine(self):
        if self._engine is None:  # loaded once, on first need, reused for every config and image
            if self._engine_factory is None:
                from ocr.ocr_engine import OCREngine

                self._engine = OCREngine(device=self.device)
            else:
                self._engine = self._engine_factory(self.device)
            self.log(f"model loaded in {self._engine.model_load_seconds:.1f}s on {self.device}")
        return self._engine

    def expected(self, sample: dict, overrides: dict, preprocessing: dict | None = None) -> dict:
        return config.identity(sample["image_sha256"], self.environment, {**self.defaults, **overrides},
                               preprocessing_spec(preprocessing))

    def cache_path(self, name: str, sample: dict, ident: dict) -> Path:
        return self.pred_dir / name / f"{sample['id']}.{config.key(ident)[:16]}.json"

    def _load(self, path: Path, ident: dict) -> dict | None:
        if not path.exists():
            return None
        try:
            pred = json.loads(path.read_text())
        except json.JSONDecodeError:
            return None
        return pred if config.identity_of_prediction(pred) == ident else None

    def predict(self, name: str, overrides: dict, sample: dict, preprocessing: dict | None = None) -> tuple[dict, str]:
        """preprocessing: None (file-path input, as every earlier phase) or {"method": ..., "params": {...}}:
        decoded and preprocessed by ocr.preprocess, OCR on the arrays, polygons mapped back to file coordinates."""
        if sample["split"] != "dev":
            raise SplitRefusedError(f"{sample['id']} is not a development sample")
        config.validate(overrides, self.defaults)
        ident = self.expected(sample, overrides, preprocessing)
        if not overrides and preprocessing is None:
            pred = self._load(self.baseline_dir / f"{sample['id']}.json", ident)
            if pred is not None:
                self.reused += 1
                return pred, "cached baseline"
        path = self.cache_path(name, sample, ident)
        pred = self._load(path, ident)
        if pred is not None:
            self.reused += 1
            return pred, "cached"
        if preprocessing is None:
            result = self.engine.predict(OCR_DIR / sample["image_file"], image_id=sample["id"],
                                         readtext_params=overrides or None)
            result.image.update(dataset=sample["dataset"], split=sample["split"])
            pred = result.to_dict()
        else:
            pred = self._predict_preprocessed(sample, overrides, preprocessing)
        got = config.identity_of_prediction(pred)
        if got != ident:  # e.g. weights on disk differ from the ones the engine loaded
            diff = {k: (got.get(k), ident.get(k)) for k in ident if got.get(k) != ident.get(k)}
            raise RuntimeError(f"{sample['id']}: prediction identity differs from the expected one: {diff}")
        pred["experiment"] = {"config": name, "overrides": overrides, "preprocessing": preprocessing,
                              "key": config.key(ident)}
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(pred, indent=2, ensure_ascii=False) + "\n")
        self.ran += 1
        return pred, f"ran ({pred['timing']['inference_seconds']:.1f}s)"

    def _predict_preprocessed(self, sample: dict, overrides: dict, preprocessing: dict) -> dict:
        import time

        from ocr import preprocess

        t0 = time.perf_counter()
        img = preprocess.run(OCR_DIR / sample["image_file"], preprocessing["method"], preprocessing.get("params"))
        decode_and_preprocess = time.perf_counter() - t0
        if img.info["sha256"] != sample["image_sha256"]:
            raise RuntimeError(f"{sample['id']}: image file differs from the manifest")
        info = {"id": sample["id"], **{k: img.info[k] for k in ("path", "width", "height", "format", "sha256")},
                "dataset": sample["dataset"], "split": sample["split"]}
        pred = self.engine.predict_arrays(img.rgb, img.grey, info, readtext_params=overrides or None).to_dict()
        # OCR ran on the processed arrays: map every polygon back to the file's (annotation) coordinates
        for d in pred["detections"]:
            d["polygon_processed"] = d["polygon"]
            d["polygon"] = img.to_stored([d["polygon"]])[0]
        pred["preprocessing"] = {"spec": preprocessing_spec(preprocessing), **img.record()}
        pred["timing"]["preprocessing_seconds"] = img.seconds
        pred["timing"]["decode_and_preprocess_seconds"] = decode_and_preprocess
        pred["timing"]["note"] = ("inference_seconds: readtext only (path-mode inference also includes decoding); "
                                  "decode_and_preprocess_seconds: loading, hashing and preprocessing")
        return pred

    def evaluate(self, name: str, overrides: dict, samples: list[dict], preprocessing: dict | None = None) -> dict:
        """Predict (or reuse) and evaluate every sample with the unchanged evaluation code."""
        per_image, extra, preds = [], [], {}
        for i, s in enumerate(samples, 1):
            pred, how = self.predict(name, overrides, s, preprocessing)
            record = json.loads((OCR_DIR / s["annotation_file"]).read_text())
            ev = evaluate_sample(s["dataset"], record, pred)
            per_image.append(ev)
            extra.append({"id": s["id"], "dataset": s["dataset"], **measures.extra(s["dataset"], record, pred, ev)})
            preds[s["id"]] = pred
            self.log(f"  [{name}] [{i:2}/{len(samples)}] {s['id']:<24} {how}, {pred['num_detections']} detections")
        return {"config": name, "overrides": overrides, "preprocessing": preprocessing, "per_image": per_image, "extra": extra,
                "aggregate": aggregate(per_image), "aggregate_extra": measures.aggregate_extra(extra),
                "predictions": preds}
