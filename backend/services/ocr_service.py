"""OCR service: wraps the existing receipt OCR pipeline for the API.

The pipeline at backend/ocr/pipeline.py handles:
  image -> EasyOCR -> row reconstruction -> contextual parsing -> structured items

This service converts the raw pipeline output into the format needed by the API.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

from services.ingredient_normalizer import estimate_expiration, guess_location, normalize

logger = logging.getLogger(__name__)

# Ensure the backend directory is on the path so ocr.* imports work
_backend_dir = str(Path(__file__).resolve().parent.parent)
if _backend_dir not in sys.path:
    sys.path.insert(0, _backend_dir)


class OCRService:
    """Wraps the EasyOCR receipt pipeline. Models are loaded lazily on first use."""

    def __init__(self):
        self._engine = None

    @property
    def engine(self):
        if self._engine is None:
            logger.info("Loading EasyOCR engine (first scan, may take a few seconds)...")
            from ocr.ocr_engine import OCREngine
            self._engine = OCREngine("cpu")
            logger.info("EasyOCR engine ready.")
        return self._engine

    def process_receipt(self, image_path: str) -> list[dict]:
        """Run the full OCR pipeline on a receipt image.

        Returns a list of dicts with keys: name, quantity, location, days_left,
        confidence, food_class, normalized_name.
        """
        from ocr.pipeline import run as run_pipeline

        result = run_pipeline(image_path, engine=self.engine)
        parse_result = result["parse"]
        items = []

        for raw_item in parse_result.get("items", []):
            food_class = raw_item.get("food", {}).get("class", "unknown")
            # Skip non-food items
            if food_class == "non_food":
                continue

            name = (raw_item.get("name_raw") or "").strip()
            if not name:
                continue

            # Extract quantity
            qty = raw_item.get("quantity", {})
            if qty.get("observed"):
                qty_str = f"{qty.get('value', 1)} {qty.get('unit', 'item')}"
            else:
                qty_str = "1 item"

            items.append({
                "name": name.title(),
                "quantity": qty_str,
                "location": guess_location(name),
                "days_left": estimate_expiration(name),
                "confidence": 1.0 if raw_item.get("status") == "item" else 0.6,
                "food_class": food_class,
                "normalized_name": normalize(name),
            })

        return items

    def process_expiration_label(self, image_path: str) -> str | None:
        """Extract expiration date text from a food packaging label.

        Uses the same EasyOCR engine but looks for date patterns
        in the recognized text rather than parsing receipt structure.
        """
        import re

        from ocr.preprocess import load

        img = load(image_path)
        from ocr.ocr_engine import OCREngine

        engine = self.engine
        pred = engine.predict_arrays(
            img.rgb, img.grey,
            {"id": "label", "width": img.size[0], "height": img.size[1]},
        )

        all_text = " ".join(
            det.get("text", "") for det in pred.get("detections", [])
        )

        # Look for common date patterns
        date_patterns = [
            r"(?:exp|use by|best before|best by|bb|sell by)[:\s]*(\d{1,2}[/\-\.]\d{1,2}[/\-\.]\d{2,4})",
            r"(\d{1,2}[/\-\.]\d{1,2}[/\-\.]\d{2,4})",
            r"(\d{4}[/\-\.]\d{1,2}[/\-\.]\d{1,2})",
            r"(?:exp|use by|best before)\s+(\w+\s+\d{1,2},?\s+\d{4})",
        ]

        for pattern in date_patterns:
            match = re.search(pattern, all_text, re.IGNORECASE)
            if match:
                return match.group(1).strip()

        return None


# Singleton instance
ocr_service = OCRService()
