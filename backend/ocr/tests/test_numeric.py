"""Phase 10: context-aware numbers (parsing/numeric.py), receipt arithmetic (parsing/consistency.py), weighed
purchases and field/receipt-level review flags in the contextual parser.

All receipts here are invented. They are rebuilt with ocr.rows.reconstruct and parsed, as in the real pipeline.
"""

import copy

import pytest

from ocr import rows as R
from ocr.parsing import parse
from ocr.parsing.numeric import (amount_readings, digit_variants, parse_weight_line, prefix_evidence,
                                 weight_readings)

H, PITCH, CW = 20, 30, 11


def _box(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def layout(lines, conf=0.9):
    dets = []
    for k, words in enumerate(lines):
        for w in words:
            x, t, c = (w + (conf,))[:3]
            y = 100 + k * PITCH
            dets.append({"index": len(dets), "polygon": _box(100 + x, y, 100 + x + max(12, CW * len(t)), y + H),
                         "text": t, "confidence": c})
    return R.reconstruct({"image": {"id": "synthetic"}, "detections": dets})


def row(*texts):
    return {"detections": [{"id": f"p{i}", "text": t} for i, t in enumerate(texts)]}


def item(r, name):
    return next(it for it in r["items"] if it["name_raw"] == name)


def values(r):
    return [it["line_total"]["value"] for it in r["items"]]


def kinds(rd):
    return [(x.value, x.kind) for x in rd]


# --- readings -------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text", ["5.99", "6.49", "8.00", "9.99", "0.59", "24.10", "1.35"])
def test_no_prefix_alternative_without_an_integer_part_left(text):
    # '5.99' cannot be '$.99': stripping must leave a well-formed amount; '24.20' does not start with a look-alike
    assert [x.kind for x in amount_readings(text, "decimal")] == ["as_read"]


@pytest.mark.parametrize("text,phase9,alt", [("51.45", 51.45, 1.45), ("61.75", 61.75, 1.75), ("82.25", 82.25, 2.25),
                                             ("95.60", 95.6, 5.6), ("59.99", 59.99, 9.99), ("813.49", 813.49, 13.49)])
def test_prefix_is_an_alternative_never_the_default(text, phase9, alt):
    rd = amount_readings(text, "decimal")
    assert rd[0].value == phase9 and rd[0].kind == "as_read" and rd[0].ops == ()
    assert any(x.value == alt and x.kind == "currency_prefix" and x.ops[0].startswith("currency_prefix") for x in rd)


def test_readings_record_every_operation():
    assert kinds(amount_readings("56. 40", "decimal")) == [(56.4, "as_read"), (6.4, "currency_prefix")]
    assert amount_readings("56. 40", "decimal")[0].ops == ("separator spacing",)
    r = amount_readings("835 10", "decimal")
    assert (r[0].value, r[0].ops) == (835.1, ("separator inferred",)) and r[1].value == 35.1
    assert amount_readings("$12.g9", "decimal")[0].value == 12.99
    assert "lookalike g->9" in amount_readings("$12.g9", "decimal")[0].ops
    s = amount_readings("S0 , 79", "decimal")  # Phase 9 already read a leading S as '$'; now it is recorded
    assert (s[0].value, s[0].ops[0]) == (0.79, "currency_prefix S->$") and s[1].value == 50.79


def test_literal_currency_and_signs():
    assert kinds(amount_readings("$2.99", "decimal")) == [(2.99, "as_read")]
    assert kinds(amount_readings("-15.00", "decimal")) == [(-15.0, "as_read")]
    assert kinds(amount_readings("15.00-", "decimal")) == [(-15.0, "as_read")]
    assert amount_readings("12.000", "grouped")[0].value == 12000
    assert [x.kind for x in amount_readings("52.000", "grouped")] == ["as_read"]  # no prefix rule for IDR


def test_digit_variants_are_single_substitutions():
    from ocr.parsing.numeric import Reading
    v = {x.value for x in digit_variants(Reading(2.80, "2.80"))}
    assert 2.6 in v and 2.3 in v and 2.8 not in v
    assert all(x.kind == "digit" for x in digit_variants(Reading(2.80, "2.80")))


def test_prefix_evidence_binomial():
    ordinary = ["1.76", "6.74", "24.97", "12.97", "46.44", "3.46", "49.90", "49.90", "0.00"]
    assert prefix_evidence(ordinary, "decimal")["p_value"] > 0.05
    misread = ["52.60", "51.45", "60.79", "61.75", "53.10", "54.25", "95.60", "531.40", "516.40", "840.00"]
    ev = prefix_evidence(misread, "decimal")
    assert ev["lookalike_leading"] == 10 and ev["p_value"] < 1e-4
    assert prefix_evidence(["$1.00", "$2.00"], "decimal")["literal_currency"] == 2


# --- weight lines ---------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text,w,price", [
    ("0.650kg NET @ $4.00/kg", 0.65, "$4.00"),
    ("0 .650k9 NET 0 94.00/k9", 0.65, "94.00"),       # OCR: spaced point, k9, '@' as 0, '$' as 9
    ("1,250k9 WFT 0 53.20/k4", 1.25, "53.20"),        # decimal comma, NET as WFT, kg as k4
    ("0.41 lb @ 1.99 /lb", 0.41, "1.99"),
    ("1.08 lb @ 1 lb /0.49", 1.08, "0.49"),
    ("2.5 1b @ 3.49/1b", 2.5, "3.49"),
])
def test_weight_line_variants(text, w, price):
    wl = parse_weight_line(row(text))
    assert wl is not None and wl["weight"].value == w and wl["price_text"] == price


