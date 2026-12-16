"""Rows excluded by a structure keyword that is really part of a product name ('PEANUT BUTTER SWC' read as 'SVC',
'TABLE SALT', 'ROUND STEAK'), restored only by the receipt's own arithmetic: the quantity line beside the row, or the
gap between the items and the printed subtotal/total.

Regression: on a slightly rotated photo of an Aldi receipt, OCR read 'SWC' as 'SVC' (a service-charge word), the
peanut butter row was excluded, and its '2 @ 2,75' line was attached to the next item ('Large Eggs 2,64') with a
quantity/price mismatch. Synthetic receipts only: no OCR, no dataset file.
"""

from ocr import rows as R
from ocr.parsing import parse

H, PITCH, CW = 20, 30, 11


def _box(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def layout(lines):
    dets = []
    for k, words in enumerate(lines):
        for x, t in words:
            y = 100 + k * PITCH
            dets.append({"index": len(dets), "polygon": _box(100 + x, y, 100 + x + max(12, CW * len(t)), y + H),
                         "text": t, "confidence": 0.9})
    return R.reconstruct({"image": {"id": "synthetic"}, "detections": dets})


HEAD = [[(120, "ALDI")], [(80, "200 S ORANGE AVENUE")], [(80, "ORLANDO FL 32801")]]


def receipt(item_rows, subtotal):
    tail = [[(0, "SUBTOTAL"), (330, subtotal)], [(0, "TOTAL"), (330, subtotal)], [(0, "DEBIT CARD"), (330, subtotal)]]
    return layout(HEAD + item_rows + tail)


def item(result, word):
    return next((it for it in result["items"] if word in it["name_raw"].upper()), None)


def row_role(result, text):
    return next(r for r in result["rows"] if r["text"].startswith(text))


# --- the regression ------------------------------------------------------------------------------------------------

ALDI_ROWS = [[(0, "PEANUT BUTTER SVC"), (330, "5,50 FA")], [(0, "2 @ 2,75")], [(0, "LARGE EGGS"), (330, "2,64 FA")],
             [(0, "CC FUDGE COOKIES"), (330, "2,29 FA")], [(0, "POPCORN"), (330, "2,99 FA")]]


def test_quantity_line_restores_an_item_whose_name_contains_a_keyword():
    r = parse(receipt(ALDI_ROWS, "13,42"))
    pb = item(r, "PEANUT")
    assert pb is not None, "the peanut butter line must not be dropped"
    assert pb["status"] == "item" and not pb["review_required"]
    assert (pb["quantity"]["value"], pb["unit_price"]["value"], pb["line_total"]["value"]) == (2, 2.75, 5.5)
    assert "restored_by_quantity_arithmetic" in pb["flags"]
    assert row_role(r, "PEANUT BUTTER SVC")["restored_by"] == "quantity_arithmetic"


def test_quantity_is_not_given_to_the_next_item():
    r = parse(receipt(ALDI_ROWS, "13,42"))
    eggs = item(r, "EGGS")
    assert not eggs["quantity"]["observed"] and eggs["line_total"]["value"] == 2.64
    assert "quantity_attachment_unverified" not in eggs["review_reasons"]
    assert "quantity_price_total_mismatch" not in eggs["flags"]
    assert len(r["items"]) == 4 and not r["review_required"]


def test_restore_works_when_the_quantity_line_is_printed_above():
    rows = [[(0, "3 @ 1.10")], [(0, "TABLE SALT"), (330, "3.30")], [(0, "LARGE EGGS"), (330, "2.64")]]
    r = parse(receipt(rows, "5.94"))
    salt = item(r, "SALT")
    assert salt is not None and salt["quantity"]["value"] == 3 and salt["line_total"]["value"] == 3.3


def test_quantity_line_that_does_not_explain_the_row_restores_nothing():
    rows = [[(0, "PEANUT BUTTER SVC"), (330, "5.50")], [(0, "2 @ 9.99")], [(0, "LARGE EGGS"), (330, "2.64")]]
    r = parse(receipt(rows, "99.00"))  # and the items sum cannot vouch for it either
    assert item(r, "PEANUT") is None
    assert row_role(r, "PEANUT BUTTER SVC")["role"] == "excluded"


# --- restored by the items sum -------------------------------------------------------------------------------------

def test_items_sum_restores_a_single_line_item_with_a_keyword_in_its_name():
    rows = [[(0, "LARGE EGGS"), (330, "2.64")], [(0, "ROUND STEAK"), (330, "6.99")], [(0, "POPCORN"), (330, "2.99")]]
    r = parse(receipt(rows, "12.62"))
    steak = item(r, "STEAK")
    assert steak is not None and steak["line_total"]["value"] == 6.99
    assert "restored_by_items_sum" in steak["flags"]
    assert not r["review_required"]


def test_items_sum_needs_an_exact_gap():
    rows = [[(0, "LARGE EGGS"), (330, "2.64")], [(0, "ROUND STEAK"), (330, "6.99")], [(0, "POPCORN"), (330, "2.99")]]
    r = parse(receipt(rows, "12.70"))  # 8 cents off: not explained by the row
    assert item(r, "STEAK") is None


def test_items_sum_never_chooses_between_two_candidates():
    rows = [[(0, "TABLE SALT"), (330, "1.29")], [(0, "LARGE EGGS"), (330, "2.64")], [(0, "ROUND STEAK"), (330, "1.29")]]
    r = parse(receipt(rows, "3.93"))  # either row would close the gap
    assert item(r, "SALT") is None and item(r, "STEAK") is None


# --- what is never restored ----------------------------------------------------------------------------------------

def test_a_real_charge_without_name_words_stays_excluded():
    rows = [[(0, "LARGE EGGS"), (330, "2.64")], [(0, "SERVICE CHARGE"), (330, "1.00")]]
    r = parse(receipt(rows, "3.64"))
    assert item(r, "SERVICE") is None and row_role(r, "SERVICE CHARGE")["role"] == "excluded"


def test_payment_and_summary_words_are_never_overridden():
    rows = [[(0, "LARGE EGGS"), (330, "2.64")], [(0, "GIFT CARD"), (330, "5.00")]]
    r = parse(receipt(rows, "7.64"))  # the gap equals the row, but CARD is a payment word
    assert item(r, "GIFT") is None and row_role(r, "GIFT CARD")["role"] == "excluded"


def test_metadata_with_non_word_evidence_stays_excluded():
    rows = [[(0, "STORE #018 ORANGE"), (330, "5.00")], [(0, "LARGE EGGS"), (330, "2.64")]]
    r = parse(receipt(rows, "7.64"))
    assert item(r, "STORE") is None


def test_restoring_does_not_modify_the_layout_and_is_deterministic():
    lay = receipt(ALDI_ROWS, "13,42")
    import json
    frozen = json.dumps(lay, sort_keys=True, default=str)
    a, b = parse(lay), parse(lay)
    assert json.dumps(lay, sort_keys=True, default=str) == frozen
    strip = lambda r: {k: v for k, v in r.items() if k != "seconds"}  # noqa: E731
    assert json.dumps(strip(a), sort_keys=True, default=str) == json.dumps(strip(b), sort_keys=True, default=str)
