"""Text normalization and reading order: applied identically to ground truth and predictions.

Normalization levels (raw predictions are never modified; these are views for scoring):
  strict      region texts exactly as given; regions joined with one space.
  normalized  Unicode NFKC, upper-case, every whitespace run -> one space, trimmed.
              Upper-casing is needed because SROIE's ground truth is upper-cased
              even where the receipt is mixed-case. Punctuation is kept.

Reading order (to serialize a set of regions into one string):
  1. each region is reduced to its axis-aligned bounding box;
  2. regions are sorted by vertical centre and greedily grouped into lines:
     a region joins the current line if its centre is within half a region
     height (the smaller of the two heights) of the line's mean centre;
  3. lines are ordered top to bottom, regions in a line left to right;
  4. everything is joined with single spaces (line breaks are not scored).
This is an evaluation convention, not row reconstruction: it is deliberately
simple, and it is the same for both sides. It assumes roughly upright text;
strongly rotated photos are better scored by the order-independent
bag-of-words numbers reported alongside.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

LEVELS = ("strict", "normalized")


def normalize(s: str, level: str) -> str:
    if level == "strict":
        return s
    if level == "normalized":
        return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", s).upper()).strip()
    raise ValueError(f"unknown normalization level {level!r}")


@dataclass
class Region:
    """A text region from either side (ground truth or prediction)."""

    id: str
    polygon: list[list[float]]
    text: str
    confidence: float | None = None
    label: str | None = None
    meta: dict = field(default_factory=dict)

    @property
    def bbox(self) -> tuple[float, float, float, float]:
        xs = [p[0] for p in self.polygon]
        ys = [p[1] for p in self.polygon]
        return min(xs), min(ys), max(xs), max(ys)

    @property
    def center(self) -> tuple[float, float]:
        x0, y0, x1, y1 = self.bbox
        return (x0 + x1) / 2, (y0 + y1) / 2

    @property
    def height(self) -> float:
        return self.bbox[3] - self.bbox[1]


def reading_order(regions: list[Region]) -> list[list[Region]]:
    """Group regions into lines (top to bottom), each line left to right."""
    lines: list[list[Region]] = []
    for r in sorted(regions, key=lambda r: (r.center[1], r.center[0])):
        if lines:
            line = lines[-1]
            line_cy = sum(x.center[1] for x in line) / len(line)
            line_h = sorted(x.height for x in line)[len(line) // 2]
            if abs(r.center[1] - line_cy) <= 0.5 * min(max(r.height, 1e-9), max(line_h, 1e-9)):
                line.append(r)
                continue
        lines.append([r])
    lines.sort(key=lambda line: sum(x.center[1] for x in line) / len(line))
    return [sorted(line, key=lambda r: r.bbox[0]) for line in lines]


def serialize(regions: list[Region], level: str) -> str:
    """Regions -> one string in reading order at the given normalization level."""
    ordered = [r.text for line in reading_order(regions) for r in line]
    if level == "strict":
        return " ".join(ordered)
    return normalize(" ".join(ordered), level)
