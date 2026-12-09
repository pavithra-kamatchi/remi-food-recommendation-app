# Numeric reliability and weighed purchases (Phase 10)

> Later changes (discount semantics, store name, package size, name evidence) and the second manual receipt
> are in [handoff.md](handoff.md). Strings quoted below are invented examples of the same form as the OCR
> errors observed; the manual receipts' own text is not reproduced.

**Problem.** In a manual scanner test, a grocery receipt photographed by the team (`receipt1`) came out badly:

- every `$` became a digit (`$2.45` read as `52.45`);
- `kg` became `k9`;
- weight lines became fake products;
- weights and unit prices were lost;
- wrong prices were accepted without review.

**What changed.** The parser now does four things:

- It reads numbers in context, using alternative readings of each amount with recorded provenance
  (`parsing/numeric.py`).
- It recognises weighed-purchase lines even when OCR corrupts them, and attaches each one to its product.
- It uses the receipt's own arithmetic as evidence (`parsing/consistency.py`).
- It reports review needs per field and per receipt.

EasyOCR, the two-pass stage and row reconstruction are unchanged.

| Same cached OCR, same rows | Phase 9 parser | Phase 10 parser |
| --- | --- | --- |
| receipt1: items found (precision / recall) | 15 (80% / 100%) | **12 (100% / 100%)** |
| receipt1: false products made from weight lines | 3 | **0** |
| receipt1: line totals / weights / unit prices correct | 2/12 / 0/7 / 0/7 | **12/12 / 7/7 / 7/7** |
| receipt1: numeric corrections right / wrong | 0 / 0 | 18 / 0 |
| CORD, UniqueData: detection, quantity, unit price, line total | (Phase 9 values) | **identical; no annotated value regressed** |
| Receipt total correct (annotated), UniqueData / receipt1 | 4/9 / 0/1 | **5/9 / 1/1** (CORD 11/15, SROIE 9/15 unchanged) |
| Wrong or missing prices flagged (item or receipt level), CORD + UniqueData | 40/47 | **47/47** |
| Correct prices flagged anyway (review burden), CORD / UniqueData | 42.6% / 44.8% | 25.5% / 53.4% |

**Facts about this run.**

- Run on 2026-12-09, on CPU.
- **Inputs:**
  - the 40 development receipts, using the selected pipeline's cached predictions: 0 predictions run,
    80 reused;
  - `receipt1`, using the prediction cached by `python -m ocr.scan`. No OCR was re-run.
- **Held-out data:** the held-out test receipts were not read.
- **Comparison point:** the Phase 9 parser is a frozen copy in `experiments/legacy/phase9_parsing/`.
- **Ground truth for receipt1:**
  - It is a hand transcription in `annotations/manual_dev/receipt1.json`, which Git ignores and which is
    outside the dataprep splits. Every OCR detection is mapped to its correct text.
  - It is a **development example**. The rules in this phase were written while looking at it, so its
    numbers show that the design works on it. They do not show generalisation.
- **Second receipt:** not in the repository during this phase. It was added afterwards and is evaluated in
  [handoff.md](handoff.md). The evaluation picks up any transcription added to `annotations/manual_dev/` that
  has a cached scan.

Command: `python -m ocr.experiments numeric`, run from `backend/` with `PYTHONPATH=.`. It writes
`ocr/results/detection_experiments/numeric-dev/`, which Git ignores.

## 1. Diagnosis: where each error comes from (Part 1)

**Clean-text experiment.**

- **Method:**
  1. Take receipt1's cached prediction.
  2. Replace each detection's text with its correct transcription, keeping every box.
  3. Rebuild the rows, then parse with the Phase 9 parser.
- **Rows:** they are identical with OCR text and with clean text (30 rows, same membership and order).
  Row reconstruction caused none of the failures.
- **Parser on clean text:** even with perfect text, the Phase 9 parser found the 12 products but attached
  **none** of the 7 weight lines. Weights and unit prices were lost, and 7 rows were left unassigned.

That leaves this split of causes:

