"""Internal annotation format (schema 0.2) and a dependency-free validator.

One JSON record per image. Every annotation layer is optional:

    layers.<name> == null / missing   ->  NOT ANNOTATED (unknown; never score against it)
    layers.<name>.data == []          ->  annotated, and there is nothing of that kind

Each present layer states its `coverage`:
    "complete"  every instance of that kind in the image is annotated
    "partial"   only some are (e.g. UniqueData transcribes item/store/date/total lines only)
    "unknown"   the source does not say and we have not verified it

Layers
    text      full transcription. Only if the source gives one, or derived from a
              complete segments layer (then `derived_from` says so).
    segments  text pieces with a polygon and verbatim text (`granularity` word|line|region).
    rows      printed rows: ordered groups of segment ids.
    items     purchased line items. Fields are verbatim strings as printed; numbers
              are NOT parsed here (that is the parser's job, evaluated separately).
    fields    key-value facts (store_name, date, total, ...), verbatim strings.
    regions   untranscribed areas, e.g. the receipt outline or "don't care" zones.
    dates     packaging only: printed dates with their meaning.

`original` keeps the source annotation verbatim, so nothing is lost in conversion.
`meta` (optional) holds free-form facts about the image, e.g. store_chain.
Coordinates are pixels in the stored image (EXIF orientation not applied);
polygons are [[x, y], ...], 4 points, clockwise starting at the box's top-left.
"""

from __future__ import annotations

SCHEMA_VERSION = "0.2"

KINDS = {"receipt", "packaging"}
TRACKS = {"benchmark", "grocery", "packaging"}  # evaluated and reported separately
SPLITS = {"dev", "test"}
COVERAGE = {"complete", "partial", "unknown"}
GRANULARITY = {"word", "line", "region"}
ROW_ROLES = {"item", "item_detail", "header", "store", "address", "date", "subtotal", "tax",
             "total", "payment", "other", None}
ITEM_STATUS = {"purchased", "voided", "discount", "return", None}
DATE_TYPES = {"best_by", "use_by", "sell_by", "expires", "packed_on", "unknown"}
LAYERS = {"text", "segments", "rows", "items", "fields", "regions", "dates"}

# Canonical field keys. Anything else keeps the source's own key name.
CANONICAL_FIELDS = {"store_name", "address", "date", "time", "datetime", "total", "subtotal", "tax"}


def _is_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _check_polygon(p, where: str, errs: list[str], width=None, height=None, tol: float = 0.0) -> None:
    if not (isinstance(p, list) and len(p) >= 3 and all(isinstance(q, list) and len(q) == 2 and all(_is_num(c) for c in q) for q in p)):
        errs.append(f"{where}: polygon must be a list of >=3 [x, y] number pairs")
        return
    if width is not None and height is not None and tol is not None:
        for x, y in p:
            if not (-tol <= x <= width + tol and -tol <= y <= height + tol):
                errs.append(f"{where}: point {[x, y]} outside image {width}x{height} (tolerance {tol}px)")
                return


def _opt_str(v) -> bool:
    return v is None or isinstance(v, str)


