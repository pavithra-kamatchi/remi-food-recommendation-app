# Semantic receipt parsing: rows → purchased items (Phase 9)

> **Handoff update.** Discount semantics, store identification, package sizes and name evidence changed after
> Phase 10; the current output schema and its guarantees are in [handoff.md](handoff.md).

> **Phase 10 update.** The contextual parser now also reads amounts in context, recognises weighed-purchase
> lines, checks the receipt's arithmetic and reports review needs per field and per receipt.
>
> - **What is unchanged:** every Phase 9 detection and accuracy number below.
> - **What changed:** review reasons (e.g. `price_read_with_ocr_correction` became
>   `price_corrected_unverified`) and the output fields; see [numeric.md](numeric.md).
> - **Where the old parser lives:** the Phase 9 parser is kept, frozen, in
>   `experiments/legacy/phase9_parsing/` for comparison.

**Question.** After row reconstruction (Phase 8), a receipt is a list of printed rows in reading order. Which
rows are purchased products, and what can we read off them reliably enough to update a food inventory:
name, code, quantity, package size, unit price, line total? Which products are food?

**Answer: use the contextual, layout-aware parser (`ocr/parsing/parser.py: parse`).** On the 40 development
receipts it finds almost every annotated item. The keyword-and-price baseline misses half to three quarters
of them:

| 40 dev receipts, same OCR output | Rule-based baseline | Contextual |
| --- | --- | --- |
| CORD: item F1 (precision / recall), 54 items | 40.5% (75.0 / 27.8) | **97.2%** (96.4 / 98.1) |
| CORD: name exact / name CER, end to end | 11.1% / 78.5% | **44.4% / 19.4%** |
| CORD: line total correct, end to end | 15/54 | **47/54** |
| CORD: quantity correct, end to end | 0/54 | **26/54** |
| UniqueData: item F1 (precision is a lower bound), 118 items | 64.0% (95.0 / 48.3) | **86.1%** (83.3 / 89.0) |
| UniqueData: confident items only, precision / recall | 95.0% / 48.3% | 94.0% / **66.1%** |
| Parse time per receipt (mean, ms) | 1.2–5.0 | 2.6–14.6 |

Facts about this run:

- Run on 2026-12-09, on CPU.
- **Input:** the selected pipeline's cached predictions. That pipeline is image validation and EXIF
  orientation, then EasyOCR with `min_size=5` and `mag_ratio=1.5`, then merged-column recovery (two-pass
  stage A), then `rows.reconstruct`. No OCR was re-run (0 predictions run, 80 reused).
- **Only the 40 development receipts were used. The test split was not read.**
- **The parsers never read annotations.** The evaluation checks that the layout is unchanged after
  parsing, and a unit test checks that adding annotation fields to the input does not change the output.
- **The parser's rules were developed by inspecting these same 40 receipts,** so the numbers are
  optimistic. The test split is the place to measure generalisation.
- **No food-classification accuracy is reported.** None of the datasets labels items as food or non-food.
- Generated files go to `ocr/results/detection_experiments/parse-full-dev/`, which Git ignores.

Command: `python -m ocr.experiments parse` (from `backend/`, with `PYTHONPATH=.`).

## 1. What receipts look like (Part A)

The patterns below come from reading the reconstructed rows of all 40 dev receipts. UniqueData is licensed
CC BY-NC-ND, so its receipts are described here, not quoted. Examples in quotes are invented or
taken from the CC BY CORD data.

