#!/usr/bin/env python3
"""Prepare dry-run generation requests for the PoC sample (T2.5).

Dry-run only: no API key is read, no network call is made.  Paid execution
waits for the owner's approval of provider, key location and budget.

Example:
    python tools/run_llm.py --model gpt-5-mini --pricing batch
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from krabiki.llm import (  # noqa: E402
    PRICES,
    load_shortlists,
    write_generation_requests,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--shortlists",
        default=str(ROOT / "raw/derived/kolobok-v1.0.1/shortlists-visible.jsonl"),
    )
    parser.add_argument(
        "--sample",
        default=str(ROOT / "docs/poc/poc-sample.json"),
        help="PoC sample JSON (only the sample subjects are requested)",
    )
    parser.add_argument(
        "--golden",
        action="store_true",
        help="prepare requests only for the golden-set records",
    )
    parser.add_argument(
        "--golden-file", default=str(ROOT / "docs/poc/golden-set.json")
    )
    parser.add_argument(
        "--out", default=str(ROOT / "raw/llm/poc-generation-requests.jsonl")
    )
    parser.add_argument(
        "--manifest", default=str(ROOT / "raw/llm/poc-generation-manifest.json")
    )
    parser.add_argument("--model", default="gpt-5-mini")
    parser.add_argument("--pricing", choices=["standard", "batch"], default="batch")
    parser.add_argument(
        "--input-rate",
        type=float,
        default=None,
        help="override USD per 1M input tokens",
    )
    parser.add_argument(
        "--output-rate",
        type=float,
        default=None,
        help="override USD per 1M output tokens",
    )
    parser.add_argument(
        "--execute",
        action="store_true",
        help="refused until provider/key/budget are approved",
    )
    args = parser.parse_args()

    if args.execute:
        print(
            "ERROR: paid execution is not enabled in Phase 2 dry-run. "
            "Agree provider, key and budget with the owner first "
            "(see docs/linguistic-poc.md, open section «LLM»).",
            file=sys.stderr,
        )
        return 2

    prices = PRICES.get(args.model, {}).get(args.pricing)
    if args.input_rate is not None and args.output_rate is not None:
        input_rate, output_rate = args.input_rate, args.output_rate
    elif prices:
        input_rate, output_rate = prices
    else:
        print(
            f"ERROR: no reference prices for model {args.model!r}; "
            "pass --input-rate and --output-rate",
            file=sys.stderr,
        )
        return 2

    if args.golden:
        golden = json.loads(Path(args.golden_file).read_text(encoding="utf-8"))
        subject_ids = [int(rec["subject_id"]) for rec in golden["records"]]
    else:
        sample = json.loads(Path(args.sample).read_text(encoding="utf-8"))
        subject_ids = [int(rec["subject_id"]) for rec in sample["subjects"]]

    shortlists = load_shortlists(args.shortlists)
    missing = [sid for sid in subject_ids if sid not in shortlists]
    if missing:
        print(
            f"ERROR: {len(missing)} sample subjects have no shortlist "
            f"(e.g. {missing[:5]})",
            file=sys.stderr,
        )
        return 2

    summary = write_generation_requests(
        shortlists,
        subject_ids,
        args.out,
        model=args.model,
        input_rate=input_rate,
        output_rate=output_rate,
    )
    summary["pricing"] = args.pricing
    summary["sample_size"] = len(subject_ids)
    manifest_path = Path(args.manifest)
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
