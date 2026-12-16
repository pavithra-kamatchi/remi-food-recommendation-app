# OCR receipt pipeline: handoff to the NLP component

This document is for the teammate who takes over the NLP side: product-name normalization, ingredient mapping and
food classification. It covers:

- what the OCR pipeline returns;
- how far each value can be trusted;
- how to call the pipeline;
- what it does not do.

The last section records the final fixes made before the handoff and their evaluation.

Every receipt string quoted here is an invented example of the same form as the real OCR errors. Our own
receipts' text is not reproduced.

## 1. Entry points

All commands run from `backend/` with `PYTHONPATH=.`.

| Use | Call | Returns |
| --- | --- | --- |
| A photo, end to end | `ocr.pipeline.run(path, device="cpu")` | `{"image", "prediction", "rows", "parse", "seconds"}`. `parse` is the result described below |
| Rows you already have | `ocr.parsing.parse(layout)`, where `layout` comes from `ocr.rows.reconstruct(prediction)` | The parse result. The layout is not modified |
| Command line | `python -m ocr.scan PHOTO [--json] [--out DIR]` | A readable report, plus `<name>.scan.json` (everything above), `<name>.rows.txt` and an annotated image |
| Regression comparison | `python -m ocr.experiments numeric` | Phase 9, Phase 10 and the current parser on identical cached OCR (section 6) |
| Tests | `python -m pytest ocr/tests` | 338 tests, all on invented receipts. They need no data |

The pipeline:

1. Image checks.
2. EasyOCR (`min_size=5`, `mag_ratio=1.5`).
3. Merged-column second pass.
4. Physical rows.
5. The contextual parser.

OCR takes about 4–15 s per photo on CPU. Parsing takes about 10 ms.

## 2. Output schema (`parse` result, schema `receipt-items/1`)

The schema id is unchanged. This phase only **added** keys, with one exception:
`metadata.store_name.evidence` is now a list of strings, where it used to be a single string.

### Receipt level

| Key | Meaning |
| --- | --- |
| `items` | Purchased product lines (below), in receipt order |
| `metadata` | `store_name`, `date`, `time`, `subtotal`, `tax`, `total`, `payment`, `change`, `items_sold`, `savings_reported`. Each is present only when found |
| `review_required`, `review_reasons` | Whether a person should check the receipt, and why (section 4) |
| `consistency` | The receipt arithmetic. Contains `checks`, `adjustments` (discounts and charges, each with its semantics), `currency_prefix` (the `$`-read-as-digit decision), `suspects` (items that alone explain a mismatch), `ambiguous_fields`, `discounts_undetermined` |
| `rows` | Every reconstructed row with its `role`, `section` (header / items / summary) and `item_id` |
| `unassigned_rows`, `warnings` | Rows in the item zone that could not be attached to an item, and human-readable warnings |
| `number_style` | `decimal` (2.49) or `grouped` (IDR 12,000) |

### Item level

| Key | Meaning | Kind of value |
| --- | --- | --- |
| `text_raw` | The OCR text of every row of the item, joined with ` \| ` | observed |
| `description_raw` | The OCR text of the product description, sizes and trailing numbers included (`FRUIT PUNCH 6402`) | observed |
| `name_raw` | The description without trailing numbers or quantity tokens (`FRUIT PUNCH`). **Never spell-corrected** | observed |
| `name_evidence` | The box `ocr_confidence`, and per word: `evidence` (`vocabulary`, `receipt` or `none`) and detection id. Also `possible_misreads`, each with the `word`, a `suggestion`, its `source` and `why`; and `corroborated` | evidence |
| `quantity` | The **purchased** quantity, only when printed: a count (`2 @ 0.49`) or a weighed amount (`0.512 kg NET @ 4.00/kg`). Has `observed`, `value`, `unit`, `kind` (count / weight), `text`, `pattern`, and `corrections` (weight lines) | observed or corrected |
| `package_size` | The size of **one package**, read from the description (section 3). Has `value` (null for unit-only), `unit`, `text`, `status` (observed, corrected, candidate, unit_only), `provenance`, `corrections`, `alternatives` | observed, corrected or inferred |
| `package_size_rejected` | Size-like text rejected as implausible (`18 GAL`), with the reason | evidence |
| `inventory_quantity` | What to add to inventory. Has `value`, `unit`, `assumed`, and `basis`: `purchased_weight`, `purchased_count` or `assumed_one_package`. When assumed, it also carries the package size | **assumed** when `assumed: true` |
| `unit_price`, `line_total` | Price fields (below) | observed, corrected or ambiguous |
| `discounts` | Discount or savings lines attached to the item. Each has a `value`, plus `semantics` (adjustment or informational), `decided_by` and `cues` | observed, plus inferred semantics |
| `code`, `tax_flag` | Product code, and the tax letter after the price | observed |
| `food` | The Phase 9 stand-in classifier: `food`, `non_food` or `unknown`. **Replace it** with the NLP component | inferred |
| `status` | `item` or `uncertain`. An uncertain item is kept for review, not dropped | inferred |
| `confidence` | Has `purchase_line`, `product` (named, generic or unreadable), `name` (high, medium or low), `quantity` (verified, observed, weak or assumed) and `price` (verified, observed, corrected, unconfirmed, ambiguous or missing) | evidence summary |
| `review_required`, `review_reasons`, `flags`, `warnings` | Item-level review (section 4) | |
| `source` | `row_ids` and `detection_ids` back into the OCR output, plus `passes` | provenance |
| `ocr_confidence` | Mean and minimum EasyOCR box score over the item's detections | observed |

