"""Semantic receipt parsing (ocr/parsing), the parser evaluation helpers (ocr/experiments/parse_eval.py) and the
scan report (ocr/scan.py).

Synthetic receipts only: each test prints a few rows of words at known positions, rebuilds the physical rows with
ocr.rows.reconstruct (as the real pipeline does) and parses them. No OCR is run and no dataset file is read.
"""

import copy
import json
import random

import pytest

from ocr import rows as R
from ocr.parsing import SCHEMA, parse, parse_baseline
from ocr.parsing import food as F
from ocr.parsing.tokens import number_style, within_one_edit

H, PITCH, CW = 20, 30, 11  # text height, row pitch, character width (px)


def _box(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def layout(lines, conf=0.9):
    """lines: rows of (x, text) or (x, text, confidence). Words are boxes CW px per character."""
    dets = []
    for k, words in enumerate(lines):
        for w in words:
            x, t, c = (w + (conf,))[:3]
            y = 100 + k * PITCH
            dets.append({"index": len(dets), "polygon": _box(100 + x, y, 100 + x + max(12, CW * len(t)), y + H),
                         "text": t, "confidence": c})
    return R.reconstruct({"image": {"id": "synthetic"}, "detections": dets})


HEAD = [[(100, "FRESHMART")], [(60, "123 MAIN ST")], [(60, "05/12/24 10:31")]]
TAIL = [[(40, "SUBTOTAL"), (330, "9.00")], [(40, "TAX"), (330, "0.50")], [(40, "TOTAL"), (330, "9.50")],
        [(40, "CASH"), (330, "10.00")], [(40, "CHANGE"), (330, "0.50")]]


def receipt(*item_rows):
    return layout(HEAD + list(item_rows) + TAIL)


def items(result, status=None):
    return [it for it in result["items"] if status is None or it["status"] == status]


def names(result):
    return [it["name_raw"] for it in result["items"]]


# --- ordinary items, codes and prices ------------------------------------------------------------------------------

def test_ordinary_items_codes_and_prices():
    r = parse(receipt([(0, "BANANAS"), (170, "000000004011"), (330, "1.29")],
                      [(0, "PAPER TOWELS"), (170, "003700012345"), (330, "7.71")]))
    assert r["schema"] == SCHEMA and r["algorithm"] == "contextual" and r["number_style"] == "decimal"
    a, b = r["items"]
    assert (a["name_raw"], a["code"]["text"], a["line_total"]["value"]) == ("BANANAS", "000000004011", 1.29)
    assert (b["name_raw"], b["code"]["text"], b["line_total"]["value"]) == ("PAPER TOWELS", "003700012345", 7.71)
    for it in (a, b):
        assert it["status"] == "item" and not it["review_required"]
        assert it["unit_price"] is None  # no unit price printed: not copied from the line total
        assert it["score"] >= 3.5 and it["features"]["has_code"] and it["features"]["has_total"]


def test_code_is_never_the_quantity_or_price():
    r = parse(receipt([(0, "OAT CEREAL"), (170, "001234567890"), (330, "1.76"), (390, "F")]))
    it = r["items"][0]
    assert it["name_raw"] == "OAT CEREAL" and it["code"]["text"] == "001234567890"
    assert it["line_total"]["value"] == 1.76 and not it["quantity"]["observed"]
    assert it["tax_flag"] == "F"  # the flag printed after the price


# --- quantities ----------------------------------------------------------------------------------------------------

def test_quantity_at_unit_price_on_the_row_above():
    r = parse(receipt([(0, "2 @ 0.49")], [(0, "LIMES"), (330, "0.98")]))
    (it,) = r["items"]
    q = it["quantity"]
    assert it["name_raw"] == "LIMES"
    assert q["observed"] and q["value"] == 2 and q["unit"] == "each" and q["pattern"] == "at"
    assert it["unit_price"]["value"] == 0.49 and it["line_total"]["value"] == 0.98
    assert {k: it["inventory_quantity"][k] for k in ("value", "unit", "assumed", "basis")} == {"value": 2, "unit": "each", "assumed": False, "basis": "purchased_count"}
    assert len(it["source"]["row_ids"]) == 2
    assert names(r) == ["LIMES"]  # the store name and street above the date are not items


def test_quantity_times_unit_price_on_the_same_row():
    r = parse(receipt([(0, "MILK"), (150, "2 X 3.50"), (330, "7.00")]))
    it = r["items"][0]
    assert it["name_raw"] == "MILK"
    assert (it["quantity"]["value"], it["unit_price"]["value"], it["line_total"]["value"]) == (2, 3.5, 7.0)


def test_leading_count_restaurant_style():
    r = parse(layout([[(0, "2 x"), (60, "NASI GORENG"), (330, "50.000")], [(0, "ES TEH"), (330, "8.000")],
                      [(40, "TOTAL"), (330, "58.000")]]))
    assert r["number_style"] == "grouped"
    a, b = r["items"]
    assert a["name_raw"] == "NASI GORENG" and a["quantity"]["value"] == 2 and a["line_total"]["value"] == 50000
    assert b["name_raw"] == "ES TEH" and not b["quantity"]["observed"] and b["line_total"]["value"] == 8000
    assert r["metadata"]["total"]["value"] == 58000
    assert not any("add up" in w for w in r["warnings"])  # 50.000 + 8.000 = 58.000


def test_trailing_count_x2():
    r = parse(receipt([(0, "ICED TEA"), (200, "x2"), (330, "5.00")]))
    it = r["items"][0]
    assert it["quantity"]["value"] == 2 and it["line_total"]["value"] == 5.0 and it["name_raw"] == "ICED TEA"


def test_missing_quantity_is_not_silently_one():
    it = parse(receipt([(0, "BREAD"), (330, "2.50")]))["items"][0]
    assert it["quantity"]["observed"] is False and it["quantity"]["value"] is None
    assert {k: it["inventory_quantity"][k] for k in ("value", "unit", "assumed", "basis")} == {"value": 1, "unit": "each", "assumed": True, "basis": "assumed_one_package"}
    assert any("assumption" in w for w in it["warnings"])


def test_dimension_is_not_a_quantity():
    it = parse(receipt([(0, "TRAY"), (80, "15X20"), (170, "004400012345"), (330, "12.97")]))["items"][0]
    assert not it["quantity"]["observed"]
    assert "15X20" in it["name_raw"] and it["line_total"]["value"] == 12.97


# --- package sizes and weights -------------------------------------------------------------------------------------

def test_package_size_is_separate_from_quantity():
    r = parse(receipt([(0, "CHEERIOS 10 OZ"), (330, "3.99")], [(0, "EGGS 12CT"), (330, "2.49")],
                      [(0, "BEEF 2 LB"), (330, "8.99")]))
    sizes = [(it["package_size"] or {}).get("text") for it in r["items"]]
    assert sizes == ["10 OZ", "12CT", "2 LB"]
    assert all(not it["quantity"]["observed"] for it in r["items"])
    assert r["items"][0]["package_size"]["value"] == 10 and r["items"][0]["package_size"]["unit"].lower() == "oz"
    assert r["items"][2]["name_raw"] == "BEEF 2 LB"  # the size stays part of the printed name


def test_weight_based_purchase():
    r = parse(receipt([(0, "APPLES GALA")], [(0, "0.41 lb @ 1.99 /lb"), (330, "0.82")]))
    (it,) = r["items"]
    assert it["name_raw"] == "APPLES GALA"
    assert it["quantity"]["observed"] and it["quantity"]["pattern"] == "weight"
    assert (it["quantity"]["value"], it["quantity"]["unit"]) == (0.41, "lb")
    assert it["inventory_quantity"] == {"value": 0.41, "unit": "lb", "assumed": False, "basis": "purchased_weight"}
    assert it["unit_price"]["value"] == 1.99 and it["line_total"]["value"] == 0.82
    assert it["food"]["class"] == "food"


def test_weight_with_at_sign_read_as_zero():
    it = parse(receipt([(0, "ONIONS")], [(0, "1.20 lb 0 0.99 /lb"), (330, "1.19")]))["items"][0]
    assert it["quantity"]["value"] == 1.2 and it["quantity"]["unit"] == "lb" and it["line_total"]["value"] == 1.19


# --- multiline descriptions and discounts --------------------------------------------------------------------------

def test_multiline_description():
    r = parse(receipt([(0, "ORGANIC WHOLE"), (330, "4.99")], [(0, "MILK VITAMIN D")], [(0, "BREAD"), (330, "2.50")]))
    assert names(r) == ["ORGANIC WHOLE MILK VITAMIN D", "BREAD"]
    assert len(r["items"][0]["source"]["row_ids"]) == 2


def test_name_printed_above_its_price():
    r = parse(receipt([(0, "CHICKEN THIGHS")], [(330, "6.49")], [(0, "RICE"), (330, "1.99")]))
    assert [(it["name_raw"], it["line_total"]["value"]) for it in r["items"]] == [("CHICKEN THIGHS", 6.49),
                                                                                  ("RICE", 1.99)]


def test_discount_attaches_to_previous_item_and_is_not_its_price():
    r = parse(receipt([(0, "COFFEE BEANS"), (330, "9.99")], [(0, "COUPON SAVINGS"), (330, "1.00-")]))
    (it,) = r["items"]
    assert it["line_total"]["value"] == 9.99
    assert [d["value"] for d in it["discounts"]] == [-1.0]
    assert "COUPON" in it["discounts"][0]["text"]


# --- food classification -------------------------------------------------------------------------------------------

def test_food_and_non_food_are_separate_from_item_detection():
    r = parse(receipt([(0, "BANANAS"), (330, "1.29")], [(0, "PAPER TOWELS"), (330, "7.71")],
                      [(0, "ZQX 4471"), (330, "3.00")]))
    assert [it["status"] for it in r["items"]] == ["item", "item", "item"]  # all three are purchases
    assert [it["food"]["class"] for it in r["items"]] == ["food", "non_food", "unknown"]
    assert any("food status unknown" in w for w in r["items"][2]["warnings"])


def test_food_classifier():
    assert F.classify("BANANAS")["class"] == "food"
    assert F.classify("PAPER TOWELS")["class"] == "non_food"
    assert F.classify("XYZ 123")["class"] == "unknown"
    assert F.classify("BANANNAS")["class"] == "food"  # one OCR edit on a long word
    assert F.classify("ZZZ", weight_unit="lb")["class"] == "food"  # sold by weight
    assert F.classify("SHIRO")["class"] != "non_food"  # short words are not fuzzily matched ('SHIRT')
    assert F.classify("")["class"] == "unknown"


# --- metadata ------------------------------------------------------------------------------------------------------

def test_receipt_metadata():
    r = parse(receipt([(0, "BREAD"), (330, "9.00")]))
    m = r["metadata"]
    assert m["store_name"]["text"] == "FRESHMART"
    assert (m["date"]["text"], m["time"]["text"]) == ("05/12/24", "10:31")
    assert (m["subtotal"]["value"], m["tax"]["value"], m["total"]["value"]) == (9.0, 0.5, 9.5)
    assert (m["payment"]["value"], m["change"]["value"]) == (10.0, 0.5)
    assert names(r) == ["BREAD"]  # none of the summary lines is an item
    assert not any("add up" in w for w in r["warnings"])


def test_summary_lines_are_never_items():
    r = parse(layout([[(0, "MILK"), (330, "3.00")], [(40, "SUB TOTAL"), (330, "3.00")],
                      [(40, "SALES TAX 8%"), (330, "0.24")], [(40, "BALANCE DUE"), (330, "3.24")],
                      [(40, "VISA"), (330, "3.24")], [(40, "ITEMS SOLD 1")]]))
    assert names(r) == ["MILK"]
    assert r["metadata"]["tax"]["value"] == 0.24


def test_items_sold_mismatch_is_warned():
    r = parse(layout([[(0, "MILK"), (330, "3.00")], [(40, "TOTAL"), (330, "5.00")]]))
    assert any("add up" in w for w in r["warnings"])


# --- OCR errors, damaged and empty receipts ------------------------------------------------------------------------

def test_ocr_character_errors_in_prices_and_keywords():
    r = parse(receipt([(0, "YOGURT"), (330, "2.O9")], [(0, "CHEESE"), (330, "4.l9")]))
    a, b = r["items"]
    assert (a["line_total"]["value"], b["line_total"]["value"]) == (2.09, 4.19)
    assert a["line_total"]["ocr_corrected"] and a["line_total"]["provenance"] == "corrected"
    assert "price_corrected_unverified" in a["review_reasons"]  # the printed subtotal (9.00) does not confirm it
    r = parse(layout([[(0, "YOGURT"), (330, "2.09")], [(40, "T0TAL"), (330, "2.09")]]))
    assert names(r) == ["YOGURT"] and r["metadata"]["total"]["value"] == 2.09


def test_lost_decimal_separator_is_inferred_and_flagged():
    it = parse(receipt([(0, "LETTUCE"), (330, "1 99")]))["items"][0]
    assert it["line_total"]["value"] == 1.99 and it["line_total"].get("separator_inferred")


def test_low_confidence_item_needs_review():
    r = parse(layout(HEAD + [[(0, "BREAD"), (330, "2.50")], [(0, "M1LK", 0.1), (330, "3.00", 0.2)],
                             [(40, "TOTAL"), (330, "5.50")]]))  # consistent totals: only confidence differs
    bad = r["items"][1]
    assert "name_low_ocr_confidence" in bad["review_reasons"] and bad["review_required"]
    assert bad["ocr_confidence"]["min"] <= 0.2
    assert not r["items"][0]["review_required"]


def test_damaged_prices_keep_uncertain_candidates():
    r = parse(layout([[(0, "FRESHMART")], [(0, "05/12/24")], [(0, "BANANAS")], [(0, "BREAD")],
                      [(40, "TOTAL")]]))
    assert set(names(r)) >= {"BANANAS", "BREAD"}
    assert all(it["status"] == "uncertain" and it["review_required"] for it in r["items"])
    assert any("uncertain" in w for w in r["warnings"])


def test_zero_price_is_uncertain():
    it = parse(receipt([(0, "CAT TOY"), (330, "0.00")], [(0, "BREAD"), (330, "2.50")]))["items"][0]
    assert it["status"] == "uncertain" and "zero_price" in it["review_reasons"]


def test_empty_receipt():
    for fn in (parse, parse_baseline):
        r = fn(layout([]))
        assert r["items"] == [] and r["num_items"] == 0 and r["warnings"]


def test_receipt_without_items():
    r = parse(layout([[(0, "THANK YOU")], [(0, "PLEASE COME AGAIN")]]))
    assert r["items"] == [] and "no purchased items found" in r["warnings"]


def test_random_noise_never_crashes():
    rng = random.Random(0)
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.,@/-$%#:xX "
    for _ in range(60):
        lines = [[(rng.randint(0, 300), "".join(rng.choice(alphabet) for _ in range(rng.randint(1, 12))).strip() or "A",
                   rng.random())
                  for _ in range(rng.randint(1, 4))] for _ in range(rng.randint(0, 15))]
        lo = layout(lines)
        for fn in (parse, parse_baseline):
            r = fn(lo)
            json.dumps(r)  # serialisable
            for it in r["items"]:
                assert it["status"] in ("item", "uncertain")
                assert it["inventory_quantity"]["assumed"] == (not it["quantity"]["observed"])


# --- provenance and invariants -------------------------------------------------------------------------------------

def test_provenance_and_layout_untouched():
    lo = receipt([(0, "2 @ 0.49")], [(0, "LIMES"), (330, "0.98")], [(0, "BREAD"), (330, "2.50")])
    before = copy.deepcopy(lo)
    r = parse(lo)
    assert lo == before  # the parser does not modify its input
    det_ids = {d["id"] for row in lo["rows"] for d in row["detections"]}
    row_ids = {row["row_id"] for row in lo["rows"]}
    assert {row["row_id"] for row in r["rows"]} == row_ids  # every row gets a role
    for it in r["items"]:
        assert set(it["source"]["row_ids"]) <= row_ids and set(it["source"]["detection_ids"]) <= det_ids
        assert it["line_total"]["detection_id"] in it["source"]["detection_ids"]
        assert set(it["quantity"].get("detection_ids") or []) <= set(it["source"]["detection_ids"])
        assert 0 <= it["ocr_confidence"]["min"] <= it["ocr_confidence"]["mean"] <= 1
    item_rows = [row for row in r["rows"] if row["item_id"]]
    assert {row["item_id"] for row in item_rows} == {it["item_id"] for it in r["items"]}


def test_parser_ignores_annotations():
    lo = receipt([(0, "BREAD"), (330, "2.50")])
    lo2 = copy.deepcopy(lo)
    lo2["annotations"] = {"items": [{"name_raw": "SOMETHING ELSE"}]}
    for row in lo2["rows"]:
        for d in row["detections"]:
            d["gt"] = "leak"
    strip = lambda r: {k: v for k, v in r.items() if k != "seconds"}  # noqa: E731
    assert strip(parse(lo)) == strip(parse(lo2))


def test_result_counts_are_consistent():
    r = parse(receipt([(0, "BREAD"), (330, "2.50")], [(0, "M1LK", 0.1), (330, "3.00", 0.2)]))
    assert r["num_items"] == len(r["items"])
    assert r["num_uncertain"] == len(items(r, "uncertain"))
    assert r["num_review"] == sum(it["review_required"] for it in r["items"])


# --- baseline ------------------------------------------------------------------------------------------------------

def test_baseline_keyword_and_price_rules():
    r = parse_baseline(receipt([(0, "BANANAS"), (330, "1.29")], [(0, "PAPER TOWELS"), (330, "7.71")]))
    assert r["algorithm"] == "baseline_rules"
    assert names(r) == ["BANANAS", "PAPER TOWELS"]
    assert all(it["status"] == "item" for it in r["items"])


def test_baseline_has_no_row_context():
    # the price row below the name and the quantity row above it are not combined by the baseline
    r = parse_baseline(receipt([(0, "2 @ 0.49")], [(0, "LIMES"), (330, "0.98")], [(0, "ORGANIC WHOLE"), (330, "4.99")],
                               [(0, "MILK VITAMIN D")]))
    assert names(r) == ["LIMES", "ORGANIC WHOLE"]
    assert not r["items"][0]["quantity"]["observed"]


# --- tokens --------------------------------------------------------------------------------------------------------

def test_number_style():
    assert number_style(["1.99", "TOTAL", "12.50"]) == "decimal"
    assert number_style(["12.000", "TOTAL", "58.000", "6.500"]) == "grouped"


def test_within_one_edit_matches_levenshtein():
    def lev(a, b):
        prev = list(range(len(b) + 1))
        for i, ca in enumerate(a, 1):
            cur = [i]
            for j, cb in enumerate(b, 1):
                cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
            prev = cur
        return prev[-1]
    rng = random.Random(1)
    for _ in range(3000):
        a = "".join(rng.choice("ABC") for _ in range(rng.randint(0, 6)))
        b = "".join(rng.choice("ABC") for _ in range(rng.randint(0, 6)))
        assert within_one_edit(a, b) == (lev(a, b) <= 1), (a, b)


# --- evaluation helpers --------------------------------------------------------------------------------------------

def test_parse_eval_ground_truth_helpers():
    from ocr.experiments import parse_eval as P
    assert P.gt_amount("24.000") == 24000 and P.gt_amount("$8.20") == 8.2 and P.gt_amount("2.00-") == -2
    assert P.gt_amount("1,234.56") == 1234.56 and P.gt_amount(None) is None and P.gt_amount("abc") is None
    assert P.gt_quantity("2 x") == 2 and P.gt_quantity("1Prs") == 1 and P.gt_quantity("") is None
    assert P.derived_line_total("LIMES 2 @ 0.49 0.98") == 0.98
    assert P.derived_line_total("BANANAS 0.29/EA") is None  # a unit price, not a line total
    assert P.derived_line_total("COUPON 1.00-") == -1.0
    assert P.derived_quantity("2 @ 0.49") == 2 and P.derived_quantity("0.41 LB @ 1.99") == 0.41
    assert P.derived_quantity("MILK 3.49") is None
    assert P._same(1.0, 1.004, False) and not P._same(1.0, 1.01, False) and P._same(1000, 1000.4, True)


def test_hungarian_is_one_to_one():
    import numpy as np
    from ocr.experiments import parse_eval as P
    pairs = P._hungarian(np.array([[3, 2, 0], [3, 0, 0], [0, 0, 0]], float))
    assert sorted(pairs) == [(0, 1), (1, 0)]  # each prediction and each annotation used once, zero scores dropped
    assert P._hungarian(np.zeros((0, 3))) == []


# --- scan CLI (no OCR) ---------------------------------------------------------------------------------------------

def test_scan_report_and_rows_text():
    from ocr import scan
    lo = receipt([(0, "2 @ 0.49")], [(0, "LIMES"), (330, "0.98")], [(0, "PAPER TOWELS"), (330, "7.71")],
                 [(0, "ZQX 4471", 0.1), (330, "3.00", 0.2)])
    r = parse(lo)
    text = scan.report(r, "receipt.jpg")
    assert "FRESHMART" in text and "LIMES" in text and "PAPER TOWELS" in text
    assert "1 (assumed)" in text and "2 each" in text
    assert "non_food" in text and "low ocr confidence" in text
    rt = scan.rows_text(lo, r)
    assert len(rt.strip().splitlines()) == len(lo["rows"]) and "LIMES" in rt and "item" in rt


def test_scan_report_without_items():
    from ocr import scan
    text = scan.report(parse(layout([])), "x.png")
    assert "(none)" in text and "Warnings" in text


def test_scan_rejects_missing_file(tmp_path, capsys):
    from ocr import scan
    assert scan.main([str(tmp_path / "nope.jpg"), "--out", str(tmp_path)]) == 2
    assert capsys.readouterr().err