def test_weight_line_split_over_detections_keeps_provenance():
    wl = parse_weight_line(row("0 .910kg  NET", "86. 50/k9"))
    assert wl["weight"].value == 0.91 and wl["price_text"] == "86. 50" and wl["price_det"] == "p1"
    assert wl["detection_ids"] == ["p0", "p1"] and wl["net_ocr"]


@pytest.mark.parametrize("text", ["BANANAS 4011 1.29", "2 @ 0.49", "CHEESE 10 OZ 3.99", "TOTAL 24.20",
                                  "5000kg @ 1.00/kg"])  # the last: implausible purchased weight
def test_not_weight_lines(text):
    assert parse_weight_line(row(text)) is None


def test_weight_readings_plausibility():
    assert weight_readings("1,250", "kg")[0].value == 1.25
    assert weight_readings("1250", "kg") == []


# --- whole receipts: legitimate prices starting with 5, 6, 8, 9 ---------------------------------------------------

def test_real_prices_starting_with_5_6_8_9_are_not_stripped():
    r = parse(layout([[(0, "BREAD"), (330, "5.99")], [(0, "MILK"), (330, "6.49")], [(0, "EGGS"), (330, "8.99")],
                      [(0, "CHEESE"), (330, "9.49")], [(0, "SALMON"), (330, "59.99")], [(0, "BEEF"), (330, "89.50")],
                      [(40, "SUBTOTAL"), (330, "180.45")], [(40, "TOTAL"), (330, "180.45")]]))
    assert values(r) == [5.99, 6.49, 8.99, 9.49, 59.99, 89.5]
    assert r["consistency"]["currency_prefix"]["decision"] in ("as_read", "not_applicable")
    assert all(it["line_total"]["provenance"] == "observed" for it in r["items"])
    assert all(it["confidence"]["price"] == "verified" for it in r["items"])  # the subtotal confirms them
    assert not r["review_required"]


def test_all_amounts_starting_with_lookalikes_but_arithmetic_says_as_read():
    # every amount happens to start with 5/6/8/9: the receipt arithmetic, not the digit statistics, decides
    r = parse(layout([[(0, "SALMON"), (330, "50.00")], [(0, "WINE"), (330, "9.00")], [(40, "TOTAL"), (330, "59.00")],
                      [(40, "CASH"), (330, "60.00")], [(40, "CHANGE"), (330, "1.00")]]))
    assert values(r) == [50.0, 9.0]
    assert r["metadata"]["total"]["value"] == 59.0 and r["metadata"]["payment"]["value"] == 60.0
    assert r["consistency"]["currency_prefix"]["decision"] == "as_read"