| Element | Representative patterns | Failure cases seen |
| --- | --- | --- |
| Product description | US grocery: an abbreviated upper-case name (`GV`-style store-brand prefixes, truncated words) at the left. CORD (Indonesian restaurants): dish names, sometimes with option sub-lines underneath ("DAK GALBI"-style add-ons). SROIE (Malaysia): long product names, often wrapping | OCR letter errors (`CHIGREN` for CHICKEN); names split across two OCR boxes; a name glued to its code in one box |
| Codes / SKUs / barcodes | US: a 12–13 digit UPC between the name and the price; produce look-up codes (4–5 digits) padded with zeros. SROIE: an article number before or after the name | Code digits read as letters (`O` for 0), so the code is not recognised; a stray comma makes a code look like a number |
| Prices | Right-aligned price column. US: `1.99`; CORD: thousands groups `24.000` (IDR, no decimals) | Lost separator (`1 99`); letters inside amounts (`2.O9`, `4.l9`); a price on the row above or below its name; a dimension like `15X20` in the name |
| Purchased quantity | US: a separate line `2 @ 0.49` above or below the item; CORD: `2 x`, `x2`, `1Prs` before or after the name, or a quantity column; SROIE: a qty / unit price / amount table | The printed `1` is often not read at all; `@` read as `0`; a quantity line attached to the wrong neighbour |
| Package size | Part of the name: `10 OZ`, `2 LB`, `12CT`, `1GAL` | Confusable with the quantity and with codes (`4206203 L`) |
| Weight-based purchase | A second line `0.41 lb @ 1.99 /lb` under the name, total on that line | `@` read as `0`; the `/lb` split into separate boxes |
| Multiline description | Name on two rows, price on the first or the last | Header rows or OCR noise rows (`A4`-style fragments) inside the block |
| Discounts / coupons | A row with a negative amount (`1.00-`) or a savings/coupon keyword under the item it applies to | Without the minus sign, a discount looks like an item |
| Store information | Store name (often a logo the OCR cannot read), address, phone, register / transaction numbers | The store name is missing or garbled; address and date rows look like item names |
| Subtotal / tax / total | Keyword at the left, amount in the price column; Indonesian `PB1` tax, Malaysian GST summary tables after the total; `BAL` for the total at one US chain | OCR keyword errors (`T0TAL`, `Sub Tota|`); a GST table below the total looks like more items; the tax rate `%` mistaken for the amount |
| Payment | Tender lines (cash, card, `TUNAI`, `KEMBALI` = change), card numbers, approval codes | Card-network or bank words (`BCA PAY`) not in the keyword list |
| Non-food products | Household goods, clothing, sports goods, parking tickets, bags | Indistinguishable from food by layout: only the name says what it is |

## 2. Two parsers (Part B)

Both parsers take the same input, `rows.reconstruct(prediction)`, and return the same schema
(`receipt-items/1`, section 3). Both use the same tokeniser and keyword lists. They differ only in how
much context they use.

### 2.1 Shared building blocks

- **Tokens (`parsing/tokens.py`).**
  - Every detection is split into words, amounts, integers, codes, quantity markers (`2X`, `x2`, `@`,
    `3EA`, `1Prs`), units and percentages.
  - The number style is decided once per receipt: decimal (`1.99`) or grouped (`12.000`). This is how
    `24.000` becomes 24000 on an Indonesian receipt and 24.00 nowhere.
- **OCR tolerance, in the contextual parser only.**
  - Inside tokens that are mostly digits, look-alike letters are read as digits (`O/D/U/Q→0`, `I/l/|/!→1`,
    `S→5`, `B→8`, `Z→2`). Such a value is flagged `ocr_corrected`.
  - A lost separator (`1 99` at the end of a row) is inferred and flagged `separator_inferred`.
  - Both flags make the item `review_required`.
- **Keywords (`parsing/lexicon.py`).**
  - The groups are subtotal, total, tax, charges, payment, transaction metadata, discount and column header.
  - The lists are multilingual (English, Indonesian, Malay) and structural: they name receipt sections,
    not products.
  - Matching allows one OCR edit on words of 5+ letters (`T0TAL`, `SUBT0TAL`), and an exact match always
    wins (`CHARGE` is not `CHANGE`).
  - Dates, phone numbers and US ZIP codes mark a row as metadata.
- **Food classifier (`parsing/food.py`). It runs after item detection and never decides whether a row is an
  item.**
  - It reports food or non-food only when the name has evidence for one side and none for the other.
    Otherwise it reports `unknown`.
  - Evidence comes from small food and non-food cue lists, matched with one edit on words of 6+ letters, and
    from selling by weight (lb or kg), which counts as food.
  - It is a stand-in: canonical ingredient normalisation belongs to another team component.

### 2.2 Rule-based baseline (`parse_baseline`)

The baseline looks at one row at a time. A row is an item if it has all of these:

1. a positive amount (read strictly, with no look-alike correction);
2. a word of 3+ letters;
3. no exact structural keyword.

Its name is the words; its line total is the rightmost amount. A quantity is read only from an `N @ price`
or `N X price` on the same row. It has no notion of sections, neighbouring rows or alignment.