### Price fields (`line_total`, `unit_price`, `metadata.subtotal`, ... )

Each price field has these keys:

- `value`, `text` (the OCR text) and `detection_id`;
- `provenance`: `observed`, or `corrected` with the list of `corrections`;
- `verified_by`: the receipt relations that confirm it;
- `status`: `accepted` or `ambiguous`;
- `alternatives`: the other readings, with `rejected_because`;
- `evidence`.

The OCR text is never overwritten. Discounts and savings in `consistency.adjustments` also carry:

- `semantics`: `adjustment` (changes the total) or `informational` (a summary only);
- `decided_by`: `sign`, `wording`, `position`, `arithmetic` or `undetermined`;
- `cues`.

### Store name (`metadata.store_name`)

| Key | Meaning |
| --- | --- |
| `text` | The OCR line chosen (`NORTHFIELD FOODS #88`) |
| `value` | The name without the store number or stray punctuation (`NORTHFIELD FOODS`) |
| `store_number` | The printed store number, when present |
| `evidence`, `confidence` | Why this line was chosen, and how strongly (high, medium or low) |
| `candidates` | Every other header line, with its score or the reason it was excluded |

## 3. Observed, corrected, inferred, assumed

| Category | Meaning | Where |
| --- | --- | --- |
| **Observed** | Exactly as OCR read it | `text_raw`, `description_raw`, `name_raw`; every `text` field; `provenance: observed` |
| **Corrected** | OCR text reinterpreted by a recorded operation, for example: `$` read as a digit (`52.45` → 2.45), look-alike letters (`2.O9`), a unit read as digits (`640Z` → 64 oz), or one digit repaired by two agreeing relations | `provenance: corrected` and `corrections`; the original is in `text`, the alternatives are listed |
| **Inferred** | A conclusion from evidence, not a reading | Item `status`; which row a weight line belongs to (`flags`: `quantity_attachment_*`); discount `semantics`; `package_size.status: candidate` (`6402` read as 64 oz); store `value`; `food` |
| **Assumed** | A default where nothing was printed | `inventory_quantity.assumed: true` (one package bought). Discount semantics with `decided_by: undetermined` are treated as informational, and the receipt is flagged |

**Verified** is separate from all four. A value in any category can be confirmed by the receipt's own arithmetic, and
`verified_by` lists those relations. The relations are:

- weight × unit price = line total;
- the items add up to the subtotal;
- subtotal + adjustments (+ tax) = total;
- payment − change = total.

## 4. Review flags

**Item `review_reasons`.** The name-related reasons are new in this phase:

| Reason | Fires when |
| --- | --- |
| `name_possible_misread` | A name word is one OCR error away from a word the parser knows, or from another spelling on the same receipt; or it has a digit between letters (`CHEE5E`) |
| `name_low_ocr_confidence` | The box score is below 0.4, and either not every name word is corroborated, or the box also holds a token that nothing explains (`MILK 18 GAL`) |
| `no_readable_name`, `generic_description` | No usable name; or a description that names no product (`SPECIAL`, `MISC`) |

These price and quantity reasons are unchanged from Phase 10 ([numeric.md](numeric.md)):

- `price_ambiguous`, `price_corrected_by_arithmetic`, `price_corrected_unverified`, `price_low_ocr_confidence`;
- `quantity_price_total_mismatch`, `quantity_attachment_unverified`;
- `explains_receipt_mismatch`, `uncertain_item`, `no_price_found`, `zero_price`, `ambiguous_row_geometry`.