| Symptom on receipt1 | Origin | Evidence |
| --- | --- | --- |
| `$` read as a digit (`$2.45` → `52.45`) | **EasyOCR** | 24 of 26 printed `$` were read as 5 (12×), 8 (5×), 6 (3×), 9 (2×) or S (2×). Only 2 were read as `$` |
| Weight units corrupted (`kg` → `k9`, `k4`) | **EasyOCR** | 10 of the 14 `kg` on the weight lines |
| `@` read as `0`, or dropped; `NET` read as `NiT`, `WFT`, `MET` | **EasyOCR** | `@` read as 0 on 4 lines, dropped on 3; NET misread on 3 of 7 lines |
| Spaces in numbers, decimal commas (`53. 17`, `1,204`, `819 40`) | **EasyOCR** | 15 amounts and weights |
| One wrong digit (a 6 read as 8) | **EasyOCR** | 1 amount; `g` for 9 in one more |
| Product-name typos (a letter inserted or replaced) | **EasyOCR** | 6 of 12 names exact; not addressed in this phase |
| Weight lines not attached; lost weights and unit prices | **Parsing** | Fails on clean text too. Phase 9 needed `@` right after the unit, did not split `0.512kg`, and only attached a quantity line whose own arithmetic matched |
| Weight lines became products (`0.615k9 NiT`, `1.050kg MET`) | **Parsing**, triggered by OCR | Words such as `NiT` and `MET` made the line look named |
| `$`-digit prices accepted with no review; receipt arithmetic only a warning | **Parsing** | Phase 9 had no alternative readings and did not use arithmetic for confidence |
| Spatial row grouping | **Not a cause** | Identical rows with clean text |

**Bugs from earlier phases.** Inspecting the failures exposed four reproducible bugs, fixed here:

1. An amount with a leading minus (`-5.00`) was not read as a number. Only `5.00-` was handled.
2. One-edit fuzzy keyword matching turned `GROUND` (as in GROUND BEEF) into `ROUND`, a rounding-charge
   keyword, and dropped the product. A letter may now be inserted or dropped only in keywords of 7+
   letters. Substitutions are still allowed (`T0TAL`).
3. A printed plural such as `Item(s)` was mangled by the `)`→`l` look-alike map. Phase 9 had depended on
   the bug in item 2 to recognise it.
4. A unit price that sits inside the quantity token (`2x4000`) never reached the arithmetic check.

## 2. Context-aware numeric interpretation (Part 2)

`numeric.amount_readings(text, style)` lists the plausible readings of one printed amount. Each reading
records the operations (`ops`) that turn the OCR text into it. **Reading 0 is always the Phase 9 reading.**

| Operation | Example | When it is offered |
| --- | --- | --- |
| `currency_prefix c->$` | `52.45` → 2.45; `819 40` → 19.40 | First character is 5, 6, 8, 9 or S (the misreadings seen), **and** what remains is still a well-formed amount with an integer part. `5.99` never becomes `.99`. Decimal-style receipts only |
| `lookalike` | `$12.g9` → 12.99; `2.O9` → 2.09 | Letters inside a number (the Phase 9 rules), plus `g`/`q` → 9 after the separator |
| `separator` | `53. 17`, `819 40`, `1,204kg` | Spaces around a separator (recorded, not counted as a correction), a lost decimal point, a decimal comma in a weight |
| `unit` | `k9`, `k4` → kg; `1b`, `Ib` → lb; `0z` → oz | Only in the weight-line pattern |
| `digit` | `3.81` → 3.61 (8→6) | Single substitutions between confusable shapes. **Never used alone** (section 4) |

**When the prefix reading is used.** Whether a receipt prints a currency sign that the OCR turns into a
digit is decided **per receipt section**, never amount by amount and never by default. The two sections
are the item lines (line totals and unit prices) and the summary lines (subtotal, total, payment, change,
adjustments). They are decided separately because stores often print `$` only on the totals. On
uniquedata-01, only the summary amounts were misread (a `$` read as `8`). Two kinds of evidence are
combined:

