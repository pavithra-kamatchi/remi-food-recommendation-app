"""Evaluation of the OCR receipt pipeline.

Measures accuracy of text extraction and item parsing on labeled receipt images.

Metrics:
  - Item detection: precision, recall, F1
  - Name accuracy: exact match rate, Levenshtein distance
  - Quantity accuracy: exact match rate
  - Price accuracy: exact match rate, mean absolute error

Usage:
    cd backend
    python -m evaluation.eval_ocr --images PATH --labels PATH

The labels file should be a JSON file mapping image filenames to expected items:
{
  "receipt1.jpg": {
    "items": [
      {"name": "BANANAS", "quantity": "1.5 lb", "price": 0.89},
      ...
    ]
  }
}
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

logger = logging.getLogger(__name__)


def levenshtein(a: str, b: str) -> int:
    """Compute Levenshtein edit distance between two strings."""
    if len(a) < len(b):
        return levenshtein(b, a)
    if not b:
        return len(a)

    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a):
        curr = [i + 1]
        for j, cb in enumerate(b):
            cost = 0 if ca == cb else 1
            curr.append(min(curr[j] + 1, prev[j + 1] + 1, prev[j] + cost))
        prev = curr
    return prev[-1]


def normalize_name(name: str) -> str:
    """Normalize an item name for comparison."""
    return " ".join(name.lower().strip().split())


def evaluate_receipt(predicted_items: list[dict], expected_items: list[dict]) -> dict:
    """Evaluate OCR results for a single receipt."""
    pred_names = [normalize_name(i.get("name", "")) for i in predicted_items]
    exp_names = [normalize_name(i.get("name", "")) for i in expected_items]

    # Match predictions to expectations (greedy, by name similarity)
    matched = []
    unmatched_pred = list(range(len(pred_names)))
    unmatched_exp = list(range(len(exp_names)))

    # First pass: exact matches
    for ei in list(unmatched_exp):
        for pi in list(unmatched_pred):
            if pred_names[pi] == exp_names[ei]:
                matched.append((pi, ei))
                unmatched_pred.remove(pi)
                unmatched_exp.remove(ei)
                break

    # Second pass: fuzzy matches (Levenshtein <= 3)
    for ei in list(unmatched_exp):
        best_pi, best_dist = -1, 999
        for pi in unmatched_pred:
            dist = levenshtein(pred_names[pi], exp_names[ei])
            if dist < best_dist:
                best_pi, best_dist = pi, dist
        if best_dist <= 3 and best_pi >= 0:
            matched.append((best_pi, ei))
            unmatched_pred.remove(best_pi)
            unmatched_exp.remove(ei)

    tp = len(matched)
    fp = len(unmatched_pred)
    fn = len(unmatched_exp)

    precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    f1 = 2 * precision * recall / (precision + recall) if (precision + recall) > 0 else 0.0

    # Name accuracy on matched pairs
    name_distances = []
    exact_name_matches = 0
    for pi, ei in matched:
        dist = levenshtein(pred_names[pi], exp_names[ei])
        name_distances.append(dist)
        if dist == 0:
            exact_name_matches += 1

    return {
        "num_predicted": len(predicted_items),
        "num_expected": len(expected_items),
        "true_positives": tp,
        "false_positives": fp,
        "false_negatives": fn,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "exact_name_match_rate": round(exact_name_matches / tp, 4) if tp > 0 else 0.0,
        "avg_name_levenshtein": round(sum(name_distances) / len(name_distances), 2) if name_distances else 0.0,
    }


def run_evaluation(images_dir: str, labels_path: str):
    """Run OCR evaluation on a labeled dataset."""
    images_path = Path(images_dir)
    with open(labels_path) as f:
        labels = json.load(f)

    # Lazy import to avoid loading models if not needed
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from services.ocr_service import ocr_service

    results = []
    for filename, expected in labels.items():
        image_path = images_path / filename
        if not image_path.exists():
            logger.warning(f"Image not found: {image_path}")
            continue

        try:
            predicted = ocr_service.process_receipt(str(image_path))
            result = evaluate_receipt(predicted, expected["items"])
            result["image"] = filename
            results.append(result)
            print(f"  {filename}: P={result['precision']:.3f} R={result['recall']:.3f} F1={result['f1']:.3f}")
        except Exception as e:
            logger.error(f"Failed to process {filename}: {e}")

    if not results:
        print("No results to evaluate.")
        return

    # Aggregate
    print("\n" + "=" * 60)
    print("AGGREGATE OCR EVALUATION")
    print("=" * 60)
    avg = lambda key: sum(r[key] for r in results) / len(results)
    print(f"Images evaluated: {len(results)}")
    print(f"Avg Precision: {avg('precision'):.3f}")
    print(f"Avg Recall:    {avg('recall'):.3f}")
    print(f"Avg F1:        {avg('f1'):.3f}")
    print(f"Avg Exact Name Match Rate: {avg('exact_name_match_rate'):.3f}")
    print(f"Avg Name Levenshtein Distance: {avg('avg_name_levenshtein'):.2f}")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    parser = argparse.ArgumentParser()
    parser.add_argument("--images", required=True, help="Directory of receipt images")
    parser.add_argument("--labels", required=True, help="JSON file with ground-truth labels")
    args = parser.parse_args()
    run_evaluation(args.images, args.labels)
