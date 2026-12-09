"""Command line: python -m ocr.dataprep <command>   (run from backend/, venv active)

  sroie | cord | uniquedata   prepare one dataset (images -> data/, records -> annotations/)
  benchmarks                  sroie + cord
  all                         sroie + cord + uniquedata
  self                        finalise hand-labelled receipts and packaging photos
  verify                      check schema, files, manifests and split integrity (exit 1 on errors)

  --reselect                  ignore the frozen manifest and select again. Only do this
                              before anyone has looked at test samples to build parsers.
"""

from __future__ import annotations

import argparse
import json
import sys

from . import cord, hf_benchmark, selfcollected, sroie, uniquedata, verify


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m ocr.dataprep", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["sroie", "cord", "uniquedata", "benchmarks", "all", "self", "verify"])
    ap.add_argument("--reselect", action="store_true")
    ap.add_argument("--json", action="store_true", help="verify: print the full report as JSON")
    a = ap.parse_args(argv)

    todo = {"sroie": ["sroie"], "cord": ["cord"], "uniquedata": ["uniquedata"], "benchmarks": ["sroie", "cord"],
            "all": ["sroie", "cord", "uniquedata"]}.get(a.command, [])
    for name in todo:
        if name == "uniquedata":
            uniquedata.prepare(reselect=a.reselect)
        else:
            hf_benchmark.prepare({"sroie": sroie.SPEC, "cord": cord.SPEC}[name], reselect=a.reselect)
    if a.command == "self":
        for kind_dir in ("receipts", "packaging"):
            selfcollected.finalize(kind_dir)
    if a.command in ("verify", "all", "self") or todo:
        rep = verify.verify()
        if a.json:
            print(json.dumps(rep, indent=2, default=str))
        else:
            print(f"\nverify: {rep['records']} records, {len(rep['errors'])} errors, {len(rep['warnings'])} warnings")
            for k, v in rep["summary"].items():
                print(f"  {k:<22} dev={v['dev']:<3} test={v['test']:<3} groups={v['groups']:<3} layers={v['layers']}")
            for e in rep["errors"]:
                print(f"  ERROR   {e}")
            for w in rep["warnings"]:
                print(f"  warning {w}")
            for p in rep["review_pairs"]:
                print(f"  review  {p['a']} ~ {p['b']} (dhash distance {p['dhash_distance']}): glance at both images")
        return 0 if rep["ok"] else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