def test_dollar_misread_as_digit_is_corrected_with_evidence():
    # invented produce receipt printed with '$' that OCR reads as 5, 6, 8 or 9
    r = parse(layout([[(0, "CARROTS"), (330, "51.20")], [(0, "ONIONS"), (330, "62.40")], [(0, "APPLES"), (330, "93.10")],
                      [(0, "PEARS"), (330, "54.50")], [(40, "SUBTOTAL"), (330, "511.20")], [(40, "TOTAL"), (330, "811.20")],
                      [(40, "CASH"), (330, "520.00")], [(40, "CHANGE"), (330, "68.80")]]))
    assert values(r) == [1.2, 2.4, 3.1, 4.5]
    assert r["consistency"]["currency_prefix"]["decision"] == "currency_prefix"
    lt = r["items"][0]["line_total"]
    assert lt["text"] == "51.20" and lt["provenance"] == "corrected" and lt["corrections"] == ["currency_prefix 5->$"]
    assert {"value": 51.2, "ops": [], "rejected_because": lt["alternatives"][0]["rejected_because"]} in lt["alternatives"]
    assert "items_sum" in lt["verified_by"] and not r["items"][0]["review_required"]
    m = r["metadata"]
    assert (m["subtotal"]["value"], m["total"]["value"], m["payment"]["value"], m["change"]["value"]) == (11.2, 11.2, 20.0, 8.8)
    assert all(c["status"] == "consistent" for c in r["consistency"]["checks"])
    assert not r["review_required"]


def test_real_leading_digit_kept_on_a_prefix_receipt():
    # '$59.99' printed with a '$' that OCR read as '5': 559.99 -> 59.99, the 5 of the price survives
    r = parse(layout([[(0, "JACKET"), (330, "559.99")], [(0, "SOCKS"), (330, "58.00")], [(0, "HAT"), (330, "615.00")],
                      [(40, "TOTAL"), (330, "582.99")], [(40, "CASH"), (330, "8100.00")], [(40, "CHANGE"), (330, "517.01")]]))
    assert values(r) == [59.99, 8.0, 15.0]
    assert r["metadata"]["total"]["value"] == 82.99 and not r["review_required"]


# --- weighed purchases ---------------------------------------------------------------------------------------------

def produce_receipt(weight_line_text="0.650kg NET @ $4.00/kg", zucchini="$2.60"):
    return layout([[(0, "ZUCCHINI"), (330, zucchini)], [(20, weight_line_text)],
                   [(0, "BANANAS"), (330, "$1.20")], [(20, "0.500kg NET @ $2.40/kg")],
                   [(0, "BREAD"), (330, "$2.50")],
                   [(40, "SUBTOTAL"), (330, "$6.30")], [(40, "TOTAL"), (330, "$6.30")]])


def test_weight_line_below_its_product_is_attached_not_an_item():
    r = parse(produce_receipt())
    assert [it["name_raw"] for it in r["items"]] == ["ZUCCHINI", "BANANAS", "BREAD"]
    z = item(r, "ZUCCHINI")
    q = z["quantity"]
    assert (q["observed"], q["value"], q["unit"], q["kind"], q["pattern"]) == (True, 0.65, "kg", "weight", "weight")
    assert q["net_indicator"] == "NET" and z["inventory_quantity"] == {"value": 0.65, "unit": "kg", "assumed": False, "basis": "purchased_weight"}
    assert (z["unit_price"]["value"], z["unit_price"]["per"]) == (4.0, "kg")
    assert z["confidence"]["quantity"] == "verified" and "quantity_x_unit_price" in z["line_total"]["verified_by"]
    assert z["package_size"] is None  # a purchased weight is not a package size
    assert not r["unassigned_rows"] and not r["review_required"]


def test_corrupted_weight_line_still_attached():
    r = parse(produce_receipt("0 .650k9 NiT 0 94.00/k9"))
    z = item(r, "ZUCCHINI")
    assert z["quantity"]["value"] == 0.65 and z["quantity"]["corrections"] == ["unit k9->kg"]
    assert z["unit_price"]["value"] == 4.0  # 94.00 x 0.650 cannot be 2.60; 4.00 can
    assert z["unit_price"]["corrections"] == ["currency_prefix 9->$"] and z["unit_price"]["verified_by"]
    assert len(r["items"]) == 3


def test_us_style_weight_line_with_its_own_total():
    r = parse(layout([[(0, "APPLES GALA")], [(20, "1.20 lb @ 0.99 /lb"), (330, "1.19")], [(0, "MILK"), (330, "3.49")],
                      [(40, "TOTAL"), (330, "4.68")]]))
    a = item(r, "APPLES GALA")
    assert (a["quantity"]["value"], a["unit_price"]["value"], a["line_total"]["value"]) == (1.2, 0.99, 1.19)
    assert a["confidence"]["quantity"] == "verified" and len(r["items"]) == 2


