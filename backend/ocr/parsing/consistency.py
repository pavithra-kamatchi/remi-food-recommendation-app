"""Receipt arithmetic as evidence for numeric readings (Phase 10).

A receipt states the same money several times: weight x unit price = line total, the line totals add up to the
subtotal, subtotal + adjustments (+ tax) = total, cash - change = total. This module uses those relations to choose
between the readings numeric.py offers for each amount, and to say which values the receipt itself confirms.

The relations are evidence, not guarantees: annotations and receipts are incomplete (items missed by OCR, tax
included in prices, service charges, multi-buy deals), so a failed check never changes a value by itself. It
lowers confidence and asks for review. Values are changed only:

  * between the readings of numeric.py (e.g. with or without a currency prefix), when the receipt-wide hypothesis
    or the field's own arithmetic supports one of them; and
  * to a single-digit confusion (6/8 ...) only when TWO independent relations agree on the same value (the item's
    own weight x unit price AND the receipt's items-to-subtotal sum). Such a value is always marked for review.

Nothing is invented to make a receipt balance: a missing item or amount stays missing.

Discount semantics. A discount printed with a minus sign or transaction wording (DISCOUNT, COUPON ...) is an
adjustment; a savings line printed after the total or the payment is informational (parser.discount_semantics).
A savings line without either cue ('YOU SAVED 1.50' between subtotal and total, or under an item) is 'flexible':
the checks try it both applied and not applied, and its meaning is settled only when exactly one choice makes the
receipt add up. Otherwise it stays 'undetermined' (treated as informational, reported for review).
"""

from __future__ import annotations

from itertools import combinations

from .numeric import Reading, amount_readings, digit_variants, has_prefix_alternative, prefix_evidence

BENIGN_OPS = ("separator spacing",)


def tolerance(style: str) -> float:
    return 0.5 if style == "grouped" else 0.011  # printed cents; IDR amounts are integers


class Field:
    """One printed amount: its OCR text, its readings, the chosen one and the evidence for it."""

    def __init__(self, key: str, text: str | None, style: str, det: str | None = None, readings=None):
        self.key, self.text, self.det = key, text, det
        self.readings: list[Reading] = list(readings) if readings is not None else (
            amount_readings(text, style) if text else [])
        self.choice = 0
        self.verified_by: list[str] = []
        self.evidence: list[str] = []
        self.ambiguous = False
        self.adopted_digit = False
        self.rejected: dict[int, str] = {}
        # discount / savings lines only (parser._summary_adjustments)
        self.semantics: str | None = None
        self.flexible = False
        self.decided_by: str | None = None
        self.cues: list[str] = []
        self.row_id: str | None = None

    @property
    def ok(self) -> bool:
        return bool(self.readings)

    @property
    def value(self) -> float | None:
        return self.readings[self.choice].value if self.readings else None

    @property
    def reading(self) -> Reading | None:
        return self.readings[self.choice] if self.readings else None

    def prefix_index(self) -> int | None:
        if not has_prefix_alternative(self.readings):
            return None
        return next(i for i, r in enumerate(self.readings) if r.kind == "currency_prefix")

    def set_hypothesis(self, prefix: bool):
        p = self.prefix_index()
        self.choice = p if (prefix and p is not None) else 0  # reading 0 is always the Phase 9 reading

    def out(self) -> dict:
        r = self.reading
        corrections = [o for o in r.ops if o not in BENIGN_OPS]
        d = {"value": r.value, "text": self.text, "detection_id": self.det,
             "provenance": "corrected" if corrections else "observed",
             "corrections": corrections, "verified_by": sorted(set(self.verified_by)),
             "status": "ambiguous" if self.ambiguous else "accepted"}
        alts = [{"value": x.value, "ops": [o for o in x.ops if o not in BENIGN_OPS],
                 **({"rejected_because": self.rejected[i]} if i in self.rejected else {})}
                for i, x in enumerate(self.readings) if i != self.choice]
        if alts:
            d["alternatives"] = alts
        if self.evidence:
            d["evidence"] = self.evidence
        if any(o.startswith("lookalike") for o in corrections):
            d["ocr_corrected"] = True
        if "separator inferred" in corrections:
            d["separator_inferred"] = True
        if self.semantics is not None:
            d.update(semantics=self.semantics, decided_by=self.decided_by, cues=self.cues, row_id=self.row_id)
        return d


