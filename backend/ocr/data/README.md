# OCR datasets

Input images for developing and evaluating the OCR component.

```
data/receipts/{sroie,cord,uniquedata}/images/   written by `python -m ocr.dataprep all`
data/receipts/self/images/                      our grocery receipt photos (copied in by hand)
data/packaging/self/images/                     our expiration-label photos (copied in by hand)
```

**Images are never committed** (see the OCR section of the root `.gitignore`):

- Receipts can contain personal information: names, store locations, dates and
  times, card digits and loyalty numbers.
- UniqueData is CC BY-NC-ND 4.0 and this repository is public.
- Git keeps every version of a binary file forever.

Public datasets are re-downloaded with `python -m ocr.dataprep all`. The exact
files are pinned by revision and sha256 in each
`annotations/receipts/<dataset>/manifest.json`. Share our own photos through
the team drive. Sources, licences and counts: [`../docs/datasets.md`](../docs/datasets.md).