1. **Digit statistics.** Among a section's amounts, count those that start with a `$` look-alike and would
   still be amounts without it. Then compute the binomial tail probability of that count under p0 = 0.30.
   A section with few amounts may use the receipt-wide probability instead, if that is stronger. The
   reverse never happens.
   - p0 is a generous bound on how many real prices start with 5, 6, 8 or 9. Benford's law gives 0.24.
   - On receipt1, 21 of 22 amounts qualify, so p = 1.6e-10.
   - On the UniqueData receipts, p ≥ 0.05.
2. **Arithmetic.** Count the satisfied relations (section 4) under each of the four combinations: each
   section read as printed or without the prefix. On receipt1 that is 6 for both as printed, 8 for both
   without the prefix.

The decision rule:

- **Choosing a combination.** Take the combination that satisfies the most relations. On a tie, prefer
  the combination that agrees with strong digit statistics (p < 0.001), then the one with fewer changes.
- **Keeping a section's prefix reading.** A section keeps the prefix reading only if, compared with the
  same combination with that section read as printed, one of these holds:
  - p < 0.001 and it satisfies at least as many relations;
  - p < 0.05 and it satisfies more;
  - it satisfies at least 2 more relations, whatever p is.
- **Undecided.** A section is undecided if p < 0.05 and the prefix reading changes nothing. Its amounts
  whose value depends on the reading are then `ambiguous`, and the receipt is flagged
  (`ambiguous_amounts`). A leading `S` reads the same either way, so it is never ambiguous.
- **Otherwise** the section is read as printed.

After that decision, an item's own arithmetic can still choose between its readings, if exactly that
choice makes the item consistent.

**Provenance.** Every price field keeps:

- the OCR `text` and its `detection_id`;
- `provenance` (`observed` or `corrected`) and the list of `corrections`;
- `verified_by`: the relations that confirm it;
- `alternatives`, each with its `ops` and the reason it was rejected;
- `status` (`accepted` or `ambiguous`).

The original OCR text is never overwritten.

**On the dev set:**

- CORD (grouped IDR amounts) gets no prefix alternatives.
- Three receipts switch a section to the prefix reading. All three agree with the annotated totals:
  - **uniquedata-01 (summary):** Phase 9 read the total, payment and change each with an extra leading
    digit. Read without it, the total matches the annotated total.
  - **sroie-0058 (items):** Phase 9 read both item prices with an extra leading 5. Read without it, they add
    up to the annotated total.
    - Its summary section stays undecided: the change line could be read either way, and no payment line
      is printed. So it is `ambiguous`, and the receipt is flagged.
  - **sroie-0295 (summary):** Phase 9 read payment and change with an extra leading digit. Read without it,
    payment minus change equals the annotated total.
- Every other dev receipt is read as printed.

## 3. Weighed purchases (Part 3)

`numeric.parse_weight_line(row)` recognises a line of the form:

```
weight unit [net indicator] [@] price / unit [line total]
```

| Part | What is accepted |
| --- | --- |
| Weight | `0.512`, OCR variants `0 .512` and `1,204`. Look-alike letters are allowed. The weight must be plausible: at most 25 kg, 50 lb, 400 oz or 25 000 g |
| Unit | kg, g, lb or oz, with the OCR forms in section 2 |
| Net indicator | Any 2–4 letter word, e.g. NET. `net_ocr` records whether it is within one edit of NET |
| `@` | `@`, or its misreadings `0`, `O`, `e`; may be absent |
| Price per unit | `price / unit`, or the US form `1 lb /0.49`, with any prefix reading. The per-unit must be the same unit as the weight |
| Line total | Optional, at the end (US layout) |

A matched line becomes a quantity row that consumes the whole row, so it can never become a product.

**Attachment** to the neighbouring product uses evidence in this order:

1. **Arithmetic:** weight × unit price = line total, over all prefix readings, for the item above or the
   product row below.
2. **Layout pattern:** the side on which this receipt's other weight lines verifiably belong. It needs a
   majority of at least 2, and at least twice the other side. Recorded as the flag
   `quantity_attachment_by_layout_pattern`.
3. **Fallback:** the item above, flagged `quantity_attachment_unverified`, which triggers review.

