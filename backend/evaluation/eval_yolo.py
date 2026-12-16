"""Evaluation of YOLO grocery detection.

Measures detection accuracy on labeled fridge/pantry photos.

Metrics:
  - Detection precision, recall, F1 (item-level, not box-level)
  - Mean confidence for correct detections
  - False positive rate

Usage:
    cd backend
    python -m evaluation.eval_yolo --images PATH --labels PATH

Labels format (JSON):
{
  "fridge1.jpg": ["banana", "apple", "carrot", "milk"],
  "fridge2.jpg": ["orange", "broccoli"]
}
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

logger = logging.getLogger(__name__)


def evaluate_image(predicted_items: list[dict], expected_names: list[str]) -> dict:
    """Evaluate YOLO detection for a single image."""
    pred_names = {item["name"].lower() for item in predicted_items}
    exp_names = {name.lower() for name in expected_names}

    tp = len(pred_names & exp_names)
    fp = len(pred_names - exp_names)
    fn = len(exp_names - pred_names)

    precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    f1 = 2 * precision * recall / (precision + recall) if (precision + recall) > 0 else 0.0

    # Mean confidence for correct detections
    correct_confs = [
        item["confidence"]
        for item in predicted_items
        if item["name"].lower() in exp_names
    ]
    mean_conf = sum(correct_confs) / len(correct_confs) if correct_confs else 0.0

    return {
        "num_predicted": len(pred_names),
        "num_expected": len(exp_names),
        "true_positives": tp,
        "false_positives": fp,
        "false_negatives": fn,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "mean_confidence": round(mean_conf, 4),
        "correct_items": sorted(pred_names & exp_names),
        "missed_items": sorted(exp_names - pred_names),
        "false_items": sorted(pred_names - exp_names),
    }


def run_evaluation(images_dir: str, labels_path: str):
    """Run YOLO evaluation on labeled images."""
    images_path = Path(images_dir)
    with open(labels_path) as f:
        labels = json.load(f)

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from services.yolo_service import yolo_service

    results = []
    for filename, expected_names in labels.items():
        image_path = images_path / filename
        if not image_path.exists():
            logger.warning(f"Image not found: {image_path}")
            continue

        try:
            predicted = yolo_service.detect_groceries(str(image_path))
            result = evaluate_image(predicted, expected_names)
            result["image"] = filename
            results.append(result)
            print(f"  {filename}: P={result['precision']:.3f} R={result['recall']:.3f} F1={result['f1']:.3f}")
            if result["missed_items"]:
                print(f"    Missed: {', '.join(result['missed_items'])}")
            if result["false_items"]:
                print(f"    False:  {', '.join(result['false_items'])}")
        except Exception as e:
            logger.error(f"Failed to process {filename}: {e}")

    if not results:
        print("No results to evaluate.")
        return

    print("\n" + "=" * 60)
    print("AGGREGATE YOLO EVALUATION")
    print("=" * 60)
    avg = lambda key: sum(r[key] for r in results) / len(results)
    print(f"Images evaluated: {len(results)}")
    print(f"Avg Precision: {avg('precision'):.3f}")
    print(f"Avg Recall:    {avg('recall'):.3f}")
    print(f"Avg F1:        {avg('f1'):.3f}")
    print(f"Avg Confidence (correct detections): {avg('mean_confidence'):.3f}")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    parser = argparse.ArgumentParser()
    parser.add_argument("--images", required=True, help="Directory of fridge/pantry photos")
    parser.add_argument("--labels", required=True, help="JSON file with ground-truth item names")
    args = parser.parse_args()
    run_evaluation(args.images, args.labels)