### 2.3 Contextual parser (`parse`)

The parser works in five steps.

1. **Read each row.** Each row yields the following:
   - its tokens and structural keyword hits;
   - a quantity pattern, if any (below);
   - the line total: the rightmost amount not used by the quantity pattern;
   - the product code;
   - a tax flag: a short capital letter after the price, e.g. `F`, `N`, `X`;
   - the name: the remaining words. When a code follows the name, the name ends at the code, so a tax flag
     between the code and the price does not leak into it.

   The quantity patterns are tried in order. A quantity is never taken from a code, a package size, a unit
   price or a line total:

   | Pattern | Example | Evidence |
   | --- | --- | --- |
   | weight | `0.41 lb @ 1.99 /lb` (also with `@` read as `0`) | strong |
   | at | `2 @ 0.49`, `3EA @ 0.29/EA` | strong |
   | x | `2 X 3.50`, `1X 12,80`, `x2`; a glued `15X20` only if quantity × price matches the total | strong |
   | column | `price qty total` or `qty price total` where the arithmetic holds | strong |
   | column (name qty total) | `NAME 2 7.00`, with no arithmetic check | weak, flagged |
   | leading | `2 x NASI GORENG`, `1Prs …` | strong |
   | leading (bare count) | `2 NASI …` | weak, flagged |

2. **Give each row a role.** The roles are:
   - excluded: summary, payment or transaction metadata;
   - discount;
   - column header;
   - quantity line: a quantity pattern with no name;
   - item: a name and an amount;
   - name only;
   - amount only;
   - other.

3. **Find the item zone.**
   - **Start:** the first item row, or the first name row whose price or quantity follows within 3 rows
     with no header row (date, address, phone, column header) in between. It moves one row up if that row
     is a quantity line.
   - **End:** the first subtotal or total row that carries an amount. The start must come before the first
     total, which keeps a GST table printed after the total out.
   - Rows above the zone are header, and rows below are summary. Neither can become items.
   - **Damaged receipts:** if no row has both a name and a price, the name rows between the last metadata
     row and the total word are kept as **uncertain** candidates, with a warning.

4. **Assemble items inside the zone.**
   - **Names:** up to 3 name-only rows, plus OCR noise rows, followed by an amount row form one multiline
     item. A price printed *above* its name pairs forward.
   - **Continuations:** a words-only row directly after a complete item continues that item's description
     if it has no code, quantity or number of its own (CORD option sub-lines).
   - **Quantity lines** attach to the neighbouring item whose total they explain (quantity × unit price =
     line total). Otherwise they attach to the item above and are flagged
     `quantity_attachment_unverified`.
   - **Leftovers:** a quantity line with its own total and no name is reported in `unassigned_rows`, not
     turned into an item.
   - **Discounts** attach to the item above as negative amounts. They are never its line total.

5. **Score the evidence.**
   - Each item gets a weighted score (`WEIGHTS`). It becomes `item` if it has a name, a non-zero line total
     and a score of at least **3.5**. Otherwise it is `uncertain`.
   - **Uncertain items are kept and marked for review. Nothing that may be a product is silently dropped.**

   | Feature | Definition | Weight |
   | --- | --- | --- |
   | `has_total` | a line total was found | +2.0 |
   | `has_name` | at least one name word of 3+ letters | +1.5 |
   | `total_aligned` | total's right edge within 2.5 text heights of the receipt's median price column | +1.0 |
   | `has_code` | a product code on the item's rows | +0.5 |
   | `tax_flag` | a tax flag after the price | +0.5 |
   | `qty_consistent` | quantity × unit price equals the line total | +1.0 |
   | `low_confidence` | mean OCR confidence of the item's detections below 0.4 | −1.0 |
   | `row_ambiguity` | Phase 8 flagged a row as competing, tall-box or mixed-height | −0.5 |

**Why these weights.** They were set by reasoning, not fitted, because 40 receipts are too few to fit
weights without overfitting.

- **Threshold.** The threshold equals `has_total` + `has_name`. A row with a readable name and a price is
  an item by default, which is the baseline's rule.
- **Penalties.** A low-confidence or geometrically ambiguous row needs positive layout evidence to stay
  confident: alignment with the price column, a code, a tax flag or consistent arithmetic.
