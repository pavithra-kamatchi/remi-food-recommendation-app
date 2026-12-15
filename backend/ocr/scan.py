"""Scan your own receipt photo and see what the pipeline extracts.

    cd backend
    .venv/bin/python -m ocr.scan path/to/receipt.jpg            # JPEG or PNG
    .venv/bin/python -m ocr.scan receipt.jpg --out /tmp/scan --json
    .venv/bin/python -m ocr.scan receipt.jpg --parser baseline   # the rule-based baseline, for comparison

Prints the extracted items and warnings, and writes into --out (default ocr/results/scans/<photo name>/, which
Git ignores):
    <name>.scan.json   everything: OCR detections, reconstructed rows, items, metadata, warnings
    <name>.rows.txt    the reconstructed receipt rows with the role the parser gave each
    <name>.scan.jpg    the photo with each item outlined (green food, orange non-food, blue unknown; red
                       outline = needs review) and every other row in grey
Nothing leaves this computer: OCR runs locally.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parent / "results" / "scans"
COLORS = {"food": (0, 158, 115), "non_food": (230, 159, 0), "unknown": (0, 114, 178)}


def _fmt(v, style):
    if v is None:
        return "-"
    return f"{v:,.0f}" if style == "grouped" else f"{v:.2f}"


def report(result: dict, path: str) -> str:
    r = result
    style = r["number_style"]
    m = r.get("metadata") or {}
    L = [f"Receipt: {path}"]
    st = m.get("store_name") or {}
    head = [f"store: {st.get('value') or st['text']}" + (f" #{st['store_number']}" if st.get("store_number") else "")
            if st else None,
            f"date: {m['date']['text']}" if "date" in m else None,
            f"total: {_fmt(m['total']['value'], style)}" if "total" in m else None]
    if any(head):
        L.append("  " + " | ".join(h for h in head if h))
    L.append(f"Items ({r['algorithm']} parser): {r['num_items']} found, {r['num_uncertain']} uncertain, "
             f"{r['num_review']} to review")
    L.append("")
    L.append(f"{'#':>3}  {'item (as printed)':34} {'quantity':>14} {'size':>9} {'unit price':>10} {'price':>10}  {'food?':9} review")
    for k, it in enumerate(r["items"], 1):
        q = it["quantity"]
        qty = (f"{q['value']:g} {q['unit']}" if q["observed"] else f"1 (assumed)")
        size = _size(it["package_size"])
        up = _fmt(it["unit_price"]["value"], style) if it["unit_price"] else "-"
        tot = _fmt(it["line_total"]["value"], style) if it["line_total"] else "-"
        name = it["name_raw"] or "(no readable name)"
        flag = ("? " if it["status"] == "uncertain" else "") + ", ".join(x.replace("_", " ") for x in it["review_reasons"]
                                                                       if x != "uncertain_item")
        L.append(f"{k:>3}  {name[:34]:34} {qty:>14} {size[:9]:>9} {up:>10} {tot:>10}  {it['food']['class']:9} {flag}")
        for d in it["discounts"]:
            L.append(f"{'':5}discount {_fmt(d['value'], style)}  ({d['text']})")
    if not r["items"]:
        L.append("  (none)")
    L.append("")
    L.append("'? ' = uncertain: kept for you to confirm rather than dropped. Quantity '1 (assumed)' = not printed.")
    L += _checks_text(r, style)
    if r["warnings"] or r.get("unassigned_rows"):
        L.append("Warnings:")
        L += [f"  - {w}" for w in r["warnings"]]
        L += [f"  - row not attached to an item: {u['text']!r} ({u['reason']})" for u in r.get("unassigned_rows", [])]
    return "\n".join(L)


def _size(p: dict | None) -> str:
    """Package size as read: '52 oz', 'gallon' (unit only), '52 oz?' (a candidate reading of the OCR text)."""
    if not p:
        return "-"
    s = p["unit"] if p.get("value") is None else f"{p['value']:g} {p['unit']}"
    return s + ("?" if p.get("status") == "candidate" else "")


CHECK_NAMES = {"items_sum": "items add up to the subtotal", "subtotal_adjustments_total": "subtotal and adjustments give the total",
               "payment_minus_change": "payment minus change equals the total"}


def _checks_text(r: dict, style: str) -> list[str]:
    """Receipt arithmetic and every number the parser read differently from the OCR text."""
    c = r.get("consistency")
    if not c:
        return []
    L = [""]
    receipt = [x for x in c["checks"] if x["check"] in CHECK_NAMES]
    if receipt:
        L.append("Receipt arithmetic: " + "; ".join(f"{CHECK_NAMES[x['check']]}: {'yes' if x['status'] == 'consistent' else 'NO'}"
                                                    for x in receipt))
    cp = c["currency_prefix"]
    secs = [s for s, d in cp.get("by_section_decision", {}).items() if d == "currency_prefix"]
    if secs:
        L.append(f"The printed '$' is read by OCR as a digit on the {' and '.join(secs)} lines; those amounts are read "
                 "without it.")
    sv = (r.get("metadata") or {}).get("savings_reported")
    if sv:
        why = sv["cues"][0] if sv["decided_by"] == "position" else "the receipt adds up without it"
        L.append(f"Savings line '{sv['text']}' is reported, not deducted ({why}).")
    for a in c.get("adjustments", []):
        if a.get("decided_by") == "undetermined":
            L.append(f"Savings line '{a['text']}': cannot tell whether it was deducted or only reported; check it.")
    L.append("Receipt needs review: " + (", ".join(x.replace("_", " ") for x in r["review_reasons"]) if r.get("review_required") else "no"))
    fixes = []
    for k, it in enumerate(r["items"], 1):
        for label, fld in (("price", it["line_total"]), ("unit price", it["unit_price"])):
            if fld and fld.get("provenance") == "corrected":
                why = ", ".join(fld.get("verified_by") or []) or "not confirmed by the receipt"
                fixes.append(f"  #{k} {label}: OCR '{fld['text']}' -> {_fmt(fld['value'], style)} "
                             f"({', '.join(fld['corrections'])}; confirmed by: {why})")
    if fixes:
        L.append("Numbers read differently from the OCR text:")
        L += fixes
    hints = [f"  #{k} '{m['word']}'" + (f" may be '{m['suggestion']}'" if m.get("suggestion") else f" ({m['why']})")
             for k, it in enumerate(r["items"], 1) for m in (it.get("name_evidence") or {}).get("possible_misreads", [])]
    if hints:
        L.append("Possible misread words in product names (hints only; names are left as printed):")
        L += hints
    return L


def rows_text(layout: dict, result: dict) -> str:
    role = {r["row_id"]: r for r in result["rows"]}
    out = []
    for r in layout["rows"]:
        x = role.get(r["row_id"])
        tag = "ambiguous" if r["kind"] == "ambiguous" else (x["role"] if x else "")
        item = x["item_id"] if x and x["item_id"] else ""
        flags = ",".join(r["flags"])
        out.append(f"{r['reading_order']:3d} {tag:13} {item:5} {r['text']}{'   [' + flags + ']' if flags else ''}")
    return "\n".join(out) + "\n"


def render(img, layout: dict, result: dict, max_side: int = 1600):
    from PIL import Image, ImageDraw, ImageFont

    im = Image.fromarray(img.rgb).convert("RGB")
    sc = min(1.0, max_side / max(im.size))
    im = im.resize((round(im.width * sc), round(im.height * sc)))
    ov = Image.new("RGBA", im.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    font = ImageFont.load_default(size=max(12, im.height // 80))
    tf = lambda pts: [(x * sc, y * sc) for x, y in pts]  # noqa: E731
    in_item = {rid for it in result["items"] for rid in it["source"]["row_ids"]}
    for r in layout["rows"]:
        if r["row_id"] not in in_item:
            d.polygon(tf(r["polygon"]), outline=(150, 150, 150, 160), width=1)
    rows_by_id = {r["row_id"]: r for r in layout["rows"]}
    for k, it in enumerate(result["items"], 1):
        pts = [p for rid in it["source"]["row_ids"] for p in rows_by_id[rid]["polygon"]]
        xs, ys = [p[0] * sc for p in pts], [p[1] * sc for p in pts]
        box = (min(xs) - 3, min(ys) - 3, max(xs) + 3, max(ys) + 3)
        col = COLORS[it["food"]["class"]]
        d.rectangle(box, fill=col + (50,), outline=col + (255,), width=2)
        if it["review_required"]:
            d.rectangle((box[0] - 3, box[1] - 3, box[2] + 3, box[3] + 3), outline=(220, 30, 30, 255), width=3)
        d.text((max(0, box[0] - 4), box[1]), f"{k}", fill=(220, 30, 30, 255) if it["review_required"] else col + (255,),
               font=font, anchor="ra")
    out = Image.alpha_composite(im.convert("RGBA"), ov).convert("RGB")
    legend = Image.new("RGB", (out.width, font.size * 2 + 10), "white")
    ld = ImageDraw.Draw(legend)
    ld.text((6, 4), "items: green food  orange non-food  blue unknown  | red outline: review  | grey: other rows",
            fill="black", font=font)
    ld.text((6, 6 + font.size), f"{result['num_items']} items, {result['num_uncertain']} uncertain, "
                                f"{result['num_review']} to review", fill="black", font=font)
    final = Image.new("RGB", (out.width, out.height + legend.height), "white")
    final.paste(legend, (0, 0))
    final.paste(out, (0, legend.height))
    return final


def _jsonable(run: dict) -> dict:
    return {"schema": "receipt-scan/1", "pipeline": {"readtext": run["prediction"]["engine"].get("readtext_overrides"),
                                                     "two_pass": "stage A", "rows": "adaptive",
                                                     "parser": run["parse"]["algorithm"]},
            "seconds": run["seconds"], "parse": run["parse"], "rows": run["rows"], "prediction": run["prediction"]}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m ocr.scan", description="Extract grocery items from a receipt photo.")
    ap.add_argument("image", help="JPEG or PNG photo of a receipt")
    ap.add_argument("--out", type=Path, help=f"output folder (default {OUT}/<photo name>)")
    ap.add_argument("--parser", choices=["contextual", "baseline"], default="contextual")
    ap.add_argument("--device", choices=["cpu", "mps"], default="cpu")
    ap.add_argument("--json", action="store_true", help="also print the structured result (items, metadata, warnings)")
    ap.add_argument("--no-image", action="store_true", help="skip the annotated image")
    a = ap.parse_args(argv)

    from ocr import pipeline
    from ocr.ocr_engine import OCRError

    print("Running OCR (the first run loads the models; a receipt takes a few seconds on CPU)...", file=sys.stderr)
    try:
        run = pipeline.run(a.image, parser=a.parser, device=a.device)
    except OCRError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    name = Path(a.image).stem
    out = a.out or OUT / name
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{name}.scan.json").write_text(json.dumps(_jsonable(run), indent=1, ensure_ascii=False, default=list) + "\n")
    (out / f"{name}.rows.txt").write_text(rows_text(run["rows"], run["parse"]))
    if not a.no_image:
        render(run["image"], run["rows"], run["parse"]).save(out / f"{name}.scan.jpg", quality=88)
    print(report(run["parse"], a.image))
    if a.json:
        p = run["parse"]
        print(json.dumps({"items": p["items"], "metadata": p["metadata"], "warnings": p["warnings"],
                          "unassigned_rows": p["unassigned_rows"]}, indent=1, ensure_ascii=False, default=list))
    s = run["seconds"]
    print(f"\nTime: {s['total']:.1f}s (OCR {s['ocr']:.1f}s, second pass {s['second_pass']:.1f}s, "
          f"rows {1000 * s['rows']:.0f} ms, parsing {1000 * s['parse']:.0f} ms)")
    print(f"Files: {out}/{name}.scan.json, {name}.rows.txt" + ("" if a.no_image else f", {name}.scan.jpg"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
