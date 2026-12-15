"""Handoff fixes: discount semantics, store identification, package size, name evidence.

Every receipt here is invented (stores, products, prices). Layouts are rebuilt with ocr.rows.reconstruct and parsed
as in the real pipeline.
"""

import pytest

from ocr import rows as R
from ocr.parsing import parse
from ocr.parsing.product import name_evidence, package_size, receipt_words

H, PITCH, CW = 20, 30, 11


def _box(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def layout(lines, conf=0.9, heights=None):
    """lines: rows of (x, text) or (x, text, confidence); heights: {row index: text height} for large print."""
    dets, y = [], 100
    for k, words in enumerate(lines):
        h = (heights or {}).get(k, H)
        for w in words:
            x, t, c = (w + (conf,))[:3]
            dets.append({"index": len(dets), "polygon": _box(100 + x, y, 100 + x + max(12, CW * len(t) * h // H), y + h),
                         "text": t, "confidence": c})
        y += PITCH + (h - H)
    return R.reconstruct({"image": {"id": "synthetic"}, "detections": dets})


HEAD = [[(100, "PANTRY PLUS")], [(60, "48 OAK AVE")], [(60, "07/03/25 18:05")]]


def adjustment(r, text):
    return next(a for a in r["consistency"]["adjustments"] if text in (a["text"] or ""))


def check(r, name):
    return next((c for c in r["consistency"]["checks"] if c["check"] == name), None)


# --- 1. discount semantics -------------------------------------------------------------------------------------------

def test_savings_summary_after_payment_is_informational_not_subtracted():
    r = parse(layout(HEAD + [[(0, "RICE"), (330, "2.50")], [(0, "BEANS"), (330, "3.00")],
                             [(40, "SUBTOTAL"), (330, "5.50")], [(40, "TAX"), (330, "0.39")],
                             [(40, "TOTAL"), (330, "5.89")], [(40, "CASH"), (330, "10.00")],
                             [(40, "CHANGE"), (330, "4.11")], [(60, "YOU SAVED 1.25")]]))
    assert check(r, "subtotal_adjustments_total")["status"] == "consistent"
    a = adjustment(r, "1.25")
    assert (a["semantics"], a["decided_by"]) == ("informational", "position") and a["verified_by"] == []
    assert r["metadata"]["savings_reported"]["value"] == 1.25
    assert not r["review_required"]


def test_discount_with_minus_sign_is_applied_and_verified():
    r = parse(layout(HEAD + [[(0, "RICE"), (330, "4.00")], [(0, "BEANS"), (330, "6.00")],
                             [(40, "SUBTOTAL"), (330, "10.00")], [(40, "COUPON"), (330, "-2.00")],
                             [(40, "TOTAL"), (330, "8.00")]]))
    a = adjustment(r, "2.00")
    assert (a["value"], a["semantics"], a["decided_by"]) == (-2.0, "adjustment", "sign")
    assert "subtotal_adjustments_total" in a["verified_by"]
    assert "savings_reported" not in r["metadata"]


@pytest.mark.parametrize("total,semantics", [("9.00", "adjustment"), ("10.00", "informational")])
def test_savings_wording_without_sign_is_decided_by_the_arithmetic(total, semantics):
    # the same printed line means a deduction on one receipt and a summary of reductions already in the prices on
    # another: only the subtotal -> total arithmetic tells them apart
    r = parse(layout(HEAD + [[(0, "RICE"), (330, "4.00")], [(0, "BEANS"), (330, "6.00")],
                             [(40, "SUBTOTAL"), (330, "10.00")], [(40, "YOUR SAVINGS"), (330, "1.00")],
                             [(40, "TOTAL"), (330, total)]]))
    a = adjustment(r, "1.00")
    assert (a["semantics"], a["decided_by"]) == (semantics, "arithmetic")
    assert check(r, "subtotal_adjustments_total")["status"] == "consistent"
    assert "discount_semantics_undetermined" not in r["review_reasons"]


def test_savings_that_fits_no_arithmetic_stays_undetermined():
    r = parse(layout(HEAD + [[(0, "RICE"), (330, "4.00")], [(0, "BEANS"), (330, "6.00")],
                             [(40, "SUBTOTAL"), (330, "10.00")], [(40, "YOUR SAVINGS"), (330, "1.00")],
                             [(40, "TOTAL"), (330, "9.50")]]))
    a = adjustment(r, "1.00")
    assert a["decided_by"] == "undetermined"
    assert "discount_semantics_undetermined" in r["review_reasons"] and r["review_required"]
    assert "savings_reported" not in r["metadata"]  # not reported as a fact while its meaning is unknown


@pytest.mark.parametrize("subtotal,semantics", [("5.00", "informational"), ("4.50", "adjustment")])
def test_item_level_savings_line_is_not_subtracted_twice(subtotal, semantics):
    r = parse(layout(HEAD + [[(0, "BREAD"), (330, "3.00")], [(20, "YOU SAVED"), (330, "0.50")],
                             [(0, "MILK"), (330, "2.00")], [(40, "SUBTOTAL"), (330, subtotal)],
                             [(40, "TOTAL"), (330, subtotal)]]))
    bread = r["items"][0]
    assert bread["line_total"]["value"] == 3.0  # the savings line is never the price
    (d,) = bread["discounts"]
    assert (d["semantics"], d["decided_by"]) == (semantics, "arithmetic") and "flexible" not in d
    assert check(r, "items_sum")["status"] == "consistent"


# --- 2. store identification -----------------------------------------------------------------------------------------

def test_store_name_skips_address_phone_and_transaction_lines():
    r = parse(layout([[(60, "4410 W MAPLE RD")], [(60, "RIVERTON, OH 44120")], [(60, "(555) 010-2299")],
                      [(60, "ST# 88 OP# 12 REG 3 TR 4471")], [(80, "NORTHFIELD FOODS #88")],
                      [(0, "NORTHFIELD EGGS"), (330, "2.99")], [(0, "RICE"), (330, "1.01")],
                      [(40, "TOTAL"), (330, "4.00")], [(40, "Visit northfield.com")]]))
    st = r["metadata"]["store_name"]
    assert (st["text"], st["value"], st["store_number"]) == ("NORTHFIELD FOODS #88", "NORTHFIELD FOODS", "88")
    why = {c["text"]: c.get("excluded") for c in st["candidates"]}
    assert why["4410 W MAPLE RD"] == "street address"
    assert why["(555) 010-2299"] == "phone number or postcode"
    assert why["ST# 88 OP# 12 REG 3 TR 4471"] == "transaction identifiers"
    assert any("recurs" in e for e in st["evidence"])


def test_large_logo_text_agreeing_with_a_header_line_is_evidence():
    r = parse(layout([[(60, "Brightway")], [(60, "BRIGHTWAY MARKET")], [(60, "17 HILL ST")],
                      [(0, "OATS"), (330, "2.00")], [(40, "TOTAL"), (330, "2.00")]], heights={0: 60}))
    st = r["metadata"]["store_name"]
    assert st["value"].upper().startswith("BRIGHTWAY") and st["confidence"] == "high"
    assert "larger print than the receipt text" in st["evidence"]
    assert any(e.startswith("another header line reads the same name") for e in st["evidence"])


def test_company_suffix_rule_still_wins_and_brackets_are_kept():
    r = parse(layout([[(60, "TAN HARDWARE TRADING")], [(60, "GOLDLEAF SUPPLY SDN BHD (123456-X)")],
                      [(0, "GLUE"), (330, "2.00")], [(40, "TOTAL"), (330, "2.00")]]))
    st = r["metadata"]["store_name"]
    assert st["value"] == "GOLDLEAF SUPPLY SDN BHD (123456-X)" and st["evidence"] == ["company suffix"]


def test_header_store_name_from_synthetic_head_unchanged():
    r = parse(layout(HEAD + [[(0, "RICE"), (330, "2.50")], [(40, "TOTAL"), (330, "2.50")]]))
    assert r["metadata"]["store_name"]["text"] == "PANTRY PLUS"
    assert {c["text"]: c.get("excluded") for c in r["metadata"]["store_name"]["candidates"]}["48 OAK AVE"] == "street address"


# --- 3. package size, purchase quantity, inventory quantity ----------------------------------------------------------

@pytest.mark.parametrize("desc,value,unit,status", [
    ("FRUIT PUNCH 64OZ", 64, "oz", "observed"), ("RICE 2 LB", 2, "lb", "observed"),
    ("FRUIT PUNCH 640Z", 64, "oz", "corrected"),  # 'O' read as '0'
    ("FRUIT PUNCH 6402", 64, "oz", "candidate"),  # 'OZ' read as '02': a candidate, the number is kept as alternative
    ("FLOUR 5 1B", 5, "lb", "corrected"), ("EGGS LARGE DZ", None, "dozen", "unit_only")])
def test_package_size_readings_are_labelled(desc, value, unit, status):
    p, _ = package_size(desc)
    assert (p["value"], p["unit"], p["status"]) == (value, unit, status)
    assert (p["provenance"] == "observed") == (status in ("observed", "unit_only"))
    if status == "candidate":
        assert p["alternatives"] and p["corrections"]


def test_implausible_package_size_is_rejected_and_unit_kept():
    p, rejected = package_size("WHOLE MILK 18 GAL")  # a misread '1%' before GAL
    assert (p["value"], p["unit"], p["status"]) == (None, "gallon", "unit_only")
    assert rejected == [{"text": "18 GAL", "reason": "18 gallon is not a plausible package size"}]


def test_size_digits_inside_a_name_are_not_a_size():
    p, _ = package_size("COLA 6402 ZERO")  # '...02' only at the end of the description
    assert p is None


def test_description_keeps_size_text_that_the_name_trims():
    r = parse(layout(HEAD + [[(0, "FRUIT PUNCH 6402"), (330, "3.49")], [(40, "TOTAL"), (330, "3.49")]]))
    (it,) = r["items"]
    assert it["name_raw"] == "FRUIT PUNCH" and it["description_raw"] == "FRUIT PUNCH 6402"
    assert it["text_raw"] == "FRUIT PUNCH 6402 3.49"
    assert (it["package_size"]["value"], it["package_size"]["status"]) == (64, "candidate")
    inv = it["inventory_quantity"]
    assert (inv["value"], inv["assumed"], inv["basis"]) == (1, True, "assumed_one_package")
    assert inv["package_size"]["value"] == 64
    assert not it["quantity"]["observed"]


def test_purchased_weight_package_size_and_inventory_are_distinct():
    r = parse(layout(HEAD + [[(0, "CARROTS 2 LB BAG"), (330, "1.98")], [(20, "1.32 lb @ 1.50 /lb")],
                             [(40, "TOTAL"), (330, "1.98")]]))
    (it,) = r["items"]
    assert (it["quantity"]["value"], it["quantity"]["unit"]) == (1.32, "lb")  # what was bought
    assert (it["package_size"]["value"], it["package_size"]["unit"]) == (2, "lb")  # what the name says
    assert it["inventory_quantity"] == {"value": 1.32, "unit": "lb", "assumed": False, "basis": "purchased_weight"}


# --- 4. name evidence and review flags --------------------------------------------------------------------------------

def test_confident_misread_near_a_vocabulary_word_is_sent_to_review():
    r = parse(layout(HEAD + [[(0, "PLUM TOMATDES", 0.95), (330, "1.80")], [(40, "TOTAL"), (330, "1.80")]]))
    (it,) = r["items"]
    assert "name_possible_misread" in it["review_reasons"] and it["confidence"]["name"] == "low"
    (m,) = it["name_evidence"]["possible_misreads"]
    assert (m["word"], m["suggestion"], m["source"]) == ("TOMATDES", "TOMATOES", "vocabulary")
    assert it["name_raw"] == "PLUM TOMATDES"  # never rewritten: normalization is downstream


def test_two_spellings_on_one_receipt_flag_both_lines():
    r = parse(layout(HEAD + [[(0, "GOLDEN CRUNCH OATS"), (330, "3.00")], [(0, "GOLOEN CRUNCH BARS"), (330, "2.00")],
                             [(40, "TOTAL"), (330, "5.00")]]))
    for it, other in zip(r["items"], ("GOLOEN", "GOLDEN")):
        assert "name_possible_misread" in it["review_reasons"]
        assert it["name_evidence"]["possible_misreads"][0]["suggestion"] == other


def test_low_box_score_is_not_a_review_when_every_word_is_corroborated():
    r = parse(layout(HEAD + [[(0, "CHEESE SHREDDED", 0.33), (330, "4.00", 0.9)], [(40, "TOTAL"), (330, "4.00")]]))
    (it,) = r["items"]
    assert it["name_evidence"]["corroborated"] and it["confidence"]["name"] == "high"
    assert "name_low_ocr_confidence" not in it["review_reasons"]
    assert it["name_evidence"]["ocr_confidence"] == pytest.approx(0.33)  # the raw score is still reported


def test_low_box_score_stays_a_review_when_a_number_in_the_box_is_unexplained():
    r = parse(layout(HEAD + [[(0, "MILK 18 GAL", 0.33), (330, "3.00", 0.9)], [(40, "TOTAL"), (330, "3.00")]]))
    (it,) = r["items"]
    assert "name_low_ocr_confidence" in it["review_reasons"]
    assert it["package_size_rejected"][0]["text"] == "18 GAL"


@pytest.mark.parametrize("name", ["CHEESY PUFFS", "GREEN APPLES", "SNACK BAR", "LIME SODA"])
def test_real_words_are_not_misreads(name):
    r = parse(layout(HEAD + [[(0, name), (330, "2.00")], [(40, "TOTAL"), (330, "2.00")]]))
    assert "name_possible_misread" not in r["items"][0]["review_reasons"]


def test_digit_inside_a_word_is_a_misread_but_codes_and_sizes_are_not():
    ev = name_evidence([("CHEE5E", "p1"), ("12X30CM", "p1"), ("P/968BK-2", "p1")], 0.9, "CHEE5E 12X30CM P/968BK-2",
                       receipt_words(["CHEE5E 12X30CM P/968BK-2"]))
    assert [m["word"] for m in ev["possible_misreads"]] == ["CHEE5E"]


def test_name_evidence_keeps_raw_text_detection_ids_and_box_score():
    ev = name_evidence([("KALE", "p3"), ("BUNCH", "p3")], 0.61, "KALE BUNCH 2.00", receipt_words(["KALE BUNCH 2.00"]))
    assert ev["ocr_confidence"] == 0.61
    assert [(w["text"], w["detection_id"], w["evidence"]) for w in ev["words"]] == [("KALE", "p3", "none"),
                                                                                     ("BUNCH", "p3", "vocabulary")]
