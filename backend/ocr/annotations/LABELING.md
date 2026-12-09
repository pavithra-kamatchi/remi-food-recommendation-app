# Labelling our own receipts and expiration labels

No tool needed: one JSON file per photo, written in any text editor. Targets:
**10–15 grocery receipts** and **15–20 expiration-label photos**.

## 1. Take and store the photo

- Phone camera, whole receipt or label in frame. Note anything unusual
  (crumpled, glare, curved can) in `meta.photo_conditions`.
- Name the file `self-r-0001.jpg` (receipts) or `self-p-0001.jpg` (packaging),
  numbering on from the last one, and put it in `data/receipts/self/images/` or
  `data/packaging/self/images/`. Convert HEIC to JPEG first.
- **Photos never go in git** (the folder is ignored). Share them through the
  team drive. Before sharing, cover or crop out card numbers, loyalty
  numbers and names, or leave them blurred.

## 2. Copy the template

```
cp annotations/templates/receipt.template.json   annotations/receipts/self/self-r-0001.json
cp annotations/templates/packaging.template.json annotations/packaging/self/self-p-0001.json
```

Set `id` to the file name (without `.json`), `image.file` to the photo's path,
and `source.original_id` to the phone's original file name. Leave `split` and
the `image` sha256, width, height and format as `null`: the script fills them in.

### `group_id`: the most important field

Photos of the **same physical receipt** share one `group_id` (`receipt-0007`),
even if taken on different days or angles. All photos of the **same product**
share one (`product-0012`). The split puts a whole group on one side, so a
re-photo can never appear in both development and test. If unsure, use the
same group.

## 3. Fill in what you labelled; nothing else

- Text is copied **exactly as printed**: spelling, abbreviations, upper case
  (`GV WHL MLK`, not "Great Value whole milk"). Put the plain-English
  name in `name_normalized`.
- A layer you did not label is `null`. An empty `data: []` means "labelled, and
  there are none" (for example, a packaging photo with no date). **Never guess**
  to fill a field: use `null`, or `"legible": false` for unreadable dates.
- Write `[PERSONAL]` instead of names, card numbers and loyalty numbers.

**Receipts** (`receipt.template.json`):

| Layer | What to write |
| --- | --- |
| `text.value` | Every printed line, top to bottom, separated by `\n`. |
| `rows` | One entry per printed line, in order: `text` plus `role` (`store`, `address`, `date`, `item`, `item_detail` for lines such as `2 @ 0.49`, `subtotal`, `tax`, `total`, `payment`, `header`, `other`). Keep `segment_ids` as `[]`: we draw no boxes by hand. |
| `items` | One entry per purchased line. `row_ids`: its row plus any `item_detail` row. `name_raw`: the product text only, without code, tax flag or price. `quantity.text`: the printed quantity text, or `null` if none is printed, in which case set `value: 1, explicit: false`. Units: `each`, `lb`, `oz`, `kg`, `g`, `l`, `ml`. `status`: `purchased`, `voided`, `discount` or `return`. `is_food`: `false` for bags, batteries and similar. |
| `fields` | `store_name`, `date`, `time`, `subtotal`, `tax`, `total` as printed. Remove `keys_annotated` entries you did not label. |

**Expiration labels** (`packaging.template.json`): one `dates` entry per
printed date, including packed-on and lot dates. `text` is verbatim. `date` is
ISO (`2027-06-12`, or `2027-06` if no day is printed). `type` is one of
`best_by`, `use_by`, `sell_by`, `expires`, `packed_on` or `unknown`.
`is_expiration` is `true` for the one date Remmi should store. `polygon` may stay
`null`.

## 4. Finalise and check

From `backend/`, with the venv active:

```
python -m ocr.dataprep self     # fills image facts, assigns dev/test by group, validates
```

This writes `manifest.json` and `splits.json` next to your files. Split
assignments are frozen: re-running never moves a group, and you must not edit
`split` by hand. It fails with a message if a record is invalid or two photos
look identical but have different `group_id`s.

**Do not look at test-split photos when writing parsing rules.** Use dev only.
Commit only `manifest.json` and `splits.json`. The label files themselves stay
out of git, like the photos, and are shared on the team drive.
