"""Write-PoC preflight: token file permissions and a fresh pre-wipe snapshot.

Everything here is read-only towards the WaniKani API.  The snapshot goes to
``snapshots/<date>-prewipe/`` (git-ignored) and contains ``id``, ``subject_id``,
``meaning_synonyms`` in original order, ``meaning_note``, ``reading_note`` and
``data_updated_at`` (plus raw API objects).  The token never appears in any
artifact.
"""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path
from typing import Any

from .api import API_BASE_URL, API_REVISION, WaniKaniClient, load_token
from .snapshot import (
    assert_no_token,
    build_study_materials_stats,
    file_info,
    normalize_study_material,
    rate_limit_headers,
    utc_now,
    utc_today,
    write_json,
    write_jsonl,
)
from .writer import Material, material_from_normalized


def check_token_file(path: str | os.PathLike[str]) -> dict[str, Any]:
    """Inspect a token file without ever reading or printing its contents."""
    p = Path(path).expanduser()
    info: dict[str, Any] = {"path": str(p), "exists": p.exists()}
    warnings: list[str] = []
    if not p.exists():
        info.update({"permissions_ok": False, "warnings": ["token file not found"]})
        return info
    st = p.stat()
    info["is_file"] = stat.S_ISREG(st.st_mode)
    info["mode"] = oct(st.st_mode & 0o777)
    info["bytes"] = st.st_size
    info["owned_by_current_user"] = st.st_uid == os.getuid()
    info["permissions_ok"] = bool(
        info["is_file"] and (st.st_mode & 0o077) == 0 and info["owned_by_current_user"]
    )
    if not info["permissions_ok"]:
        warnings.append("token file must be a regular file chmod 600 owned by the current user")
    parent = p.parent
    if parent.exists():
        pst = parent.stat()
        info["parent_mode"] = oct(pst.st_mode & 0o777)
        info["parent_permissions_ok"] = (pst.st_mode & 0o077) == 0
        if not info["parent_permissions_ok"]:
            warnings.append("token directory should be chmod 700")
    info["warnings"] = warnings
    return info


def _load_normalized(path: Path) -> dict[int, dict[str, Any]]:
    result: dict[int, dict[str, Any]] = {}
    if not path.exists():
        return result
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            result[int(row["id"])] = row
    return result


def compare_materials(
    previous: dict[int, dict[str, Any]], current: dict[int, dict[str, Any]]
) -> dict[str, Any]:
    """Diff two normalized study-material maps (ids, arrays, notes, timestamps)."""
    prev_ids = set(previous)
    cur_ids = set(current)
    added = sorted(cur_ids - prev_ids)
    removed = sorted(prev_ids - cur_ids)
    changed: list[dict[str, Any]] = []
    for mid in sorted(prev_ids & cur_ids):
        a, b = previous[mid], current[mid]
        fields = [
            f
            for f in ("meaning_synonyms", "meaning_note", "reading_note", "data_updated_at")
            if a.get(f) != b.get(f)
        ]
        if fields:
            changed.append(
                {
                    "id": mid,
                    "subject_id": b.get("subject_id"),
                    "fields": fields,
                    "before": {f: a.get(f) for f in fields},
                    "after": {f: b.get(f) for f in fields},
                }
            )
    return {
        "added_ids": added,
        "removed_ids": removed,
        "changed": changed,
        "changed_ids": [c["id"] for c in changed],
        "unchanged": not added and not removed and not changed,
    }


def _find_default_previous(snapshots_root: Path, out_dir: Path) -> Path | None:
    candidates = [
        p
        for p in snapshots_root.iterdir()
        if p.is_dir() and p != out_dir and (p / "study_materials.normalized.jsonl").exists()
    ] if snapshots_root.exists() else []
    # Prefer a regular dated snapshot (not another *-prewipe one).
    regular = [p for p in candidates if not p.name.endswith("-prewipe")]
    pool = regular or candidates
    pool.sort(key=lambda p: p.name)
    return pool[-1] if pool else None


