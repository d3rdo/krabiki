#!/usr/bin/env python3
"""Build the public release (dataset.json, manifest.json, SHA256SUMS) from editing records."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from krabiki.dataset import manifest_sources_from_lock  # noqa: E402
from collections import Counter  # noqa: E402
from krabiki.editing import build_release, load_editing, load_overrides  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--editing", default=str(ROOT / "raw" / "editing" / "editing.jsonl"))
    parser.add_argument("--overrides", default=str(ROOT / "data" / "overrides.jsonl"))
    parser.add_argument("--out", default=str(ROOT))
    parser.add_argument("--dataset-version", required=True)
    parser.add_argument("--source-snapshot-at", default="2026-12-30T12:20:41Z")
    parser.add_argument("--generated-at", default=None)
    parser.add_argument("--lock", default=str(ROOT / "sources.lock.json"))
    parser.add_argument("--expected-count", type=int, default=9431)
    parser.add_argument("--changelog", required=True)
    args = parser.parse_args(argv)

    records = load_editing(args.editing)
    overrides = load_overrides(args.overrides) if Path(args.overrides).exists() else []
    sources = manifest_sources_from_lock(args.lock)
    counts = dict(sorted(Counter(r.get("subject_type") for r in records).items()))
    report = build_release(
        records,
        overrides,
        out_dir=args.out,
        dataset_version=args.dataset_version,
        manifest_sources=sources,
        source_snapshot_at=args.source_snapshot_at,
        generated_at=args.generated_at,
        changelog=args.changelog,
        counts=counts,
        expected_count=args.expected_count,
    )
    summary = {k: v for k, v in report.items() if k != "manifest"}
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