- **Order of the positive weights.**
  - Arithmetic consistency and column alignment are independent of vocabulary and of store, so they weigh
    more.
  - Codes and tax flags are store-specific (common in the US, rare in CORD), so they weigh less. No layout
    can then become necessary for an item.
- **Effect.** The threshold only moves items between "confident" and "uncertain, review". It never
  removes them. The confident-only rows of the results show what a stricter user interface would see.

**Avoiding store-specific rules.**

- No rule names a store.
- Keyword lists describe receipt structure in three languages.
- Quantity patterns cover US, Indonesian and Malaysian conventions.
- The food lists are used only for food status, never for detecting items.

## 3. Output (Part C)

`parse(layout)` returns a new dictionary and never modifies its input:

```
{schema: "receipt-items/1", algorithm: "contextual" | "baseline_rules", image, number_style,
 items: [...], metadata: {store_name, date, time, subtotal, tax, total, payment, change, items_sold},
 rows: [{row_id, role, section: header|items|summary, item_id, keywords}],   # every row, with its role
 unassigned_rows: [{row_id, text, reason}], warnings: [...],
 num_items, num_uncertain, num_review, seconds}
```

Each item has these fields:

| Field | Content |
| --- | --- |
| `name_raw` | Printed name exactly as read, all rows joined. No correction or normalisation |
| `code` | `{text, value, detection_id}`, plus `ocr_corrected` if look-alike letters were read as digits |
| `quantity` | `{observed, value, unit, text, pattern, detection_ids, weak_evidence?}`. **`observed: false` and `value: null` when no quantity is printed** |
| `inventory_quantity` | `{value, unit, assumed}`: the observed quantity, or `1 each` with `assumed: true`. A default is always distinguishable from a reading |
| `package_size` | `{text, value, unit}` from the name (`10 OZ`, `12CT`, `2 LB`), kept separate from the quantity |
| `unit_price` | `{value, per, text, detection_id}`, only when printed |
| `line_total` | `{value, text, detection_id}`, plus `ocr_corrected` or `separator_inferred` |
| `tax_flag`, `discounts` | Printed tax flag; discounts as `{value (negative), text, row_id}` |
| `food` | `{class: food \| non_food \| unknown, evidence}` |
| `status`, `score`, `features` | `item` or `uncertain`, with the evidence behind it |
| `source` | `{row_ids, detection_ids, passes}`: every OCR detection the item came from, and whether it came from the first or second OCR pass |
| `ocr_confidence` | `{mean, min}` over the item's detections |
| `flags`, `review_required`, `review_reasons` | e.g. `uncertain_item`, `no_price_found`, `zero_price`, `low_ocr_confidence`, `ambiguous_row_geometry`, `price_read_with_ocr_correction`, `quantity_price_total_mismatch`, `quantity_attachment_unverified` |

The original OCR evidence is all preserved. Row and detection ids point into `rows.reconstruct`'s output,
which itself keeps every detection's polygon, text and confidence.

Cross-checks produce receipt-level warnings:

- item totals that do not add up to any printed subtotal or total;
- an "items sold" count that disagrees with the number of items;
- no total line;
- no items.

## 4. Evaluation methodology (Part D)

**What each dataset can measure.** This was checked by reading the annotation records of the dev split.

| Dataset (dev) | Item annotations | Used for |
| --- | --- | --- |
| CORD (15) | Complete item list: printed name, quantity text, unit price text (12 items), line total text, and the OCR segments of each item | Detection P/R/F1, name CER and exact match, quantity, unit price, line total |
| UniqueData (10) | Item lines as full transcriptions (`text_raw`) with a box; **coverage is not guaranteed complete** (we found 3 real items without an annotation) | Detection recall; precision only as a **lower bound**; line total and quantity **derived** from the transcription |
| SROIE (15) | None (store, date, address and total only) | Metadata only; items reviewed qualitatively |

None of them labels food or non-food, so no food accuracy is reported.

**Matching.**

- A predicted item and an annotated item are compared by shared OCR evidence, not by text, so a misread
  name still matches its item:
  - **CORD:** the number of words of the annotated item covered by the prediction's detections;
  - **UniqueData:** the number of the prediction's detection centres inside the annotated item's box.
- Pairs are then chosen one to one by the Hungarian algorithm (`scipy.optimize.linear_sum_assignment`).
- Unmatched predictions are false positives, and unmatched annotations are misses.

