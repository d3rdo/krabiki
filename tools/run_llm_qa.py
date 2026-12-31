#!/usr/bin/env python3
"""Prepare dry-run independent QA requests from generated answers (T2.6).

No network call, no key.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from krabiki.llm import PRICES, load_shortlists, write_qa_requests  # noqa: E402
from krabiki.validate import load_records  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--shortlists",
        default=str(ROOT / "raw/derived/kolobok-v1.0.1/shortlists-visible.jsonl"),
    )
    parser.add_argument(
        "--predictions",
        required=True,
        help="generation outputs JSON/JSONL with subject_id and answer_ru",
    )
    parser.add_argument(
        "--out", default=str(ROOT / "raw/llm/poc-qa-requests.jsonl")
    )
    parser.add_argument(
        "--manifest", default=str(ROOT / "raw/llm/poc-qa-manifest.json")
    )
    parser.add_argument("--model", default="gpt-5-mini")
    parser.add_argument("--pricing", choices=["standard", "batch"], default="batch")
    parser.add_argument("--input-rate", type=float, default=None)
    parser.add_argument("--output-rate", type=float, default=None)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()

    if args.execute:
        print(
            "ERROR: paid execution is disabled in Phase 2 dry-run; "
            "confirm provider/key/budget first.",
            file=sys.stderr,
        )
        return 2

    prices = PRICES.get(args.model, {}).get(args.pricing)
    if args.input_rate is not None and args.output_rate is not None:
        input_rate, output_rate = args.input_rate, args.output_rate
    elif prices:
        input_rate, output_rate = prices
    else:
        print(f"ERROR: unknown prices for {args.model}; pass rates", file=sys.stderr)
        return 2

    predictions = load_records(args.predictions)
    shortlists = load_shortlists(args.shortlists)
    predictions = [p for p in predictions if int(p.get("subject_id", -1)) in shortlists]
    if not predictions:
        print("ERROR: no predictions with known subject_id", file=sys.stderr)
        return 2

    summary = write_qa_requests(
        shortlists,
        predictions,
        args.out,
        model=args.model,
        input_rate=input_rate,
        output_rate=output_rate,
    )
    summary["pricing"] = args.pricing
    manifest_path = Path(args.manifest)
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
