"""Scan endpoints: receipt OCR and fridge photo detection."""

from __future__ import annotations

import os
import tempfile

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile

from auth import get_current_user
from models import User
from schemas import ScanItemResponse

router = APIRouter(prefix="/scan", tags=["scan"])


@router.post("/receipt", response_model=list[ScanItemResponse])
async def scan_receipt(
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
):
    """Upload a receipt photo for OCR processing.

    Uses EasyOCR + contextual parser to extract grocery items from the receipt.
    Returns a list of detected items for the user to review before adding to inventory.
    """
    if not file.content_type or not file.content_type.startswith("image/"):
        raise HTTPException(status_code=400, detail="File must be an image")

    suffix = _suffix_from_content_type(file.content_type)
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        content = await file.read()
        tmp.write(content)
        tmp_path = tmp.name

    try:
        from services.ocr_service import ocr_service
        items = ocr_service.process_receipt(tmp_path)
        return [
            ScanItemResponse(
                name=item["name"],
                quantity=item["quantity"],
                location=item["location"],
                days_left=item["days_left"],
                confidence=item["confidence"],
                food_class=item["food_class"],
            )
            for item in items
        ]
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"OCR processing failed: {e}")
    finally:
        os.unlink(tmp_path)


@router.post("/fridge", response_model=list[ScanItemResponse])
async def scan_fridge(
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
):
    """Upload a fridge/pantry photo for YOLO-based grocery detection.

    Uses YOLOv11 to detect food items visible in the image.
    Returns a list of detected items for the user to review before adding to inventory.
    """
    if not file.content_type or not file.content_type.startswith("image/"):
        raise HTTPException(status_code=400, detail="File must be an image")

    suffix = _suffix_from_content_type(file.content_type)
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        content = await file.read()
        tmp.write(content)
        tmp_path = tmp.name

    try:
        from services.yolo_service import yolo_service
        items = yolo_service.detect_groceries(tmp_path)
        return [
            ScanItemResponse(
                name=item["name"],
                quantity=item["quantity"],
                location=item["location"],
                days_left=item["days_left"],
                confidence=item["confidence"],
                food_class=item.get("food_class", "food"),
            )
            for item in items
        ]
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Detection failed: {e}")
    finally:
        os.unlink(tmp_path)


@router.post("/expiration", response_model=dict)
async def scan_expiration(
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
):
    """Upload a food packaging photo to extract the expiration date.

    Uses OCR to find and parse date patterns on the label.
    """
    if not file.content_type or not file.content_type.startswith("image/"):
        raise HTTPException(status_code=400, detail="File must be an image")

    suffix = _suffix_from_content_type(file.content_type)
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        content = await file.read()
        tmp.write(content)
        tmp_path = tmp.name

    try:
        from services.ocr_service import ocr_service
        date_text = ocr_service.process_expiration_label(tmp_path)
        return {"expiration_date": date_text, "found": date_text is not None}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"OCR processing failed: {e}")
    finally:
        os.unlink(tmp_path)


def _suffix_from_content_type(ct: str) -> str:
    mapping = {
        "image/jpeg": ".jpg",
        "image/png": ".png",
        "image/heic": ".heic",
        "image/heif": ".heif",
        "image/webp": ".webp",
    }
    return mapping.get(ct, ".jpg")