def _item_ok(q, up: Field, tot: Field, style) -> bool:
    return q is not None and up.ok and tot.ok and abs(q * up.value - tot.value) <= tolerance(style)


def _item_solutions(q, up: Field, tot: Field, style):
    """(unit price index, total index) pairs of readings that satisfy weight/count x unit price = total."""
    return [(i, j) for i, a in enumerate(up.readings) for j, b in enumerate(tot.readings)
            if abs(q * a.value - b.value) <= tolerance(style)]


def run_checks(items, meta, adjustments, style) -> list[dict]:
    """Every applicable relation under the current choices. status: consistent | inconsistent."""
    tol = tolerance(style)
    out = []
    for it in items:
        n = it["_n"]
        if n["q"] is not None and n["up"].ok and n["total"].ok:
            exp = n["q"] * n["up"].value
            out.append({"check": "quantity_x_unit_price", "item_id": it["item_id"],
                        "status": "consistent" if abs(exp - n["total"].value) <= tol else "inconsistent",
                        "expected": round(exp, 4), "observed": n["total"].value})
    lines = [it["_n"]["total"].value for it in items if it["_n"]["total"].ok and it["status"] == "item"]
    idisc = [(f"{it['item_id']}:{k}", d) for it in items if it["status"] == "item" for k, d in enumerate(it["discounts"])
             if d["value"] is not None and (d.get("semantics") != "informational" or d.get("flexible"))]
    disc = sum(d["value"] for _, d in idisc if not d.get("flexible"))
    iflex = [(key, d["value"]) for key, d in idisc if d.get("flexible")]
    refs = [(k, f) for k, f in meta.items() if k in ("subtotal", "total") and f.ok and f.value]
    if lines and refs:
        s = round(sum(lines) + disc, 4)
        hits, hit = [], None
        for sub_ in _subsets(iflex):
            v = s + sum(x for _, x in sub_)
            h = next(((k, f) for k, f in refs if abs(v - f.value) <= tol), None)
            if h:
                hits.append([key for key, _ in sub_])
                hit = hit or h
        if hit is None:  # Phase 9/10 leniency: line totals alone match (discounts already in the prices)
            hit = next(((k, f) for k, f in refs if abs(sum(lines) - f.value) <= tol), None)
        ref = hit or refs[0]
        c = {"check": "items_sum", "status": "consistent" if hit else "inconsistent",
             "expected": ref[1].value, "observed": s, "reference": ref[0], "residual": round(s - ref[1].value, 4)}
        if iflex:
            c["flexible_applied"] = hits
        out.append(c)
    sub, tot = meta.get("subtotal"), meta.get("total")
    if sub is not None and tot is not None and sub.ok and tot.ok:
        fixed = [a for a in adjustments if a.ok and not a.flexible and a.semantics != "informational"]
        flex = [(k, a.value) for k, a in enumerate(adjustments) if a.ok and a.flexible]
        adj = sum(a.value for a in fixed)
        tax = meta["tax"].value if "tax" in meta and meta["tax"].ok else 0.0
        cands = {round(sub.value + adj, 4), round(sub.value + adj + tax, 4)}
        hits = []
        for sub_ in _subsets(flex):
            extra = sum(x for _, x in sub_)
            if any(abs(c + extra - tot.value) <= tol for c in cands):
                hits.append([k for k, _ in sub_])
        hit = bool(hits)
        if adjustments or tax or not hit:
            c = {"check": "subtotal_adjustments_total", "status": "consistent" if hit else "inconsistent",
                 "expected": tot.value, "observed": sorted(cands), "adjustments": round(adj, 4)}
            if flex:
                c["flexible_applied"] = hits
            out.append(c)
    pay, chg = meta.get("payment"), meta.get("change")
    if pay is not None and chg is not None and tot is not None and pay.ok and chg.ok and tot.ok:
        out.append({"check": "payment_minus_change", "status": "consistent" if abs(pay.value - chg.value - tot.value) <= tol
                    else "inconsistent", "expected": tot.value, "observed": round(pay.value - chg.value, 4)})
    return out