**Weight versus package size.** The purchased weight goes to `quantity`, with `kind: "weight"`, the OCR
`weight_text`, the `net_indicator` and its `corrections`. It also goes to `inventory_quantity`
(`assumed: false`). A package size printed in the name (`GROUND BEEF 2 LB`) stays in `package_size`, and
both can appear on the same item.

## 4. Receipt arithmetic as evidence (Part 4)

`consistency.run_checks` evaluates every relation whose parts were read:

| Relation | Tolerance | Notes |
| --- | --- | --- |
| weight or count × unit price = line total, per item | 0.011 (cents) or 0.5 (IDR) | Printed weights and prices are rounded |
| Σ line totals (+ item discounts) = subtotal, or a printed total | same | Confident items only. Missing or extra items break it, so it never forces anything |
| subtotal + adjustments (+ tax) = total | same | Adjustments are summary amounts that are negative or carry discount words (`COUPON -5.00`), plus charges. Tax may be included in the subtotal or added to it |
| payment − change = total | same | Only when both are printed |

**Constraints on changing values.**

- **Choices between readings:** the relations choose between a field's readings (section 2).
- **One-digit changes:** a single-digit confusion is adopted **only if two independent relations agree on
  the same value**: the item's weight × unit price, and the receipt's items-to-subtotal sum. Such a value
  is always marked `price_corrected_by_arithmetic` and needs review.
  - On receipt1 this repairs one line total whose 6 was read as 8. Both the item's weight × unit price and
    the printed subtotal require the repaired value.
  - When only one relation suggests a change, the value is kept as read and marked `ambiguous`, and the
    suggestion is written into `evidence`.
- **Missing information:** nothing is invented. A missing item or amount stays missing.

**Locating a mismatch.** When the items do not add up, the parser looks for one or two items that alone
would explain the gap: the gap equals the item's price (an extra line), or the difference between its
readings. Those items get `explains_receipt_mismatch`.

## 5. Uncertainty (Part 5)

Each item now has field-level confidence:

| `confidence` key | Values | Meaning |
| --- | --- | --- |
| `purchase_line` | high, medium, low | Is this row a purchased product? (status and evidence score) |
| `product` | named, generic, unreadable | Do we know what was bought? `SPECIAL`, `MISC`, `ITEM` … are **generic**. The line is a purchase but the product stays unidentified, food status `unknown`, and review is required |
| `name` | high, medium, low | OCR confidence of the name's detections |
| `quantity` | verified, observed, weak, assumed | `verified` means quantity × unit price = total. `assumed` means nothing was printed |
| `price` | verified, observed, corrected, unconfirmed, ambiguous, missing | `verified` means confirmed by a relation. `unconfirmed` means the receipt does not add up and nothing confirms this price |

Review reasons are now specific to the field. The new or renamed reasons:

- `name_low_ocr_confidence` and `price_low_ocr_confidence`: the price one only fires when the price is
  unverified.
- `price_ambiguous`, `price_corrected_unverified`, `price_corrected_by_arithmetic`.
- `quantity_price_total_mismatch`, `generic_description`, `explains_receipt_mismatch`.

A correction that the receipt confirms (for example by the subtotal) no longer needs review.

**Receipt level.** These keys are added to the result:

- `review_required`, `review_reasons`;
- `consistency`: the currency-prefix evidence and decision, every check, the adjustments, and the
  localised suspects.

A receipt needs review when any of these holds:

- a receipt relation fails (`items_sum_inconsistent`, `subtotal_adjustments_total_inconsistent`,
  `payment_minus_change_inconsistent`);
- an amount stays ambiguous (`ambiguous_amounts`);
- most of its items need review;
- no items are found.

When the items do not add up, every unconfirmed price carries the flag `receipt_totals_inconsistent` and
the confidence `unconfirmed`.

**Why the per-item flag was narrowed.** The first version also required review on every such item.
Measured on the dev set, that version flagged 86% of the correct UniqueData prices for review. On those
receipts the gap usually comes from items the OCR missed or a misread total, not from the item itself. The
final design puts that signal on the receipt, and on the item only when the gap points at that item.

