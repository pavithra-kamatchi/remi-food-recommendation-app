# Ground-truth annotations

One JSON record per image, in the internal format (schema 0.2) defined in
[`../dataprep/schema.py`](../dataprep/schema.py). The details and the reasons
behind them are in [`../docs/datasets.md`](../docs/datasets.md).

```
annotations/
  receipts/
    sroie/        public benchmark (track "benchmark")
    cord/         public benchmark (track "benchmark")
    uniquedata/   US grocery photos (track "grocery")
    self/         our own grocery receipts (track "grocery")
  packaging/
    self/         our own expiration-label photos (track "packaging")
  templates/      receipt.template.json, packaging.template.json
  LABELING.md     how to label our own photos
```

## What is committed

| File | In git? | Why |
| --- | --- | --- |
| `*/*/manifest.json` | Yes | Frozen definition of each subset: source revision, row indices, split, group, image sha256. Contains no transcriptions. |
| `*/self/splits.json` | Yes | Frozen dev/test assignment of our own groups. |
| `templates/`, `LABELING.md`, this README | Yes | |
| `*/*/<id>.json` records | **No** | They contain names and other personal details printed on receipts, and UniqueData's licence (CC BY-NC-ND) forbids sharing derived annotations. SROIE, CORD and UniqueData records are regenerated with `python -m ocr.dataprep all`; our own labels are shared on the team drive. |

## Rules

- A layer that is `null` was **not annotated**. `"data": []` means annotated,
  and there are none. Never fill a field by guessing.
- Benchmark results (SROIE, CORD) and grocery results (UniqueData, our own) are
  reported **separately**.
- `test` samples are for final evaluation only. **Do not look at them while
  writing or tuning parsing rules.** Develop on `dev`.