**Receipt `review_reasons`:**

- `<relation>_inconsistent`;
- `ambiguous_amounts`;
- `discount_semantics_undetermined` (new);
- `most_items_need_review`;
- `no_items_found`.

## 5. Recommended NLP integration

1. **Normalize from `description_raw`, keep `name_raw` for display.** The description keeps size text that the
   name trims. Use `package_size` when its `status` is `observed` or `corrected`. Treat `candidate` and `unit_only`
   as hints.
2. **Use `name_evidence` as input, not as an answer.**
   - `possible_misreads[].suggestion` is a one-edit hint from a small vocabulary or from the same receipt. It
     is not a correction.
   - Two spellings of one word on a receipt flag **both** lines, because the parser cannot tell which one is right.
   - A normalizer with a real product vocabulary should decide.
   - Words with `evidence: none` are simply not covered by the parser's small vocabulary. They are not
     necessarily wrong.
3. **Inventory.**
   - Add `inventory_quantity`.
   - When `basis` is `assumed_one_package`, the quantity is an assumption, and the package size (if any) tells
     you how much one package holds.
   - Weighed items (`purchased_weight`) already carry the amount bought.
   - Never multiply the package size by a weighed quantity.
4. **Respect review flags.**
   - Show items with `review_required` to the user before committing them to the inventory.
   - Show the whole receipt when `review_required` is set at receipt level.
   - Do not treat `uncertain` items as purchases without confirmation.
5. **Generic lines** (`confidence.product: generic`) are real purchases of an unknown product. Keep them as
   "unidentified" rather than guessing.
6. **Discounts.**
   - Use `line_total` as the price paid for the line, and item `discounts` with `semantics: adjustment` for
     reductions.
   - Do not subtract `informational` savings: they summarise reductions already included.
7. **Map back with `source.detection_ids`.** This is useful to highlight a corrected word in the photo, or to ask
   the user to retype it.

## 6. Final fixes before handoff (two fresh grocery receipts)

The two manually tested receipts are our own photos. Each has a Git-ignored hand transcription in
`annotations/manual_dev/`. Receipt2 was added in this phase, and its rules were written while looking at it, so
its figures are **development** results. The 38 held-out test receipts were not read.

### 6.1 Diagnosis

| Issue on the fresh receipts | Cause |
| --- | --- |
| A "you saved" summary printed after the payment lines was subtracted from the total, so subtotal + tax ≠ total and the receipt was flagged | Every discount word, `SAVED` included, made a summary line an adjustment, whatever its position or sign |
| The store came out as the street address | Any `#` marked a line as transaction metadata, so `NAME #123` was excluded. The fallback (largest lettering) had no notion of addresses |
| A size such as `64OZ`, read by OCR as `6402`, vanished | The name trimming drops trailing numbers, and the package-size pattern required a letter unit |
| Misread product words (one wrong letter, e.g. `TOMATDES`) were not flagged, while correct names were | Review used only EasyOCR's per-box score. The box is shared by the whole line: a misread size or percentage (`1%` → `18`) lowers a correct name's score, and a confidently misread word keeps a high one. On receipt2 the two misread names scored 0.69 and 0.72, and three correct ones scored 0.34–0.41 |

### 6.2 Changes (all in `backend/ocr`)

- **Discount semantics** (`parser.discount_semantics`, `consistency.py`):
  - A discount is an adjustment when it is printed with a minus sign or with transaction wording (DISCOUNT,
    COUPON, PROMO ...).
  - It is informational when it is printed after the total or the payment.
  - Savings wording alone ("YOU SAVED", "YOUR SAVINGS"), between subtotal and total or under an item, is decided
    by the arithmetic. The checks try it both applied and not applied, and accept the meaning only if exactly
    one makes the receipt add up.
  - Otherwise it stays `undetermined`: it is not subtracted, the receipt is flagged, and it is not reported as
    `savings_reported`.
  - Nothing is forced to balance.
- **Store identification** (`parsing/header.py`):
  - Header lines (including a large logo row) are excluded when they are a phone number or postcode, a web
    address, a street address, transaction identifiers, or carry payment or summary keywords.
  - The remaining lines are scored by:
    - a merchant identifier (`NAME #123`);
    - the name recurring elsewhere on the receipt;
    - agreement with another header line (the logo);
    - larger print;
    - position.
  - The Phase 9 company-suffix rule (SDN BHD, INC ...) still wins.
  - No retailer names are built in.