def _subsets(xs, limit: int = 3):
    """Every subset of the flexible discounts (all of them excluded first); beyond `limit`, only 'none applied'."""
    if len(xs) > limit:
        return [()]
    return [c for r in range(len(xs) + 1) for c in combinations(xs, r)]


def _settle_discounts(items, adjustments, checks) -> list[str]:
    """Final meaning of each flexible discount from the checks' hits; returns the undetermined ones."""
    undetermined = []

    def decide(hits, key):
        inc = {key in h for h in hits} if hits else set()
        if len(inc) == 1:
            return ("adjustment" if inc.pop() else "informational"), "arithmetic"
        return "informational", "undetermined"
    sub = next((c for c in checks if c["check"] == "subtotal_adjustments_total"), None)
    for k, a in enumerate(adjustments):
        if a.ok and a.flexible:
            a.semantics, a.decided_by = decide(sub.get("flexible_applied") if sub else None, k)
            if a.decided_by == "undetermined":
                undetermined.append(a.row_id or f"adjustment {k}")
    isum = next((c for c in checks if c["check"] == "items_sum"), None)
    for it in items:
        for k, d in enumerate(it["discounts"]):
            if d.get("flexible"):
                d["semantics"], d["decided_by"] = decide(isum.get("flexible_applied") if isum else None,
                                                         f"{it['item_id']}:{k}")
                if d["decided_by"] == "undetermined":
                    undetermined.append(d["row_id"])
    return undetermined


def _n_consistent(checks) -> int:
    return sum(c["status"] == "consistent" for c in checks)


def _local(items, style):
    """Each item's own arithmetic picks among its readings when exactly that pick makes it consistent."""
    for it in items:
        n = it["_n"]
        if n["q"] is None or not (n["up"].ok and n["total"].ok) or _item_ok(n["q"], n["up"], n["total"], style):
            continue
        sols = _item_solutions(n["q"], n["up"], n["total"], style)
        if sols:  # prefer the solution that keeps the most fields at their current choice
            i, j = max(sols, key=lambda s: (s[0] == n["up"].choice) + (s[1] == n["total"].choice))
            n["up"].choice, n["total"].choice = i, j


