#!/usr/bin/env python3
"""Check the golden-set file (docs/poc/golden-set.json) for fill-in status."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from krabiki.validate import check_golden_file  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--golden", default=str(ROOT / "docs/poc/golden-set.json")
    )
    parser.add_argument("--out", default=None, help="optional JSON report path")
    args = parser.parse_args()
    golden = json.loads(Path(args.golden).read_text(encoding="utf-8"))
    report = check_golden_file(golden)
    if args.out:
        Path(args.out).write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    print(
        f"golden: total={report['total']} filled={report['filled']} "
        f"pending={report['pending']} subjects_with_errors={report['subjects_with_errors']}"
    )
    if report["issues_by_subject"]:
        print("errors:")
        for sid, issues in report["issues_by_subject"].items():
            print(f"  {sid}: {issues}")
    if report["warnings_by_subject"]:
        print("warnings:")
        for sid, issues in report["warnings_by_subject"].items():
            for issue in issues:
                print(f"  {sid}: {issue['code']}: {issue['message']}")
    print("complete:", report["complete"])
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
