#!/usr/bin/env python3
"""Build a shortlist for every visible WaniKani subject (T2.3).

Reads the Phase 1 normalized snapshot (read-only) and writes shortlists JSONL
to ``raw/derived/`` (local, outside git).  Prints class/reason statistics.
"""

from __future__ import annotations

import argparse
import collections
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from krabiki.matching import (  # noqa: E402
    KolobokStore,
    iter_subjects,
    match_subject,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--subjects",
        default=str(ROOT / "snapshots/2026-12-30/subjects.normalized.jsonl"),
    )
    parser.add_argument(
        "--db",
        default=str(ROOT / "raw/derived/kolobok-v1.0.1/kolobok.sqlite"),
    )
    parser.add_argument(
        "--out",
        default=str(ROOT / "raw/derived/kolobok-v1.0.1/shortlists-visible.jsonl"),
    )
    parser.add_argument(
        "--summary",
        default=str(ROOT / "raw/derived/kolobok-v1.0.1/shortlists-summary.json"),
    )
    args = parser.parse_args()

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    by_class: collections.Counter[str] = collections.Counter()
    by_object_class: collections.Counter[str] = collections.Counter()
    reasons: collections.Counter[str] = collections.Counter()
    first_match: collections.Counter[str] = collections.Counter()
    total = 0

    with KolobokStore(args.db) as store, open(
        out_path, "w", encoding="utf-8"
    ) as handle:
        for record in iter_subjects(args.subjects):
            if record.get("hidden_at") is not None:
                continue
            result = match_subject(store, record)
            total += 1
            handle.write(
                json.dumps(result, ensure_ascii=False, separators=(",", ":")) + "\n"
            )
            by_class[result["class"]] += 1
            by_object_class[f"{result['object']}:{result['class']}"] += 1
            for reason in result["reasons"]:
                reasons[reason] += 1
            if result["candidates"]:
                first_match[result["candidates"][0]["match_type"]] += 1
            else:
                first_match["none"] += 1

    summary = {
        "subjects": total,
        "elapsed_s": round(time.time() - t0, 2),
        "by_class": dict(by_class),
        "by_object_class": dict(sorted(by_object_class.items())),
        "reasons": dict(sorted(reasons.items(), key=lambda x: (-x[1], x[0]))),
        "first_candidate_match_type": dict(
            sorted(first_match.items(), key=lambda x: (-x[1], x[0]))
        ),
        "shortlists_file": str(out_path),
    }
    Path(args.summary).write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
