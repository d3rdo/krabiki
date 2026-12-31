#!/usr/bin/env python3
"""Write-PoC preflight (T3.0): check rw.token, GET /user, fresh pre-wipe snapshot.

Read-only towards the API.  The token is never printed; only its file mode and
size are reported.  The snapshot goes to ``snapshots/<UTC date>-prewipe/``
(git-ignored).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from krabiki.api import DEFAULT_WRITE_TOKEN_PATH, WaniKaniClient, load_write_token  # noqa: E402
from krabiki.preflight import check_token_file, fetch_prewipe_snapshot  # noqa: E402
from krabiki.snapshot import utc_today  # noqa: E402


def _public_user(user: dict | None) -> dict:
    """Subscription facts only (same fields as snapshot.main); no account id."""
    sub = (user or {}).get("subscription") or {}
    return {
        "subscription": {
            k: sub.get(k) for k in ("active", "type", "max_level_granted")
        },
    }


def _public_comparison(comparison: dict | None) -> dict:
    """Comparison without account ids (``same_account`` stays truthful)."""
    out = dict(comparison or {})
    if out.get("previous_account_id") is not None:
        out["previous_account_id"] = "[local]"
    else:
        out.pop("previous_account_id", None)
    return out


def public_meta_payload(out: Path, meta: dict) -> dict:
    return {
        "out": str(out),
        "generated_at": meta["generated_at"],
        "user": _public_user(meta.get("user")),
        "counts": meta["counts"],
        "comparison": _public_comparison(meta.get("comparison")),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--token-file", type=Path, default=DEFAULT_WRITE_TOKEN_PATH)
    parser.add_argument("--out", type=Path, default=None, help="default: snapshots/<UTC date>-prewipe")
    parser.add_argument("--previous", type=Path, default=None, help="snapshot to compare with")
    parser.add_argument("--overwrite", action="store_true", help="allow overwriting an existing prewipe dir")
    args = parser.parse_args(argv)

    token_file = args.token_file.expanduser()
    token_info = check_token_file(token_file)
    print(json.dumps({"token_file": token_info}, ensure_ascii=False, indent=2))
    if not token_info.get("exists"):
        print(f"ERROR: write token not found: {token_file}", file=sys.stderr)
        return 2
    if not token_info.get("permissions_ok"):
        print("ERROR: unsafe token file permissions; fix chmod 600 first", file=sys.stderr)
        return 2

    out = args.out or (ROOT / "snapshots" / f"{utc_today()}-prewipe")
    if not out.is_absolute():
        out = ROOT / out
    token = load_write_token(token_file)
    with WaniKaniClient(token) as client:
        meta = fetch_prewipe_snapshot(
            client, out, token=token, previous_dir=args.previous, overwrite=args.overwrite
        )
    # Never echo the account id to the terminal (same rule as snapshot.main).
    print(json.dumps(public_meta_payload(out, meta), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
