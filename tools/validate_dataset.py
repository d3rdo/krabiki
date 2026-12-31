#!/usr/bin/env python3
"""Release validator for dataset.json + manifest.json (data-schema.md §7)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from krabiki.dataset import validate_release  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", default=str(ROOT / "dataset.json"))
    parser.add_argument("--manifest", default=str(ROOT / "manifest.json"))
    parser.add_argument("--overrides", default=str(ROOT / "data" / "overrides.jsonl"))
    parser.add_argument("--expected-count", type=int, default=9431)
    parser.add_argument("--out", default=None)
    args = parser.parse_args(argv)
    report = validate_release(
        args.dataset,
        args.manifest,
        overrides_path=args.overrides if Path(args.overrides).exists() else None,
        expected_count=args.expected_count,
    )
    if args.out:
        Path(args.out).write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    summary = {
        "valid": report["valid"],
        "errors": report["errors"],
        "warnings": report["warnings"],
        "subject_count": report["subject_count"],
        "sha256": report["sha256"],
        "license": report["license"],
        "dataset_version": report["dataset_version"],
        "by_answer_count": report["by_answer_count"],
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if report["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