def fetch_prewipe_snapshot(
    client: WaniKaniClient,
    out_dir: str | os.PathLike[str],
    *,
    token: str | None = None,
    previous_dir: str | os.PathLike[str] | None = None,
    overwrite: bool = False,
) -> dict[str, Any]:
    """Fetch /user + all study materials and write a fresh pre-wipe snapshot."""
    out = Path(out_dir)
    if (out / "meta.json").exists() and not overwrite:
        raise FileExistsError(
            f"Snapshot already exists: {out} (refusing to overwrite the pre-write snapshot)"
        )
    out.mkdir(parents=True, exist_ok=True)
    try:
        out.chmod(0o700)  # personal notes + account id live here
    except OSError:
        pass
    generated_at = utc_now()
    snapshot_date = utc_today()

    user_response = client.request("GET", "/user")
    user_payload = user_response.json()
    user_data = user_payload.get("data") or {}
    sub = user_data.get("subscription") or {}
    account_id = user_data.get("id")
    user_rate_headers = rate_limit_headers(user_response.headers)
    if not account_id:
        raise ValueError("GET /user returned no account id")

    material_items: list[dict[str, Any]] = []
    pages = 0
    total_count: int | None = None
    data_updated_at: str | None = None
    rate_headers: dict[str, str] = {}
    seen: set[int] = set()
    for page in client.iter_pages("/study_materials", params={"per_page": 500}):
        pages += 1
        rate_headers.update(page.rate_limit_headers)
        if total_count is None:
            total_count = page.total_count
            data_updated_at = page.data_updated_at
        for item in page.data:
            mid = item.get("id")
            if mid in seen:
                raise RuntimeError(f"Duplicate study material id in API response: {mid}")
            seen.add(mid)
            material_items.append(item)

    raw_path = out / "study_materials.raw.jsonl"
    n_raw = write_jsonl(raw_path, material_items)
    normalized = [normalize_study_material(item) for item in material_items]
    norm_path = out / "study_materials.normalized.jsonl"
    n_norm = write_jsonl(norm_path, normalized)

    materials = [material_from_normalized(row) for row in normalized]
    stats = build_study_materials_stats(
        [dict(row) for row in normalized],
        total_count=total_count,
        data_updated_at=data_updated_at,
        page_count=pages,
    )
    stats["date"] = snapshot_date
    stats["files"] = {
        "study_materials.raw.jsonl": file_info(raw_path, lines=n_raw),
        "study_materials.normalized.jsonl": file_info(norm_path, lines=n_norm),
    }
    stats["hidden_materials"] = sum(1 for m in materials if m.hidden)
    stats["max_synonyms_in_one_record"] = max((len(m.synonyms) for m in materials), default=0)
    stats["records_with_reading_note"] = sum(1 for m in materials if m.reading_note)
    stats["records_with_meaning_note"] = sum(1 for m in materials if m.meaning_note)
    write_json(out / "study_materials.stats.json", stats)

    # Compare to the previous (regular) snapshot when available.
    previous_path = (
        Path(previous_dir)
        if previous_dir is not None
        else _find_default_previous(out.parent, out)
    )
    comparison: dict[str, Any] = {"previous_snapshot": str(previous_path) if previous_path else None}
    if previous_path is not None and (previous_path / "study_materials.normalized.jsonl").exists():
        prev_meta_path = previous_path / "meta.json"
        prev_account_id = None
        if prev_meta_path.exists():
            prev_meta = json.loads(prev_meta_path.read_text(encoding="utf-8"))
            prev_account_id = ((prev_meta.get("user") or {}).get("id"))
        prev_norm = _load_normalized(previous_path / "study_materials.normalized.jsonl")
        cur_norm = {int(row["id"]): row for row in normalized}
        diff = compare_materials(prev_norm, cur_norm)
        prev_stats_path = previous_path / "study_materials.stats.json"
        prev_stats = (
            json.loads(prev_stats_path.read_text(encoding="utf-8")) if prev_stats_path.exists() else {}
        )
        comparison.update(
            {
                "same_account": prev_account_id == account_id if prev_account_id else None,
                "previous_account_id": prev_account_id,
                "data_updated_at_previous": prev_stats.get("data_updated_at"),
                "data_updated_at_current": data_updated_at,
                "counts_previous": {
                    "fetched": prev_stats.get("fetched"),
                    "records_with_meaning_synonyms": prev_stats.get("records_with_meaning_synonyms"),
                    "records_with_notes": prev_stats.get("records_with_notes"),
                    "total_meaning_synonyms": prev_stats.get("total_meaning_synonyms"),
                },
                "counts_current": {
                    "fetched": len(normalized),
                    "records_with_meaning_synonyms": stats["records_with_meaning_synonyms"],
                    "records_with_notes": stats["records_with_notes"],
                    "total_meaning_synonyms": stats["total_meaning_synonyms"],
                },
                **diff,
            }
        )
        if prev_account_id and prev_account_id != account_id:
            raise RuntimeError(
                "Account id mismatch between the pre-wipe snapshot and the previous snapshot"
            )
    else:
        comparison.update({"unchanged": None, "note": "no previous snapshot found"})

    observed_any = bool(user_rate_headers or rate_headers)
    meta = {
        "snapshot_date": snapshot_date,
        "generated_at": generated_at,
        "kind": "prewipe",
        "api": {"base_url": API_BASE_URL, "revision": API_REVISION},
        "user": {
            "id": account_id,
            "data_updated_at": user_payload.get("data_updated_at"),
            "subscription": {
                "active": sub.get("active"),
                "type": sub.get("type"),
                "max_level_granted": sub.get("max_level_granted"),
                "period_ends_at": sub.get("period_ends_at"),
            },
        },
        "rate_limit_observation": {
            "observed_headers": {"user": user_rate_headers, "study_materials": rate_headers},
            "any_observed": observed_any,
        },
        "counts": {
            "fetched": len(normalized),
            "total_count_api": total_count,
            "counts_match": total_count == len(normalized) if total_count is not None else None,
            "pages": pages,
            "records_with_meaning_synonyms": stats["records_with_meaning_synonyms"],
            "records_with_notes": stats["records_with_notes"],
            "total_meaning_synonyms": stats["total_meaning_synonyms"],
            "hidden_materials": stats["hidden_materials"],
            "max_synonyms_in_one_record": stats["max_synonyms_in_one_record"],
            "records_with_reading_note": stats["records_with_reading_note"],
            "records_with_meaning_note": stats["records_with_meaning_note"],
        },
        "comparison": comparison,
        "files": {
            "study_materials.raw.jsonl": file_info(raw_path, lines=n_raw),
            "study_materials.normalized.jsonl": file_info(norm_path, lines=n_norm),
            "study_materials.stats.json": file_info(out / "study_materials.stats.json"),
        },
    }
    write_json(out / "meta.json", meta)
    if token is not None:
        assert_no_token(out, token)
    else:
        # The caller may not pass the token; still verify against the client's token.
        private_token = getattr(client, "_token", None)
        if private_token:
            assert_no_token(out, private_token)
    return meta


__all__ = [
    "Material",
    "check_token_file",
    "compare_materials",
    "fetch_prewipe_snapshot",
    "load_token",
]