- **Package size** (`parsing/product.py`):
  - Sizes are read from `description_raw`.
  - OCR look-alikes are allowed in the unit: `0Z`, `1B`, `K9`, and `02` (as a candidate, only at the end of the
    description).
  - Each unit has a plausible range: gallon ≤ 5, oz ≤ 400 ...
  - Unit-only sizes (`GAL`, `DZ`) are kept.
  - Rejected readings are listed.
  - `inventory_quantity.basis` separates purchased weight, purchased count and assumed one package.
- **Name evidence** (`parsing/product.py`):
  - Each name word is checked against the parser's existing small vocabularies and against the other lines of
    the same receipt.
  - A word one OCR error away from a known word is flagged with a suggestion. One OCR error means a substitution
    between visually confusable letters, or one internal inserted or dropped letter.
  - A low box score is not a review reason when every word is corroborated **and** every other token in the
    box is explained by an observed package size.
  - `name_raw` is never changed.
  - No product dictionary was added: 51 generic description words (size units, `LARGE`, `WHOLE`, colours,
    packaging words such as `BAG`) joined the existing cue lists.
- **Report and evaluation.**
  - `python -m ocr.scan` now prints:
    - the store number;
    - sizes as value and unit (`52 oz?` for a candidate);
    - whether a savings line was deducted;
    - name-misread hints.
  - The comparison now has three columns, with regressions measured against Phase 10, which is frozen in
    `experiments/legacy/phase10_parsing/`.
  - It adds these measures:
    - store name (SROIE, UniqueData, manual);
    - the manual receipts' fields;
    - misread vs correctly read names sent to review (CORD, manual).

### 6.3 Results (same cached OCR for every parser; run 2026-12-09, CPU)

| Measure | Phase 10 | Current |
| --- | --- | --- |
| **Regressions vs Phase 10** (any annotated item, field, total or store name) | – | **none** |
| CORD detection F1, quantity, unit price, line total | 97.2%, 26/54, 8/12, 47/54 | identical |
| UniqueData detection F1, derived line total, derived quantity | 86.1%, 58/111, 6/10 | identical |
| Manual receipts: detection F1, line totals, weights, unit prices | 100%, 21/21, 7/7, 7/7 | identical |
| Numeric corrections right / wrong (CORD, UniqueData, manual) | 15/0, 8/5, 24/0 | identical |
| Receipt total correct (CORD, UniqueData, SROIE, manual) | 11/15, 5/9, 9/15, 2/2 | identical |
| Manual receipt fields (subtotal, tax, total, payment, change) | 9/9 | 9/9 |
| Manual: savings summary kept out of the arithmetic | 0/1 | **1/1** |
| Manual: receipt relations consistent (receipt2) | 2 of 3 | **3 of 3** |
| Store name exact (UniqueData; SROIE; manual) | 3/10; 4/15; 0/1 | **4/10**; 4/15; **1/1** |
| Store name character error rate (UniqueData; SROIE) | 63.7%; 41.4% | **30.8%**; 41.4% |
| Misread names sent to review (CORD; manual) | 1/29; 3/10 | **2/29; 5/10** |
| Correctly read names sent to review (CORD; manual) | 1/24; 1/11 | 1/24; 1/11 |
| Wrong or missing price flagged, item level (UniqueData) | 37/41 | 36/41 |
| Wrong or missing price flagged, item or receipt (CORD; UniqueData) | 6/6; 41/41 | 6/6; 41/41 |
| Correct prices flagged anyway (CORD; UniqueData; manual) | 25.5%; 53.4%; 7/21 | 27.7%; 53.4%; 9/21 |
| Receipts flagged for review (CORD; UniqueData; SROIE; manual) | 8/15; 8/10; 8/15; 1/2 | unchanged |
| Parse latency, mean ms (CORD; UniqueData; SROIE; manual) | 2.5; 9.3; 7.3; 8.3 | 2.9; 10.5; 7.7; 9.0 |

Reading the changes:

- **Review burden.** The correct-price items newly flagged are flagged for their **names**, not their prices.
  - CORD (+1): a genuinely misread word.
  - Manual (net +2): two genuinely misread names are newly flagged, and so is one correct name spelled
    differently on another line of the same receipt.
  - One correct manual name lost its flag: all its words are corroborated, and its box holds nothing
    unexplained.
- **UniqueData item-level flag lost (37 → 36).** The lost flag is on a product bought twice and read identically
  on both lines, so its name is now corroborated. The flag had been catching a wrong price only by coincidence,
  and the receipt-level flag still covers that price.