**Fields.** Every annotated field gets one outcome:

| Outcome | Meaning |
| --- | --- |
| correct | the parser's value matches the annotation |
| wrong | the parser gave a different value |
| not extracted | the item was found but the field was empty |
| item missed | the item itself was not found |

From these:

- **accuracy given detected** = correct / (annotated − item missed);
- **end to end** = correct / annotated.

Amounts are equal within 0.005 (decimal) or 0.5 (grouped).

On UniqueData, the line total is **derived** from the transcription: the last amount that is not a unit
price (not after `@`, not followed by `/`). The quantity is derived from an `N @` pattern. These derived
fields are our reading of the annotation, not annotated fields.

**Latency** is the parse time only. OCR dominates the end-to-end time, about 6–7 s on CPU for one photo
in the CLI example below.

## 5. Results (40 dev receipts)

### CORD (15 receipts, 54 annotated items)

| Measure | Baseline | Contextual |
| --- | --- | --- |
| Items emitted (confident + uncertain) | 20 (20 + 0) | 55 (45 + 10) |
| Detection precision / recall / F1 | 75.0% / 27.8% / 40.5% | **96.4% / 98.1% / 97.2%** |
| Confident items only: precision / recall | 75.0% / 27.8% | 100.0% / 83.3% |
| Missed items / false items | 39 / 5 (all 5 on summary or payment lines) | 1 / 2 |
| Name CER given detected / end to end | 21.8% / 78.5% | 18.5% / 19.4% |
| Exact name given detected / end to end | 40.0% / 11.1% | 45.3% / 44.4% |
| Quantity end to end | 0/54 | 26/54 (1 wrong, 26 not extracted, 1 item missed) |
| Unit price end to end | 0/12 | 8/12 (0 wrong, 4 not extracted) |
| Line total end to end | 15/54 | 47/54 (2 wrong, 4 not extracted, 1 item missed) |
| Parse latency, mean / max | 1.2 / 2.4 ms | 2.6 / 5.9 ms |

The 26 quantities not extracted are mostly a printed `1` that the OCR did not read, or read as part of the
name. Name errors are OCR character errors. The parser does no text correction, and Phase 9 was told not to.

### UniqueData (10 receipts, 118 annotated items)

| Measure | Baseline | Contextual |
| --- | --- | --- |
| Items emitted (confident + uncertain) | 60 (60 + 0) | 126 (83 + 43) |
| Detection precision (lower bound) / recall / F1 | 95.0% / 48.3% / 64.0% | 83.3% / **89.0%** / **86.1%** |
| Confident items only: precision / recall | 95.0% / 48.3% | 94.0% / 66.1% |
| Missed items | 61 | 13 |
| Emitted items matching no annotation | 3 | 21 (see below) |
| Derived line total end to end | 45/111 | 58/111 (18 wrong, 23 not extracted, 12 items missed) |
| Derived quantity end to end | 0/10 | 6/10 |
| Parse latency, mean / max | 5.0 / 7.1 ms | 14.6 / 24.9 ms |

The 21 unmatched contextual outputs were inspected one by one:

| Count | What they are | Status |
| --- | --- | --- |
| 3 | Real purchases with no annotation | Correct, but counted as false positives |
| 2 | Generic "item number" lines | Uncertain |
| 2 | Fragments of rows that Phase 8 split | |
| 12 | From one nearly illegible photo | 11 of them uncertain |
| 2 | Header lines | Uncertain |

The baseline's higher precision comes from emitting half as many items.

The wrong line totals are mostly OCR digit errors and one receipt where rows are shifted against their
prices. The baseline's 80% accuracy given detected is on the easy half of the items it found.

### SROIE (15 receipts, no item annotations)

- **Emitted items:** the baseline emits 8; the contextual parser emits 58 (40 confident + 18 uncertain).
- **Reviewed by hand:**
  - **Correct item lists:** several receipts, e.g. one with 6 items, each with quantity and unit price
    taken from the qty / price / amount table; a parking ticket is correctly one non-food item.
  - **Many uncertain candidates:** the two most damaged photos. This is the intended behaviour: review
    instead of silent loss.
- **Latency:** 3.5 ms mean (baseline), 9.9 ms (contextual).

### Receipt metadata (contextual only; the baseline extracts none)