def resolve(items: list[dict], meta: dict, adjustments: list[Field], style: str) -> dict:
    """Choose readings, verify fields, and return the receipt-level consistency report. Items and meta hold Field
    objects in it['_n'] and meta[...]; parser.py writes the results back."""
    scopes = {"items": [f for it in items for f in (it["_n"]["up"], it["_n"]["total"]) if f.ok],
              "summary": [f for f in meta.values() if f.ok] + [a for a in adjustments if a.ok]}
    fields = scopes["items"] + scopes["summary"]
    ev = {s: prefix_evidence([f.text for f in fs if f.text], style) for s, fs in scopes.items()}
    pooled = prefix_evidence([f.text for fs in scopes.values() for f in fs if f.text], style)
    for e in ev.values():  # a section with few amounts may lean on the receipt-wide pattern, never the reverse
        e["p_section"] = e["p_value"]
        if e["lookalike_leading"]:
            e["p_value"] = min(e["p_value"], pooled["p_value"])
    possible = {s: any(f.prefix_index() is not None for f in fs) for s, fs in scopes.items()}

    def score(combo):  # combo: {scope: prefix?}
        for s_, fs in scopes.items():
            for f in fs:
                f.set_hypothesis(combo[s_])
        _local(items, style)
        return _n_consistent(run_checks(items, meta, adjustments, style))

    # A receipt may print the currency sign on every amount or only on some lines (often the totals), so the
    # decision is made per section (item lines, summary lines), each with its own digit statistics, while the
    # arithmetic that judges it is shared.
    combos = [{"items": a, "summary": b} for a in (False, True) for b in (False, True)
              if (possible["items"] or not a) and (possible["summary"] or not b)]
    S = {(c["items"], c["summary"]): score(c) for c in combos}

    def accepted(scope, combo):
        other = dict(combo, **{scope: False})
        gain = S[(combo["items"], combo["summary"])] - S[(other["items"], other["summary"])]
        p = ev[scope]["p_value"]
        return (p < 1e-3 and gain >= 0) or (p < 0.05 and gain > 0) or gain >= 2, gain

    best = {"items": False, "summary": False}
    def rank(c):  # most relations satisfied; on a tie, agreement with strong digit statistics; then fewer changes
        agree = sum(c[sc] == (ev[sc]["p_value"] < 1e-3) for sc in scopes)
        return S[(c["items"], c["summary"])], agree, -(c["items"] + c["summary"])
    for c in sorted(combos, key=rank, reverse=True):
        if all(accepted(sc, c)[0] for sc in ("items", "summary") if c[sc]):
            best = c
            break
    decisions = {}
    for sc in scopes:
        if not possible[sc]:
            decisions[sc] = "not_applicable"
        elif best[sc]:
            decisions[sc] = "currency_prefix"
        else:
            trial = dict(best, **{sc: True})
            gain = S.get((trial["items"], trial["summary"]), -1) - S[(best["items"], best["summary"])]
            decisions[sc] = "undecided" if ev[sc]["p_value"] < 0.05 and gain == 0 else "as_read"
    order = ("currency_prefix", "undecided", "as_read", "not_applicable")
    decision = next(d for d in order if d in decisions.values())
    for sc, fs in scopes.items():
        for f in fs:
            f.set_hypothesis(decisions[sc] == "currency_prefix")
            if f.prefix_index() is None:
                continue
            for i, r in enumerate(f.readings):
                if i != f.choice:
                    f.rejected[i] = ("a leading 'S' before an amount is read as the currency sign" if r.kind == "lookalike"
                                     else f"{sc} lines: OCR reads the printed currency sign as a digit"
                                     if decisions[sc] == "currency_prefix" else f"{sc} lines: no currency sign misread")
            if decisions[sc] == "undecided" and f.readings[f.prefix_index()].value != f.readings[0].value:
                f.ambiguous = True  # (a leading 'S' reads the same either way)
    scores = {"as_read": S[(False, False)], "currency_prefix": max(S.values())}
    ev_all = {**pooled, "by_section": ev}
    _local(items, style)

    # single-digit repairs: only when the item's own arithmetic AND the receipt sum agree on the same value
    checks = run_checks(items, meta, adjustments, style)
    sum_check = next((c for c in checks if c["check"] == "items_sum"), None)
    for it in items:
        n = it["_n"]
        if n["q"] is None or not (n["up"].ok and n["total"].ok) or _item_ok(n["q"], n["up"], n["total"], style) \
                or style != "decimal":
            continue
        exp = round(n["q"] * n["up"].value, 2)
        cands = {round(v.value, 2): v for v in digit_variants(n["total"].reading)
                 if abs(n["q"] * n["up"].value - v.value) <= tolerance(style)}
        up_c = {round(v.value, 2): v for v in digit_variants(n["up"].reading)
                if abs(n["q"] * v.value - n["total"].value) <= tolerance(style)}
        note = None
        if len(cands) == 1 and not up_c:
            (val, rd), = cands.items()
            closes = sum_check is not None and sum_check["status"] == "inconsistent" and it["status"] == "item" and \
                abs(sum_check["residual"] - (n["total"].value - val)) <= tolerance(style)
            if closes:
                n["total"].readings.append(rd)
                n["total"].rejected[n["total"].choice] = (f"weight x unit price gives {exp:g} and the receipt sum "
                                                          f"matches the subtotal only with {val:g}")
                n["total"].choice = len(n["total"].readings) - 1
                n["total"].adopted_digit = True
                n["total"].evidence.append("two independent relations (quantity x unit price, items sum) agree")
                checks = run_checks(items, meta, adjustments, style)
                sum_check = next((c for c in checks if c["check"] == "items_sum"), None)
                continue
            note = f"weight/count x unit price gives {exp:g}; a one-digit misread of the total ({val:g}) would fit"
        elif cands or up_c:
            note = f"weight/count x unit price gives {exp:g}; more than one one-digit misread would fit"
        if note:
            n["total"].evidence.append(note)
            n["total"].ambiguous = True

    checks = run_checks(items, meta, adjustments, style)
    undetermined = _settle_discounts(items, adjustments, checks)
    for c in checks:
        if c["status"] != "consistent":
            continue
        if c["check"] == "quantity_x_unit_price":
            it = next(i for i in items if i["item_id"] == c["item_id"])
            it["_n"]["up"].verified_by.append("quantity_x_unit_price")
            it["_n"]["total"].verified_by.append("quantity_x_unit_price")
        elif c["check"] == "items_sum":
            for it in items:
                if it["status"] == "item" and it["_n"]["total"].ok:
                    it["_n"]["total"].verified_by.append("items_sum")
            meta[c["reference"]].verified_by.append("items_sum")
        elif c["check"] == "subtotal_adjustments_total":
            for k in ("subtotal", "total", "tax"):
                if k in meta and meta[k].ok:
                    meta[k].verified_by.append("subtotal_adjustments_total")
            for a in adjustments:
                if a.ok and a.semantics != "informational":
                    a.verified_by.append("subtotal_adjustments_total")
        elif c["check"] == "payment_minus_change":
            for k in ("payment", "change", "total"):
                meta[k].verified_by.append("payment_minus_change")
    suspects = _localize(items, checks, style)
    ambiguous = sum(f.ambiguous for f in fields)
    return {"suspects": suspects, "ambiguous_fields": ambiguous, "discounts_undetermined": undetermined, "currency_prefix": {**ev_all, "decision": decision, "by_section_decision": decisions,
                                "checks_consistent": {"as_read": scores["as_read"], "best": scores["currency_prefix"],
                                                      "by_combination": {f"items={a},summary={b}": v for (a, b), v in S.items()}}},
            "checks": checks}


def _localize(items, checks, style) -> dict:
    """When the line totals do not add up to the printed subtotal, the items that alone would explain the gap:
    the gap equals the item's total (an extra or duplicated line) or the difference between its readings (a misread
    price). Reported only when at most two items explain it; otherwise the gap is not attributable."""
    c = next((c for c in checks if c["check"] == "items_sum" and c["status"] == "inconsistent"), None)
    if c is None:
        return {}
    r, tol, out = c["residual"], tolerance(style), {}
    for it in items:
        t = it["_n"]["total"]
        if it["status"] != "item" or not t.ok or t.verified_by:
            continue
        if abs(t.value - r) <= tol:
            out[it["item_id"]] = f"the receipt adds up if this line ({t.value:g}) is not a purchase"
        for k, a in enumerate(t.readings):
            if k != t.choice and abs((t.value - a.value) - r) <= tol:
                out[it["item_id"]] = f"the receipt adds up if this price is read as {a.value:g}"
    return out if len(out) <= 2 else {}