- **Receipt2's receipt-level reason** changed from an arithmetic failure (the subtracted savings) to
  `most_items_need_review`. Five of its nine items are flagged, four of them for genuinely misread names or sizes.
- **SROIE** (no item annotations): the number of flagged items is unchanged (29), with four items moving.
  - Two lost a low-confidence flag because their words are corroborated.
  - Two gained `name_possible_misread`: one garbled word with a digit inside, and one real word one letter away
    from a vocabulary word (`LINE` / `LIME`, a false alarm).
- **`discount_semantics_undetermined`** fires on one UniqueData receipt. There, a "you saved" line under an item
  cannot be settled, because that receipt's items do not add up for other reasons (missed lines).

Running the scanner end to end on both photos (fresh OCR) reproduces these results.

### 6.4 Tests

`tests/test_handoff.py` adds 31 tests on invented receipts, one group per issue:

- **Discounts:**
  - savings after the payment;
  - a minus-sign coupon;
  - savings wording decided both ways by the arithmetic;
  - an undetermined case;
  - item-level savings not subtracted twice.
- **Store:**
  - address, phone and transaction lines skipped;
  - a store number;
  - logo agreement;
  - the company suffix with its brackets kept.
- **Sizes:**
  - observed, corrected, candidate, unit-only and implausible sizes;
  - size digits in mid-name ignored;
  - the description keeping trimmed text;
  - purchased weight vs package size vs inventory.
- **Names:**
  - a confident near-vocabulary misread;
  - two spellings on one receipt;
  - corroborated words with a low box score;
  - an unexplained number in the box;
  - real words (`CHEESY`, `APPLES`, `LIME`) not flagged;
  - a digit inside a word, but not in codes;
  - preserved raw text, detection ids and scores.

Four existing tests now check the new `basis` key instead of comparing whole dictionaries.

Full suite: **338 passed**.

## 7. Assumptions

- **Number formats.** Receipts use either a decimal (`2.49`) or a grouped integer (`12,000`) money style. Prices
  are at the right of item rows.
- **Layout.** Item lines lie between the header and the first subtotal/total line with an amount.
- **Vocabulary.** The structure vocabulary is English, Malay, Indonesian and French. Food cues are a small generic
  list.
- **Currency sign.** `$` read as a digit is decided per section (items vs summary) from digit statistics and
  arithmetic. This applies to decimal-style receipts only.
- **Plausibility.** A package size outside a per-unit range is a misread. A weighed amount is bounded (kg ≤ 25,
  lb ≤ 50).
- **Savings lines.** A savings line printed after the total or the payment never changes what was paid.

## 8. Known limitations

- **Small manual sample.** Only two manual receipts exist, both development examples. The rules were written
  while looking at them, so their figures do not show generalisation. Other store formats will expose new
  patterns, for example:
  - per-100 g prices;
  - multi-buy deals;
  - savings lines printed between the items without a keyword the parser knows.
- **Name evidence is a review aid, not a spell checker.**
  - It catches one-error misreads of words in its small vocabulary or repeated on the receipt: half the manual
    receipts' misread names and 2 of 29 on CORD.
  - Misreads of other words (brands, Indonesian or Korean dish names) are not caught.
  - A real 4-letter word one confusable letter from a vocabulary word (`LINE` / `LIME`) is flagged.
  - Two spellings of one word flag both lines.
- **The size candidate `NN02` → NN oz** is only a candidate. A product whose name ends in a number ending in `02`
  gets a wrong candidate size. It is labelled, and the number is kept as an alternative.
- **Store name.**
  - Exact matches remain low on SROIE (4/15) and UniqueData (4/10), mostly because of OCR errors in the name
    itself, or registration numbers and legal suffixes printed differently from the annotation.
  - A store whose header holds only an address and no name yields the best remaining line, at low confidence.
- **Discounts.** Item-level discounts printed with a minus sign are applied. Whether the printed item price is
  before or after that discount is not modelled beyond the items-to-subtotal check.
- **Unchanged from earlier phases:**
  - receipt-level review is frequent (8/15 CORD, 8/10 UniqueData), mostly from OCR misses;
  - the `$` rule covers decimal-style receipts only;
  - dates broken by OCR characters (`06/0*1/2024`) are not extracted;
  - the food classifier is a stand-in.
- **Out of scope by agreement:**
  - ingredient normalization;
  - fuzzy food-name matching;
  - expiration dates;
  - LayoutLM;
  - API and frontend integration;
  - EasyOCR fine-tuning.