| Dataset | Total | Subtotal | Tax | Date | Store name CER |
| --- | --- | --- | --- | --- | --- |
| CORD | 11/15 | 7/10 | 5/9 | – | – |
| UniqueData | 4/9 | – | – | – | 63.7% |
| SROIE | 9/15 | – | – | 12/15 | 41.4% |

Store names are often logos that EasyOCR cannot read, so the store-name heuristic is weak.

### After the evaluation

The unit tests (section 6) exposed three general bugs on synthetic receipts:

1. a street-address row above the date could start the item zone;
2. `2 x NAME` was not read as a quantity;
3. a dimension like `15X20` was dropped from the name.

All three were fixed. The dev evaluation was then re-run, and every accuracy number above was unchanged;
only latency moved by run-to-run noise.

## 6. Tests and command line (Part E)

- **Tests.** `tests/test_parsing.py` has 39 tests on synthetic receipts, each rebuilt with
  `rows.reconstruct`. They cover:
  - ordinary items, codes and prices;
  - `@`, `X`, `x2` and leading quantities;
  - package sizes;
  - weights;
  - multiline names and a price above its name;
  - discounts;
  - food and non-food;
  - missing quantities (`assumed`);
  - metadata;
  - OCR character errors and lost separators;
  - low confidence;
  - damaged, empty and random-noise receipts;
  - provenance and immutability;
  - annotation independence;
  - the baseline;
  - the evaluation helpers;
  - the scan report.
- **Full suite:** `255 passed`.

The scanner runs the whole selected pipeline on one photo (`ocr/pipeline.py`, then `ocr/scan.py`):

```
cd backend
PYTHONPATH=. .venv/bin/python -m ocr.scan path/to/receipt.jpg            # table + warnings, files written
PYTHONPATH=. .venv/bin/python -m ocr.scan path/to/receipt.jpg --json     # full JSON on stdout
         [--out DIR] [--parser contextual|baseline] [--device cpu|mps] [--no-image]
```

- **Input:** JPEG or PNG. HEIC is refused with a message. EasyOCR models must already be downloaded; the
  scanner does not download them.
- **Files**, in `ocr/results/scans/<name>/` (ignored by Git) or `--out DIR`:

  | File | Content |
  | --- | --- |
  | `<name>.scan.json` | OCR prediction, rows, parse result and timings |
  | `<name>.rows.txt` | Every reconstructed row with its role and item |
  | `<name>.scan.jpg` | The photo with item boxes: green food, orange non-food, blue unknown, red outline = review, grey = other rows |

- **Example:** on one dev photo (a 4-item US receipt), the scan took 17.2 s, of which about 6.5 s was
  OCR. It found the store, date, total and 4 items: one food, one non-food, two unknown.

## 7. Limitations

- **Tuned and measured on the same 40 receipts.** The rules were refined by inspecting these receipts, so
  the dev numbers are optimistic. They should be confirmed once on the test split.
- **Few annotated quantities.** UniqueData has 10 derived quantities and CORD has 54. Quantity accuracy is
  measured on few examples, and UniqueData precision is only a lower bound.
- **OCR is the main limit.** Most remaining name, quantity and price errors are characters EasyOCR misread
  or never read. No text correction was attempted: it was out of scope.
- **The food classifier is a stand-in.** It has small cue lists and no accuracy measurement, and about half
  the items come out `unknown`. Food status should come from the team's ingredient-normalisation component.
- **Weak metadata.** Store names and some totals are unreliable (see the metadata table).
- **Rule-based.** New receipt formats will need new patterns. The design keeps the cost of a miss low:
  unusual rows become uncertain items or `unassigned_rows`, never silent drops.

## 8. Recommendation

1. **Adopt the contextual parser.** On the same OCR output it raises item recall from 28% to 98% (CORD) and
   from 48% to 89% (UniqueData). It also extracts the quantities, unit prices, discounts and metadata that
   the baseline cannot.
2. **Show uncertain items to the user for confirmation.** Do not drop them.
   - Confident items alone are 94–100% precise.
   - The uncertain ones hold most of the remaining recall.
3. **Use `inventory_quantity.assumed`** to ask the user for a quantity whenever none was printed.
4. **Treat `food.class` as a hint only.** It should be replaced by the ingredient-normalisation component.
5. **Next steps,** outside this phase: OCR text correction, then a test-split evaluation.
