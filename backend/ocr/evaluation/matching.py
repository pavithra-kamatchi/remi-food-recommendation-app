"""Spatial matching between ground-truth and predicted regions, allowing splits and merges.

Method
  * Regions are compared as the polygons they are (4-point boxes; rotated
    UniqueData lines and EasyOCR free-form quads included). Areas and
    intersections are exact for convex polygons (shoelace formula and
    Sutherland-Hodgman clipping). Axis-aligned bounding boxes were tried first
    and rejected: a long line rotated by 1-2 degrees gets a bounding box as tall
    as two printed lines, which chained whole receipts into one group.
  * A ground-truth region g and a prediction p are LINKED when the smaller of
    the two polygons lies mostly inside the larger one:

        area(g ∩ p) / min(area(g), area(p)) >= OVERLAP   (default 0.5)

    Using the smaller box makes one-to-many relations natural: a prediction
    covering two ground-truth words is linked to both (merge); two predictions
    covering halves of one ground-truth line are both linked to it (split).
  * Connected components of the link graph are MATCH GROUPS:
        1:1      one ground truth, one prediction
        split    one ground truth, several predictions
        merge    several ground truths, one prediction
        many     several of each
    Inside a group, each side's texts are joined in reading order and compared.
  * Ground-truth regions in no group are MISSED detections: in end-to-end scores
    their whole text counts as deleted. Predictions in no group are UNMATCHED:
    false positives when the ground truth is complete, otherwise possibly text
    that simply was not annotated (then they are reported but not penalised).
"""

from __future__ import annotations

from dataclasses import dataclass

from .text import Region

OVERLAP = 0.5


def _area(b) -> float:
    return max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])


def _inter(a, b) -> float:
    return _area((max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])))


def polygon_area(poly) -> float:
    """Absolute shoelace area."""
    return abs(_signed_area(poly))


def _signed_area(poly) -> float:
    return sum(poly[k][0] * poly[(k + 1) % len(poly)][1] - poly[(k + 1) % len(poly)][0] * poly[k][1]
               for k in range(len(poly))) / 2


def _ccw(poly):
    poly = [tuple(map(float, p)) for p in poly]
    return poly if _signed_area(poly) >= 0 else poly[::-1]


def clip(subject, clipper) -> list[tuple[float, float]]:
    """Sutherland-Hodgman: the part of `subject` inside convex `clipper` (both made counter-clockwise)."""
    out = _ccw(subject)
    cl = _ccw(clipper)
    for k in range(len(cl)):
        a, b = cl[k], cl[(k + 1) % len(cl)]
        inside = lambda p: (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0]) >= 0  # noqa: E731

        def cross(p, q):
            dx1, dy1, dx2, dy2 = q[0] - p[0], q[1] - p[1], b[0] - a[0], b[1] - a[1]
            den = dx1 * dy2 - dy1 * dx2
            t = ((a[0] - p[0]) * dy2 - (a[1] - p[1]) * dx2) / den
            return p[0] + t * dx1, p[1] + t * dy1

        inp, out = out, []
        for i in range(len(inp)):
            cur, prev = inp[i], inp[i - 1]
            if inside(cur):
                if not inside(prev):
                    out.append(cross(prev, cur))
                out.append(cur)
            elif inside(prev):
                out.append(cross(prev, cur))
        if not out:
            return []
    return out


def intersection_area(a: Region, b: Region) -> float:
    ba, bb = a.bbox, b.bbox
    if _inter(ba, bb) <= 0:  # cheap rejection
        return 0.0
    pts = clip(a.polygon, b.polygon)
    return polygon_area(pts) if len(pts) >= 3 else 0.0


def overlap_ratio(a: Region, b: Region) -> float:
    small = min(polygon_area(a.polygon), polygon_area(b.polygon))
    return 0.0 if small <= 0 else intersection_area(a, b) / small


@dataclass
class MatchGroup:
    gt: list[Region]
    pred: list[Region]

    @property
    def kind(self) -> str:
        g, p = len(self.gt), len(self.pred)
        if g == 1 and p == 1:
            return "1:1"
        if g == 1:
            return "split"
        if p == 1:
            return "merge"
        return "many"


@dataclass
class Matching:
    groups: list[MatchGroup]
    missed: list[Region]  # ground truth with no linked prediction
    unmatched: list[Region]  # predictions with no linked ground truth


def match(gt: list[Region], pred: list[Region], overlap: float = OVERLAP) -> Matching:
    nodes = [("g", i) for i in range(len(gt))] + [("p", j) for j in range(len(pred))]
    parent = {n: n for n in nodes}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    linked = set()
    for i, g in enumerate(gt):
        gb = g.bbox
        for j, p in enumerate(pred):
            pb = p.bbox
            if pb[0] >= gb[2] or pb[2] <= gb[0] or pb[1] >= gb[3] or pb[3] <= gb[1]:
                continue  # no overlap at all
            if overlap_ratio(g, p) >= overlap:
                parent[find(("g", i))] = find(("p", j))
                linked.update({("g", i), ("p", j)})
    comps: dict = {}
    for n in nodes:
        if n in linked:
            comps.setdefault(find(n), []).append(n)
    groups = []
    for members in comps.values():
        groups.append(MatchGroup(gt=[gt[i] for k, i in sorted(members) if k == "g"],
                                 pred=[pred[j] for k, j in sorted(members) if k == "p"]))
    groups.sort(key=lambda grp: (min(r.center[1] for r in grp.gt), min(r.center[0] for r in grp.gt)))
    return Matching(groups=groups,
                    missed=[g for i, g in enumerate(gt) if ("g", i) not in linked],
                    unmatched=[p for j, p in enumerate(pred) if ("p", j) not in linked])


def point_in_polygon(x: float, y: float, poly: list[list[float]]) -> bool:
    """Ray casting; used to ignore predictions inside CORD's untranscribed areas."""
    inside = False
    n = len(poly)
    for k in range(n):
        (x1, y1), (x2, y2) = poly[k], poly[(k + 1) % n]
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            inside = not inside
    return inside
