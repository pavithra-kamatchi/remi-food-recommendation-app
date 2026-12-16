"""YOLO-based grocery detection service for fridge/pantry photos.

Uses YOLOv11 (from ultralytics) to detect food items in images.

Two model modes:
  1. **COCO mode** (default, ``yolo11n.pt``): the pretrained model recognises 10 COCO
     food classes (banana, apple, sandwich, orange, broccoli, carrot, hot dog, pizza,
     donut, cake).
  2. **Grocery mode** (a model fine-tuned on the Grocery Store Dataset): recognises 81
     fine-grained grocery product categories (e.g. juice, oat-milk, pasta, yogurt…).
     Set the ``REMMI_YOLO_MODEL`` environment variable **or** pass the path to
     ``YOLOService(model_path=…)`` to activate it.  The class-id → name table
     (``GROCERY_CLASSES``) follows the alphabetical ordering of the Grocery Store
     Dataset.

Both modes deduplicate detections per food name, aggregate counts, estimate storage
location and shelf life, and return a consistent item format for the scan API.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

from services.ingredient_normalizer import estimate_expiration, guess_location

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# COCO class IDs that are food items (or food-related)
# ---------------------------------------------------------------------------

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

# ---------------------------------------------------------------------------
# Grocery Store Dataset – 81 fine-grained classes (alphabetical order)
# Matches the label mapping produced by training YOLOv11 on the dataset.
# ---------------------------------------------------------------------------

GROCERY_CLASSES: dict[int, str] = {
    0: "alpro-fresh-soy-milk",
    1: "alpro-shelf-soy-milk",
    2: "arla-ecological-medium-fat-milk",
    3: "arla-lactose-medium-fat-milk",
    4: "arla-medium-fat-milk",
    5: "arla-standard-milk",
    6: "bravo-apple-juice",
    7: "bravo-orange-juice",
    8: "garant-ecological-medium-fat-milk",
    9: "garant-ecological-standard-milk",
    10: "god-morgon-apple-juice",
    11: "god-morgon-orange-juice",
    12: "god-morgon-red-grapefruit-juice",
    13: "oatly-natural-oatghurt",
    14: "oatly-oat-milk",
    15: "tropicana-apple-juice",
    16: "tropicana-golden-grapefruit",
    17: "tropicana-juice-smooth",
    18: "tropicana-mandarin-morning",
    19: "yoggi-strawberry-yoghurt",
    20: "yoggi-vanilla-yoghurt",
    21: "asparagus",
    22: "aubergine",
    23: "avocado",
    24: "banana",
    25: "brown-cap-mushroom",
    26: "cabbage",
    27: "carrots",
    28: "conference-pear",
    29: "cucumber",
    30: "floury-potato",
    31: "galia-melon",
    32: "garlic",
    33: "ginger",
    34: "golden-delicious-apple",
    35: "granny-smith-apple",
    36: "green-bell-pepper",
    37: "kaiser-roll",
    38: "kiwi",
    39: "leek",
    40: "lemon",
    41: "lime",
    42: "mango",
    43: "nectarine",
    44: "onion",
    45: "orange-bell-pepper",
    46: "orange",
    47: "peach",
    48: "pineapple",
    49: "plum",
    50: "pomegranate",
    51: "red-apple",
    52: "red-bell-pepper",
    53: "red-beet",
    54: "red-grapefruit",
    55: "red-potato",
    56: "satsuma",
    57: "solid-potato",
    58: "sweet-potato",
    59: "tomato",
    60: "vine-tomato",
    61: "watermelon",
    62: "white-mushroom",
    63: "yellow-bell-pepper",
    64: "yellow-onion",
    65: "zucchini",
    66: "anjou-pear",
    67: "beef",
    68: "chicken-breast",
    69: "chicken-thigh",
    70: "ground-beef",
    71: "pork-chop",
    72: "salmon",
    73: "shrimp",
    74: "bread",
    75: "butter",
    76: "cheese",
    77: "cream",
    78: "eggs",
    79: "pasta",
    80: "yogurt",
}

# Map grocery-dataset product names to user-friendly kitchen item names
_GROCERY_DISPLAY: dict[str, str] = {
    "alpro-fresh-soy-milk": "Soy milk",
    "alpro-shelf-soy-milk": "Soy milk",
    "arla-ecological-medium-fat-milk": "Milk",
    "arla-lactose-medium-fat-milk": "Lactose-free milk",
    "arla-medium-fat-milk": "Milk",
    "arla-standard-milk": "Milk",
    "bravo-apple-juice": "Apple juice",
    "bravo-orange-juice": "Orange juice",
    "garant-ecological-medium-fat-milk": "Milk",
    "garant-ecological-standard-milk": "Milk",
    "god-morgon-apple-juice": "Apple juice",
    "god-morgon-orange-juice": "Orange juice",
    "god-morgon-red-grapefruit-juice": "Grapefruit juice",
    "oatly-natural-oatghurt": "Oat yogurt",
    "oatly-oat-milk": "Oat milk",
    "tropicana-apple-juice": "Apple juice",
    "tropicana-golden-grapefruit": "Grapefruit juice",
    "tropicana-juice-smooth": "Orange juice",
    "tropicana-mandarin-morning": "Mandarin juice",
    "yoggi-strawberry-yoghurt": "Strawberry yogurt",
    "yoggi-vanilla-yoghurt": "Vanilla yogurt",
    "asparagus": "Asparagus",
    "aubergine": "Eggplant",
    "avocado": "Avocado",
    "banana": "Banana",
    "brown-cap-mushroom": "Mushroom",
    "cabbage": "Cabbage",
    "carrots": "Carrots",
    "conference-pear": "Pear",
    "cucumber": "Cucumber",
    "floury-potato": "Potato",
    "galia-melon": "Melon",
    "garlic": "Garlic",
    "ginger": "Ginger",
    "golden-delicious-apple": "Apple",
    "granny-smith-apple": "Apple",
    "green-bell-pepper": "Green bell pepper",
    "kaiser-roll": "Bread roll",
    "kiwi": "Kiwi",
    "leek": "Leek",
    "lemon": "Lemon",
    "lime": "Lime",
    "mango": "Mango",
    "nectarine": "Nectarine",
    "onion": "Onion",
    "orange-bell-pepper": "Orange bell pepper",
    "orange": "Orange",
    "peach": "Peach",
    "pineapple": "Pineapple",
    "plum": "Plum",
    "pomegranate": "Pomegranate",
    "red-apple": "Apple",
    "red-bell-pepper": "Red bell pepper",
    "red-beet": "Beetroot",
    "red-grapefruit": "Grapefruit",
    "red-potato": "Potato",
    "satsuma": "Satsuma",
    "solid-potato": "Potato",
    "sweet-potato": "Sweet potato",
    "tomato": "Tomato",
    "vine-tomato": "Tomato",
    "watermelon": "Watermelon",
    "white-mushroom": "Mushroom",
    "yellow-bell-pepper": "Yellow bell pepper",
    "yellow-onion": "Onion",
    "zucchini": "Zucchini",
    "anjou-pear": "Pear",
    "beef": "Beef",
    "chicken-breast": "Chicken breast",
    "chicken-thigh": "Chicken thigh",
    "ground-beef": "Ground beef",
    "pork-chop": "Pork chop",
    "salmon": "Salmon",
    "shrimp": "Shrimp",
    "bread": "Bread",
    "butter": "Butter",
    "cheese": "Cheese",
    "cream": "Cream",
    "eggs": "Eggs",
    "pasta": "Pasta",
    "yogurt": "Yogurt",
}


def _display_name(raw: str) -> str:
    """Return a user-friendly display name for a detected class."""
    return _GROCERY_DISPLAY.get(raw, raw.replace("-", " ").title())


def _is_grocery_model(path: str) -> bool:
    """True when the model path looks like a Grocery Store Dataset checkpoint."""
    p = path.lower()
    return "grocery" in p or "gsd" in p


class YOLOService:
    """Detects grocery items in fridge/pantry photos using YOLO.

    Supports two model modes:
      - COCO (default): 10 food classes from the pretrained model.
      - Grocery: 81 classes when a model fine-tuned on the Grocery Store Dataset
        is provided via ``model_path`` or the ``REMMI_YOLO_MODEL`` env var.
    """

    def __init__(self, model_path: str | None = None):
        self._model = None
        self._model_path = model_path or os.environ.get("REMMI_YOLO_MODEL", "yolo11n.pt")
        self._grocery_mode = _is_grocery_model(self._model_path)

    @property
    def model(self):
        if self._model is None:
            logger.info(f"Loading YOLO model ({self._model_path}, mode={'grocery' if self._grocery_mode else 'coco'})...")
            from ultralytics import YOLO
            self._model = YOLO(self._model_path)
            logger.info("YOLO model ready.")
        return self._model

    @property
    def food_classes(self) -> dict[int, str]:
        """The class-id → raw-name table for the active model."""
        return GROCERY_CLASSES if self._grocery_mode else FOOD_ONLY_CLASSES

    @property
    def all_classes(self) -> dict[int, str]:
        """All classes the model knows about (including non-food for evaluation)."""
        return GROCERY_CLASSES if self._grocery_mode else COCO_FOOD_CLASSES

    @property
    def known_foods(self) -> list[str]:
        """Deduplicated display names the active model can recognise, for UI messages."""
        return sorted(set(_display_name(v) for v in self.food_classes.values()))

    def detect_groceries(self, image_path: str, confidence: float = 0.25) -> list[dict]:
        """Run YOLO detection on a fridge/pantry photo.

        Returns deduplicated food items with name, quantity, location, days_left, confidence.
        """
        results = self.model(image_path, conf=confidence, verbose=False)

        food_cls = self.food_classes
        seen: dict[str, dict] = {}  # display_name -> best detection

        for result in results:
            for box in result.boxes:
                cls_id = int(box.cls[0])
                conf = float(box.conf[0])

                if cls_id not in food_cls:
                    continue

                raw_name = food_cls[cls_id]
                display = _display_name(raw_name)

                if display in seen:
                    seen[display]["count"] += 1
                    if conf > seen[display]["confidence"]:
                        seen[display]["confidence"] = conf
                else:
                    seen[display] = {
                        "name": display,
                        "count": 1,
                        "confidence": conf,
                    }

        items: list[dict] = []
        for display, info in seen.items():
            count = info["count"]
            items.append({
                "name": info["name"],
                "quantity": f"{count} item{'s' if count > 1 else ''}",
                "location": guess_location(display),
                "days_left": estimate_expiration(display),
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
        all_cls = self.all_classes
        food_cls = self.food_classes
        detections = []

        for result in results:
            for box in result.boxes:
                cls_id = int(box.cls[0])
                if cls_id not in all_cls:
                    continue
                x1, y1, x2, y2 = box.xyxy[0].tolist()
                raw_name = all_cls[cls_id]
                detections.append({
                    "class_id": cls_id,
                    "class_name": raw_name,
                    "display_name": _display_name(raw_name),
                    "confidence": float(box.conf[0]),
                    "bbox": [x1, y1, x2, y2],
                    "is_food": cls_id in food_cls,
                })

        return {"items": items, "detections": detections}


# Singleton instance
yolo_service = YOLOService()