def test_weight_line_above_its_product_found_by_arithmetic():
    r = parse(layout([[(0, "MILK"), (330, "3.49")], [(20, "0.50 kg @ 4.00/kg")], [(0, "CHEDDAR"), (330, "2.00")],
                      [(40, "TOTAL"), (330, "5.49")]]))
    assert item(r, "CHEDDAR")["quantity"]["value"] == 0.5  # 0.50 x 4.00 explains CHEDDAR's 2.00, not MILK's 3.49
    assert not item(r, "MILK")["quantity"]["observed"]


def test_purchased_weight_and_package_size_are_separate():
    r = parse(layout([[(0, "GROUND BEEF 2 LB"), (330, "9.96")], [(20, "2.04 lb @ 4.88 /lb")], [(40, "TOTAL"), (330, "9.96")]]))
    b = r["items"][0]
    assert b["package_size"]["text"] == "2 LB" and (b["quantity"]["value"], b["quantity"]["unit"]) == (2.04, "lb")


# --- constraint-based repair and review ----------------------------------------------------------------------------

def test_one_digit_repair_needs_two_relations():
    # OCR read 2.60 as 2.80; weight x price (2.60) AND the subtotal (6.30) both say 2.60
    r = parse(produce_receipt(zucchini="$2.80"))
    z = item(r, "ZUCCHINI")
    assert z["line_total"]["value"] == 2.6 and z["line_total"]["corrections"] == ["digit 8->6"]
    assert z["line_total"]["alternatives"][0]["value"] == 2.8  # the OCR reading stays visible
    assert "price_corrected_by_arithmetic" in z["review_reasons"] and z["review_required"]


def test_one_relation_is_not_enough_to_change_a_digit():
    r = parse(layout([[(0, "ZUCCHINI"), (330, "$2.80")], [(20, "0.650kg NET @ $4.00/kg")], [(0, "BREAD"), (330, "$2.50")]]))
    z = item(r, "ZUCCHINI")
    assert z["line_total"]["value"] == 2.8  # kept as read: no subtotal to corroborate 2.60
    assert z["line_total"]["status"] == "ambiguous" and "price_ambiguous" in z["review_reasons"]
    assert "quantity_price_total_mismatch" in z["review_reasons"]
    assert any("2.6" in e for e in z["line_total"]["evidence"])


def test_inconsistent_receipt_is_flagged_without_inventing_items():
    r = parse(layout([[(0, "MILK"), (330, "3.49")], [(0, "BREAD"), (330, "2.50")], [(40, "SUBTOTAL"), (330, "9.99")],
                      [(40, "TOTAL"), (330, "9.99")]]))
    assert values(r) == [3.49, 2.5] and len(r["items"]) == 2  # nothing added to make it balance
    assert r["review_required"] and "items_sum_inconsistent" in r["review_reasons"]
    for it in r["items"]:
        assert "receipt_totals_inconsistent" in it["flags"] and it["confidence"]["price"] == "unconfirmed"
    assert any("add up" in w for w in r["warnings"])


def test_mismatch_localized_to_one_item():
    # the receipt adds up without the 4.00 line: that line, and only that line, is asked about
    r = parse(layout([[(0, "MILK"), (330, "3.49")], [(0, "CANDLE"), (330, "4.00")], [(0, "BREAD"), (330, "2.50")],
                      [(40, "SUBTOTAL"), (330, "5.99")], [(40, "TOTAL"), (330, "5.99")]]))
    assert "explains_receipt_mismatch" in item(r, "CANDLE")["review_reasons"]
    assert "explains_receipt_mismatch" not in item(r, "MILK")["review_reasons"]


def test_loyalty_and_payment_relations():
    r = parse(layout([[(0, "MILK"), (330, "3.49")], [(0, "BREAD"), (330, "2.51")], [(40, "SUBTOTAL"), (330, "6.00")],
                      [(40, "LOYALTY"), (330, "-1.00")], [(40, "TOTAL"), (330, "5.00")], [(40, "CASH"), (330, "10.00")],
                      [(40, "CHANGE"), (330, "5.00")]]))
    st = {c["check"]: c["status"] for c in r["consistency"]["checks"]}
    assert st == {"items_sum": "consistent", "subtotal_adjustments_total": "consistent", "payment_minus_change": "consistent"}
    assert r["consistency"]["adjustments"][0]["value"] == -1.0 and not r["review_required"]


