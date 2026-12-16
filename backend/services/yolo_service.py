"""YOLO-based grocery detection service for fridge/pantry photos.

Uses YOLOv11 (from ultralytics) to detect food items in images.
Starts with the pretrained COCO model which recognizes 15+ food categories.
Can be upgraded to a custom model trained on the Grocery Store Dataset.
"""

from __future__ import annotations

import logging
from pathlib import Path

from services.ingredient_normalizer import estimate_expiration, guess_location

logger = logging.getLogger(__name__)

# COCO class IDs that are food items (or food-related)
COCO_FOOD_CLASSES: dict[int, str] = {
    46: "banana",
    47: "apple",
    48: "sandwich",
    49: "orange",
    50: "broccoli",
    51: "carrot",
    52: "hot dog",
    53: "pizza",
    54: "donut",
    55: "cake",
    # Related containers that often contain food
    39: "bottle",
    40: "wine glass",
    41: "cup",
    42: "fork",
    43: "knife",
    44: "spoon",
    45: "bowl",
}

# Only these are actual food items (not utensils)
FOOD_ONLY_CLASSES: dict[int, str] = {
    46: "banana", 47: "apple", 48: "sandwich", 49: "orange",
    50: "broccoli", 51: "carrot", 52: "hot dog", 53: "pizza",
    54: "donut", 55: "cake",
}


class YOLOService:
    """Detects grocery items in fridge/pantry photos using YOLO."""

    def __init__(self, model_path: str = "yolo11n.pt"):
        self._model = None
        self._model_path = model_path

    @property
    def model(self):
        if self._model is None:
            logger.info(f"Loading YOLO model ({self._model_path})...")
            from ultralytics import YOLO
            self._model = YOLO(self._model_path)
            logger.info("YOLO model ready.")
        return self._model

    def detect_groceries(self, image_path: str, confidence: float = 0.25) -> list[dict]:
        """Run YOLO detection on a fridge/pantry photo.

        Returns deduplicated food items with name, quantity, location, days_left, confidence.
        """
        results = self.model(image_path, conf=confidence, verbose=False)

        items: list[dict] = []
        seen: dict[str, dict] = {}  # name -> best detection

        for result in results:
            for box in result.boxes:
                cls_id = int(box.cls[0])
                conf = float(box.conf[0])

                if cls_id not in FOOD_ONLY_CLASSES:
                    continue

                name = FOOD_ONLY_CLASSES[cls_id]

                # Keep the highest-confidence detection for each item,
                # but count total detections for quantity
                if name in seen:
                    seen[name]["count"] += 1
                    if conf > seen[name]["confidence"]:
                        seen[name]["confidence"] = conf
                else:
                    seen[name] = {
                        "name": name.capitalize(),
                        "count": 1,
                        "confidence": conf,
                    }

        # Convert to output format
        for name, info in seen.items():
            count = info["count"]
            items.append({
                "name": info["name"],
                "quantity": f"{count} item{'s' if count > 1 else ''}",
                "location": guess_location(name),
                "days_left": estimate_expiration(name),
                "confidence": round(info["confidence"], 3),
                "food_class": "food",
            })

        return items

    def detect_with_labels(self, image_path: str, confidence: float = 0.25) -> dict:
        """Run detection and return both items and annotated image info.

        Returns dict with 'items' list and 'detections' list (with bounding boxes).
        Useful for evaluation and debugging.
        """
        results = self.model(image_path, conf=confidence, verbose=False)

        items = self.detect_groceries(image_path, confidence)
        detections = []

        for result in results:
            for box in result.boxes:
                cls_id = int(box.cls[0])
                if cls_id not in COCO_FOOD_CLASSES:
                    continue
                x1, y1, x2, y2 = box.xyxy[0].tolist()
                detections.append({
                    "class_id": cls_id,
                    "class_name": COCO_FOOD_CLASSES[cls_id],
                    "confidence": float(box.conf[0]),
                    "bbox": [x1, y1, x2, y2],
                    "is_food": cls_id in FOOD_ONLY_CLASSES,
                })

        return {"items": items, "detections": detections}


# Singleton instance
yolo_service = YOLOService()