## 6. Evaluation (Part 6)

**Method.**

- **Parsers and inputs:** the Phase 9 and Phase 10 parsers each read the same reconstructed rows.
- **CORD and UniqueData** use the Phase 9 measures (`docs/parsing.md`, section 4).
- **receipt1** has a complete transcription:
  - items are matched one to one by shared OCR detections (Hungarian assignment);
  - fields are purchased weight (±0.0005 kg), unit price and line total.

New measures:

| Measure | Definition |
| --- | --- |
| Numeric corrections right / wrong | Matched fields whose value differs from the OCR text, scored against the annotation |
| Continuation false items | Unmatched outputs whose first row is a weight or quantity line. For receipt1, from the transcription's row roles |
| Uncertainty coverage | Share of wrong or missing prices whose item is flagged, or whose item or receipt is flagged; share of false items flagged; share of correct prices flagged anyway (review burden) |

### CORD (15 receipts, 54 items) and UniqueData (10 receipts, 118 items)

All detection and field measures are **identical** to Phase 9:

| Measure | CORD | UniqueData |
| --- | --- | --- |
| Item F1 | 97.2% | 86.1% |
| Quantity | 26/54 | — |
| Unit price | 8/12 | — |
| Line total | 47/54 | — |
| Derived line total | — | 58/111 |
| Derived quantity | — | 6/10 |

**The regression check found no annotated value that Phase 9 had right and Phase 10 gets wrong.** What
changed is the review signal:

| Measure | CORD Phase 9 → 10 | UniqueData Phase 9 → 10 |
| --- | --- | --- |
| Wrong or missing price: item flagged | 6/6 → 6/6 | 34/41 → 37/41 |
| Wrong or missing price: item or receipt flagged | 6/6 → 6/6 | 34/41 → **41/41** |
| False items flagged (uncertain or review) | 2/2 → 2/2 | 18/21 → 19/21 |
| Correct price flagged anyway | 20/47 (42.6%) → **12/47 (25.5%)** | 26/58 (44.8%) → 31/58 (53.4%) |
| Receipts flagged for review (receipt level) | 0/15 → 8/15 | 0/10 → 8/10 |
| Receipt total correct (annotated) | 11/15 → 11/15 | 4/9 → **5/9** |
| Numeric corrections right / wrong | 14/0 → 15/0 | 8/5 → 8/5 |
| Parse latency, mean / max (ms) | 2.7 / 6.0 → 3.0 / 6.7 | 12.2 / 18.6 → 12.7 / 19.3 |

Notes on these changes:

- **Fewer CORD flags.** 10 correct CORD prices are no longer flagged. 9 of them had OCR letter
  corrections that the subtotal now confirms; 1 was a low-confidence flag. 2 others are newly flagged as
  explaining a receipt mismatch.
- **More UniqueData flags.** The extra flags are a different signal: 6 newly flagged correct items come
  from `name_low_ocr_confidence`, i.e. the *name* is uncertain, not the price. One other item is no longer
  flagged.
- **UniqueData's 5 wrong corrections** are unchanged from Phase 9. All are inferred decimal points on the
  two receipts whose rows are shifted, and all 5 are flagged for review.
- **Receipts flagged for review.** Most of the receipts flagged for review really do not add up, for
  three kinds of reason:
  - **missed item lines:** uniquedata-03 misses 9 of its 28 items; uniquedata-01 misses 1 and has items
    without a readable price;
  - **rows shifted against their prices:** uniquedata-09, where all 31 items are found but many prices
    belong to the neighbouring row;
  - **a misread summary amount:** cord-0025's subtotal is read with its leading digit lost, far below the
    annotated value.

### SROIE (15 receipts, no item annotations)

- **Items:** 58 emitted by both parsers.
- **Review:** 29 items need review (was 27). 8 receipts are flagged.
- **Totals:** 9/15 annotated totals correct, the same as Phase 9.
- **Prefix decisions:** both prefix-reading receipts are correct (section 2).
- **Latency:** 9.9 / 19.1 → 10.1 / 19.3 ms (mean / max).

