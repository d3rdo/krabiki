#!/usr/bin/env python3
"""Evaluate generated answers against the filled golden set.

Reports structural validity, automatic overlap metrics and (if QA results are
provided) the QA acceptability rate.  Without QA results, ``acceptable_rate``
uses the conservative ``strict_set_proxy``.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from krabiki.validate import (  # noqa: E402
    evaluate_golden,
    load_records,
    validate_generation_outputs,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--golden", default=str(ROOT / "docs/poc/golden-set.json")
    )
    parser.add_argument("--predictions", required=True)
    parser.add_argument(
        "--qa",
        default=None,
        help="optional QA verdicts JSON/JSONL with subject_id, acceptable, ...",
    )
    parser.add_argument(
        "--out", default=str(ROOT / "raw/results/poc-eval-report.json")
    )
    parser.add_argument("--threshold", type=float, default=0.95)
    parser.add_argument("--fail-below", action="store_true")
    args = parser.parse_args()

    golden = json.loads(Path(args.golden).read_text(encoding="utf-8"))
    predictions = load_records(args.predictions)
    qa_results = None
    if args.qa:
        qa_results = {
            int(r["subject_id"]): r for r in load_records(args.qa)
        }
    evaluation = evaluate_golden(golden, predictions, qa_results=qa_results)
    validation = validate_generation_outputs(
        predictions,
        [int(r["subject_id"]) for r in golden["records"]],
    )
    report = {
        "golden_file": args.golden,
        "predictions_file": args.predictions,
        "qa_file": args.qa,
        "evaluation": evaluation["summary"],
        "validation": {
            k: v for k, v in validation.items() if k != "per_record"
        },
        "records": evaluation["records"],
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(evaluation["summary"], ensure_ascii=False, indent=2))
    print(
        json.dumps(
            {k: v for k, v in validation.items() if k != "per_record"},
            ensure_ascii=False,
            indent=2,
        )
    )
    print("report:", out)
    if evaluation["summary"]["golden_answered"] == 0:
        print("NOTE: golden answers are not filled yet; nothing to evaluate.")
        return 0
    if args.fail_below and evaluation["summary"]["acceptable_rate"] < args.threshold:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