def validate_record(rec: dict, *, bounds_tolerance: float | None = None, allow_unfinalized: bool = False) -> list[str]:
    """Return a list of problems (empty == valid).

    bounds_tolerance: if a number, polygon points must lie within the image
    (+/- that many pixels). Source boxes sometimes spill slightly past the
    edge, so this is reported separately from structural errors.
    allow_unfinalized: accept a hand-written record before `python -m ocr.dataprep self`
    has filled in split and image facts (sha256, width, height, format).
    """
    e: list[str] = []
    if not isinstance(rec, dict):
        return ["record must be an object"]
    if rec.get("schema_version") != SCHEMA_VERSION:
        e.append(f"schema_version must be {SCHEMA_VERSION!r}")
    if not isinstance(rec.get("id"), str) or not rec.get("id"):
        e.append("id must be a non-empty string")
    if rec.get("kind") not in KINDS:
        e.append(f"kind must be one of {sorted(KINDS)}")
    if rec.get("track") not in TRACKS:
        e.append(f"track must be one of {sorted(TRACKS)}")
    if rec.get("split") not in SPLITS and not (allow_unfinalized and rec.get("split") is None):
        e.append(f"split must be one of {sorted(SPLITS)}")
    if not isinstance(rec.get("group_id"), str) or not rec.get("group_id"):
        e.append("group_id must be a non-empty string (one physical receipt / product)")
    if rec.get("kind") == "packaging" and rec.get("track") != "packaging":
        e.append("packaging records must use track 'packaging'")
    if rec.get("kind") == "receipt" and rec.get("track") == "packaging":
        e.append("receipt records cannot use track 'packaging'")

    src = rec.get("source")
    if not isinstance(src, dict):
        e.append("source must be an object")
    else:
        for k in ("dataset", "license"):
            if not isinstance(src.get(k), str) or not src.get(k):
                e.append(f"source.{k} must be a non-empty string")
        for k in ("url", "revision", "original_split", "original_id", "license_url", "attribution"):
            if not _opt_str(src.get(k)):
                e.append(f"source.{k} must be a string or null")
        if src.get("original_index") is not None and not isinstance(src.get("original_index"), int):
            e.append("source.original_index must be an integer or null")

    img = rec.get("image")
    W = H = None
    if not isinstance(img, dict):
        e.append("image must be an object")
    else:
        if not isinstance(img.get("file"), str) or not img.get("file"):
            e.append("image.file must be a non-empty string")
        sha = img.get("sha256")
        W, H = img.get("width"), img.get("height")
        if allow_unfinalized and sha is None:
            W = H = None
        else:
            if not (isinstance(sha, str) and len(sha) == 64 and all(c in "0123456789abcdef" for c in sha)):
                e.append("image.sha256 must be 64 lower-case hex characters")
            if not (isinstance(W, int) and W > 0 and isinstance(H, int) and H > 0):
                e.append("image.width/height must be positive integers")
                W = H = None
            if not isinstance(img.get("format"), str):
                e.append("image.format must be a string")

    if not isinstance(rec.get("meta", {}), dict):
        e.append("meta must be an object (free-form facts such as store_chain)")
    if not isinstance(rec.get("flags", []), list) or not all(isinstance(f, str) for f in rec.get("flags", [])):
        e.append("flags must be a list of strings")

    layers = rec.get("layers")
    if not isinstance(layers, dict):
        e.append("layers must be an object (use {} if nothing is annotated)")
        return e
    unknown = set(layers) - LAYERS
    if unknown:
        e.append(f"unknown layers: {sorted(unknown)}")
    tol = bounds_tolerance

    seg_ids: set[str] = set()
    row_ids: set[str] = set()

    def layer(name):
        L = layers.get(name)
        if L is None:
            return None
        if not isinstance(L, dict):
            e.append(f"layers.{name} must be an object or null")
            return None
        if L.get("coverage") not in COVERAGE:
            e.append(f"layers.{name}.coverage must be one of {sorted(COVERAGE)}")
        return L

    def ids_unique(items, where):
        seen = set()
        for i, it in enumerate(items):
            iid = it.get("id") if isinstance(it, dict) else None
            if not isinstance(iid, str) or not iid:
                e.append(f"{where}[{i}].id must be a non-empty string")
            elif iid in seen:
                e.append(f"{where}: duplicate id {iid!r}")
            else:
                seen.add(iid)
        return seen

    L = layer("text")
    if L is not None:
        if not isinstance(L.get("value"), str):
            e.append("layers.text.value must be a string")
        if not _opt_str(L.get("derived_from")):
            e.append("layers.text.derived_from must be a string or null")

    L = layer("segments")
    if L is not None:
        if L.get("granularity") not in GRANULARITY:
            e.append(f"layers.segments.granularity must be one of {sorted(GRANULARITY)}")
        data = L.get("data")
        if not isinstance(data, list):
            e.append("layers.segments.data must be a list")
        else:
            seg_ids = ids_unique(data, "layers.segments.data")
            for i, s in enumerate(data):
                if not isinstance(s, dict):
                    continue
                w = f"layers.segments.data[{i}]"
                _check_polygon(s.get("polygon"), w, e, W, H, tol)
                if not isinstance(s.get("text"), str):
                    e.append(f"{w}.text must be a string (verbatim; '' only if truly empty)")
                if "legible" in s and not isinstance(s["legible"], bool):
                    e.append(f"{w}.legible must be a boolean")

    L = layer("rows")
    if L is not None:
        data = L.get("data")
        if not isinstance(data, list):
            e.append("layers.rows.data must be a list")
        else:
            row_ids = ids_unique(data, "layers.rows.data")
            for i, r in enumerate(data):
                if not isinstance(r, dict):
                    continue
                w = f"layers.rows.data[{i}]"
                sids = r.get("segment_ids")
                if not isinstance(sids, list):
                    e.append(f"{w}.segment_ids must be a list")
                else:
                    for sid in sids:
                        if sid not in seg_ids:
                            e.append(f"{w}: segment id {sid!r} not in layers.segments")
                if r.get("role") not in ROW_ROLES:
                    e.append(f"{w}.role must be one of {sorted(x for x in ROW_ROLES if x)} or null")
                if "text" in r and not _opt_str(r["text"]):
                    e.append(f"{w}.text must be a string or null")
                if "polygon" in r and r["polygon"] is not None:
                    _check_polygon(r["polygon"], w, e, W, H, tol)

    L = layer("items")
    if L is not None:
        data = L.get("data")
        if not isinstance(data, list):
            e.append("layers.items.data must be a list")
        else:
            ids_unique(data, "layers.items.data")
            for i, it in enumerate(data):
                if not isinstance(it, dict):
                    continue
                w = f"layers.items.data[{i}]"
                for k in ("row_ids", "segment_ids"):
                    if not isinstance(it.get(k, []), list):
                        e.append(f"{w}.{k} must be a list")
                for rid in it.get("row_ids", []) or []:
                    if rid not in row_ids:
                        e.append(f"{w}: row id {rid!r} not in layers.rows")
                for sid in it.get("segment_ids", []) or []:
                    if sid not in seg_ids:
                        e.append(f"{w}: segment id {sid!r} not in layers.segments")
                for k in ("text_raw", "name_raw", "name_normalized", "code", "unit_price_text", "line_total_text"):
                    if not _opt_str(it.get(k)):
                        e.append(f"{w}.{k} must be a string or null")
                q = it.get("quantity")
                if q is not None:
                    if not isinstance(q, dict):
                        e.append(f"{w}.quantity must be an object or null")
                    else:
                        if not _opt_str(q.get("text")) or not _opt_str(q.get("unit")):
                            e.append(f"{w}.quantity.text/unit must be strings or null")
                        if q.get("value") is not None and not _is_num(q.get("value")):
                            e.append(f"{w}.quantity.value must be a number or null")
                        if q.get("explicit") is not None and not isinstance(q.get("explicit"), bool):
                            e.append(f"{w}.quantity.explicit must be a boolean or null")
                if it.get("status") not in ITEM_STATUS:
                    e.append(f"{w}.status must be one of {sorted(x for x in ITEM_STATUS if x)} or null")
                if it.get("is_food") is not None and not isinstance(it.get("is_food"), bool):
                    e.append(f"{w}.is_food must be a boolean or null")
                if not isinstance(it.get("sub_items", []), list):
                    e.append(f"{w}.sub_items must be a list")

    L = layer("fields")
    if L is not None:
        data = L.get("data")
        if not isinstance(data, list):
            e.append("layers.fields.data must be a list")
        else:
            for i, f in enumerate(data):
                w = f"layers.fields.data[{i}]"
                if not isinstance(f, dict) or not isinstance(f.get("key"), str) or not isinstance(f.get("text"), str):
                    e.append(f"{w} must have string 'key' and 'text'")
                    continue
                if not _opt_str(f.get("source_key")):
                    e.append(f"{w}.source_key must be a string or null")
                for sid in f.get("segment_ids", []) or []:
                    if sid not in seg_ids:
                        e.append(f"{w}: segment id {sid!r} not in layers.segments")

    L = layer("regions")
    if L is not None:
        data = L.get("data")
        if not isinstance(data, list):
            e.append("layers.regions.data must be a list")
        else:
            for i, r in enumerate(data):
                w = f"layers.regions.data[{i}]"
                if not isinstance(r, dict) or not isinstance(r.get("label"), str):
                    e.append(f"{w} must have a string 'label'")
                    continue
                # region outlines (e.g. CORD's roi) may legitimately extend past the image edge
                _check_polygon(r.get("polygon"), w, e)

    L = layer("dates")
    if L is not None:
        if rec.get("kind") != "packaging":
            e.append("layers.dates is only for packaging records")
        data = L.get("data")
        if not isinstance(data, list):
            e.append("layers.dates.data must be a list")
        else:
            ids_unique(data, "layers.dates.data")
            for i, d in enumerate(data):
                if not isinstance(d, dict):
                    continue
                w = f"layers.dates.data[{i}]"
                if d.get("polygon") is not None:  # optional: hand labelling without a tool records text only
                    _check_polygon(d.get("polygon"), w, e, W, H, tol)
                if not isinstance(d.get("text"), str):
                    e.append(f"{w}.text must be a string")
                iso = d.get("date")
                if iso is not None and not (isinstance(iso, str) and _valid_partial_iso(iso)):
                    e.append(f"{w}.date must be YYYY, YYYY-MM or YYYY-MM-DD, or null if unreadable")
                if d.get("type") not in DATE_TYPES:
                    e.append(f"{w}.type must be one of {sorted(DATE_TYPES)}")
                if not isinstance(d.get("is_expiration"), bool):
                    e.append(f"{w}.is_expiration must be a boolean")
                if "legible" in d and not isinstance(d["legible"], bool):
                    e.append(f"{w}.legible must be a boolean")
    return e


def _valid_partial_iso(s: str) -> bool:
    import datetime

    parts = s.split("-")
    try:
        if len(parts) == 1 and len(parts[0]) == 4:
            int(parts[0])
            return True
        if len(parts) == 2 and len(parts[0]) == 4 and len(parts[1]) == 2:
            return 1 <= int(parts[1]) <= 12 and int(parts[0]) > 0
        if len(parts) == 3:
            datetime.date.fromisoformat(s)
            return True
    except ValueError:
        return False
    return False