### receipt1 (12 items, complete transcription)

| Measure | Phase 9 | Phase 10 |
| --- | --- | --- |
| Items emitted (confident + uncertain) | 15 (13 + 2) | 12 (12 + 0) |
| Precision / recall / F1 | 80.0% / 100% / 88.9% | **100% / 100% / 100%** |
| False products from continuation rows | 3 | **0** |
| Purchased weight correct | 0/7 | **7/7** |
| Unit price correct | 0/7 | **7/7** |
| Line total correct | 2/12 | **12/12** |
| Numeric corrections right / wrong | 0 / 0 | **18 / 0** |
| Wrong or missing prices flagged | 1/10 | (none wrong) |
| Correct prices flagged anyway | 0/2 | 4/12 |
| Receipt total correct | 0/1 (prefix digit kept) | **1/1** |
| Receipt-level checks | (warnings only) | items sum, discount → total and cash − change all consistent |
| Parse latency | 7.3 ms | 13.4 ms |

**Correction types on receipt1.**

- 17 currency-prefix corrections, all confirmed by a relation.
- One digit correction (8→6), confirmed by two relations and flagged for review.
- One `g` → 9.

**Review flags on receipt1.**

- **The 4 flagged items:** the three generic lines (`SPECIAL`-type descriptions: the product is unknown) and one
  weighed vegetable (its price came from arithmetic, and its name was read with low OCR confidence).
- **Receipt level:** the receipt itself does not need review.

**Food status.** receipt1's transcription labels 9 items as food. Phase 10 classes all 9 as food, against
5 food and 4 unknown in Phase 9. This is a 9-item sample from one receipt, and the gain comes from weight
units (selling by kg is food evidence), not from better name matching.

## 7. Tests and command line

- **New tests:** `tests/test_numeric.py` has 52 tests on invented receipts. They cover:
  - prefix alternatives, and their absence for `5.99`-style prices;
  - **real prices starting with 5, 6, 8 or 9 kept as read**, including a receipt where every amount starts
    with one, and a real leading 5 kept on a prefix receipt (`559.99` → 59.99);
  - weight-line variants and OCR corruptions;
  - attachment above or below a product, the US layout, weight versus package size;
  - the two-relation rule for digit changes, the one-relation refusal, inconsistent receipts (no invented
    items), localisation;
  - loyalty and payment relations;
  - generic descriptions, field-level confidence, provenance and an unmodified layout;
  - the four inherited bugs;
  - `$` printed only on the summary lines.
- **Changed tests:** two Phase 9 tests changed because the review-reason names changed, and one fixture
  was made arithmetically consistent.
- **Full suite:** **307 passed**.

The `python -m ocr.scan` report now also prints:

- the receipt arithmetic;
- the currency-sign decision;
- whether the receipt needs review;
- every number read differently from the OCR text, with the original text, the operations and the
  relations that confirm it.

## 8. Limitations

- **One manual receipt.** The phase was developed against receipt1, and its 100% figures are
  development results. The second manual receipt was not available then (see handoff.md). Patterns not seen here (a different
  currency sign, `$` misread as other characters, per-100 g prices) are not covered.
- **Prefix rule scope.** The prefix rule applies to decimal-style receipts only. A misread `Rp` or `RM`
  is not handled. Sections are only "items" and "summary"; a store that prints `$` on some item lines but
  not others is decided by the majority of that section.
- **One-digit repair needs a printed subtotal or total.** Without one, a wrong digit is flagged
  (`price_ambiguous`), not repaired.
- **More receipts flagged.** Receipt-level review now fires on 8/15 CORD and 8/10 UniqueData receipts,
  mostly because the OCR misses item lines or misreads totals. This is honest, but frequent. Better OCR
  recall would lower it.
- **Names and dates.** Product-name OCR errors (an inserted or replaced letter) are untouched, since name
  correction and normalisation belong to the NLP component. The receipt1 date is not extracted, because the
  OCR inserts a `*` inside it.
- **No food accuracy.** Food classification is still the Phase 9 stand-in. No food accuracy is claimed
  beyond the 9-item note above.
