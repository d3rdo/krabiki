#!/usr/bin/env python3
"""Build local Kolobok Rich derived data (T2.1) and the SQLite index (T2.2).

Raw and derived dictionary files live under ``raw/`` (ignored by git).
Example:
    python tools/build_kolobok.py \
      --zip raw/kolobok/v1.0.1/jp-ru-kolobok-400k-v1.0.1-yomitan.zip \
      --out raw/derived/kolobok-v1.0.1
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from krabiki.kolobok import (  # noqa: E402
    SOURCE_FILE,
    SOURCE_SHA256,
    build_derived,
    file_sha256,
)
from krabiki.matching import KolobokStore, build_sqlite_store  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--zip",
        default=str(ROOT / "raw/kolobok/v1.0.1" / SOURCE_FILE),
        help="path to the Rich Yomitan zip (v1.0.1)",
    )
    parser.add_argument(
        "--out",
        default=str(ROOT / "raw/derived/kolobok-v1.0.1"),
        help="output directory for derived JSONL + SQLite",
    )
    parser.add_argument(
        "--skip-sha-check",
        action="store_true",
        help="allow another zip (for local experiments only)",
    )
    args = parser.parse_args()

    zip_path = Path(args.zip)
    if not zip_path.exists():
        print(f"missing zip: {zip_path}", file=sys.stderr)
        return 2
    digest = file_sha256(zip_path)
    print(f"zip: {zip_path.name} ({zip_path.stat().st_size} bytes)")
    print(f"sha256: {digest}")
    if zip_path.name == SOURCE_FILE and digest != SOURCE_SHA256:
        print("ERROR: SHA-256 does not match v1.0.1", file=sys.stderr)
        return 2

    t0 = time.time()
    manifest = build_derived(
        zip_path, args.out, verify_sha256=not args.skip_sha_check
    )
    print(f"derived JSONL written in {time.time() - t0:.1f}s")
    print(json.dumps(manifest["counts"], ensure_ascii=False, indent=2))

    t0 = time.time()
    db_path = build_sqlite_store(args.out)
    print(f"sqlite built in {time.time() - t0:.1f}s: {db_path}")
    with KolobokStore(db_path) as store:
        print("sqlite counts:", store.stats())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
