#!/usr/bin/env python3
"""Automatic validator for generated answers (§7.3)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from krabiki.validate import (  # noqa: E402
    ValidationConfig,
    load_records,
    validate_generation_outputs,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--answers", required=True)
    parser.add_argument(
        "--ids",
        default=None,
        help="optional sample/golden JSON whose subject ids are expected",
    )
    parser.add_argument("--out", default=None)
    parser.add_argument("--max-answers", type=int, default=4)
    parser.add_argument("--allow-cjk", action="store_true")
    args = parser.parse_args()

    records = load_records(args.answers)
    expected_ids = None
    if args.ids:
        data = json.loads(Path(args.ids).read_text(encoding="utf-8"))
        items = data.get("subjects") or data.get("records") or []
        expected_ids = [int(x["subject_id"]) for x in items]
    cfg = ValidationConfig(max_answers=args.max_answers, allow_cjk=args.allow_cjk)
    report = validate_generation_outputs(records, expected_ids, cfg)
    if args.out:
        Path(args.out).write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    print(
        json.dumps(
            {k: v for k, v in report.items() if k != "per_record"},
            ensure_ascii=False,
            indent=2,
        )
    )
    if not report["valid"]:
        for rec in report["per_record"]:
            if rec["errors"]:
                print(f"subject {rec['subject_id']}:", file=sys.stderr)
                for issue in rec["issues"]:
                    if issue["severity"] == "error":
                        print("  ", issue, file=sys.stderr)
    return 0 if report["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