def test_generic_description_stays_unidentified():
    r = parse(layout([[(0, "SPECIAL"), (330, "0.99")], [(0, "BANANAS"), (330, "1.01")], [(40, "TOTAL"), (330, "2.00")]]))
    s = item(r, "SPECIAL")
    assert s["status"] == "item"  # it is a purchase ...
    assert s["confidence"]["product"] == "generic" and s["food"]["class"] == "unknown"  # ... of an unknown product
    assert "generic_description" in s["review_reasons"]
    assert item(r, "BANANAS")["confidence"]["product"] == "named"


def test_field_level_confidence_is_separate():
    r = parse(layout([[(0, "M1LK", 0.2), (330, "3.49", 0.95)], [(40, "TOTAL"), (330, "3.49")]]))
    it = r["items"][0]
    assert it["confidence"]["name"] == "low" and it["confidence"]["price"] == "verified"
    assert "name_low_ocr_confidence" in it["review_reasons"] and "price_low_ocr_confidence" not in it["review_reasons"]
    assert set(it["confidence"]) == {"purchase_line", "product", "name", "quantity", "price"}


def test_layout_untouched_and_ocr_text_preserved():
    lo = produce_receipt("0 .650k9 NiT 0 94.00/k9")
    before = copy.deepcopy(lo)
    r = parse(lo)
    assert lo == before
    z = item(r, "ZUCCHINI")
    assert z["unit_price"]["text"] == "94.00" and z["quantity"]["text"] == "0 .650k9 NiT 0 94.00/k9"
    assert z["unit_price"]["detection_id"] in z["source"]["detection_ids"]


# --- reproducible Phase 9 bugs fixed in Phase 10 -------------------------------------------------------------------

def test_leading_minus_is_an_amount():
    from ocr.parsing.tokens import Token, classify
    t = classify(Token("-15.00", "p0", 0), "decimal")
    assert (t.kind, t.value) == ("MONEY", -15.0)


def test_short_keywords_need_same_length_fuzzy_match():
    from ocr.parsing.parser import EXCLUDE_GROUPS, keyword_hits
    assert keyword_hits(["GROUND", "BEEF"], EXCLUDE_GROUPS) == {}          # not 'ROUND' (a rounding charge)
    assert keyword_hits(["T0TAL"], EXCLUDE_GROUPS) == {"total": ["TOTAL"]}  # substitutions still match
    assert "subtotal" in keyword_hits(["SUBTOTL"], EXCLUDE_GROUPS)          # long keywords: a dropped letter too


def test_printed_plural_is_not_a_misread_letter():
    from ocr.parsing.parser import _kw_word
    assert _kw_word("Item(s)") == "ITEMS" and _kw_word("Tota|") == "TOTAL"


# --- the currency sign printed on some lines only -----------------------------------------------------------------

def test_dollar_only_on_summary_lines():
    # items printed without '$' (some legitimately start with 5, 8, 9); totals printed with '$', read as 8/5
    r = parse(layout([[(0, "MILK"), (330, "5.99")], [(0, "BREAD"), (330, "2.49")], [(0, "EGGS"), (330, "8.20")],
                      [(0, "TEA"), (330, "9.00")], [(40, "TOTAL"), (330, "825.68")], [(40, "CASH"), (330, "830.00")],
                      [(40, "CHANGE"), (330, "54.32")]]))
    assert values(r) == [5.99, 2.49, 8.2, 9.0]  # item prices untouched
    m = r["metadata"]
    assert (m["total"]["value"], m["payment"]["value"], m["change"]["value"]) == (25.68, 30.0, 4.32)
    dec = r["consistency"]["currency_prefix"]["by_section_decision"]
    assert dec["summary"] == "currency_prefix" and dec["items"] != "currency_prefix"
    assert all(c["status"] == "consistent" for c in r["consistency"]["checks"])


def test_leading_s_is_not_ambiguous():
    r = parse(layout([[(0, "TEA"), (330, "S3.30")], [(0, "RICE"), (330, "S1.60")], [(40, "TOTAL"), (330, "$4.90")]]))
    assert values(r) == [3.3, 1.6]
    assert all(it["line_total"]["status"] == "accepted" for it in r["items"]) and not r["review_required"]
