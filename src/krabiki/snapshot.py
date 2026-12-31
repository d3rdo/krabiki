"""Official WaniKani snapshot (Phase 1, T1.2–T1.4).

Usage::

    python -m krabiki.snapshot [--out snapshots/2026-12-30] [--token-file PATH]

Writes (all local, ``snapshots/`` is git-ignored):

* ``meta.json`` — account id and subscription fields (no token);
* ``subjects.raw.jsonl`` — untouched subject objects from ``GET /v2/subjects``;
* ``subjects.normalized.jsonl`` — minimal fields (§5.1 of the report);
* ``subjects.stats.json`` — counters, SHA-256, reconciliation with the report;
* ``study_materials.raw.jsonl`` / ``study_materials.normalized.jsonl`` /
  ``study_materials.stats.json`` — the account's existing study materials.

The snapshot never contains the API token.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from .api import API_BASE_URL, API_REVISION, WaniKaniClient, load_token
from .baseline import REPORT_PUBLIC_LEVELS, REPORT_WHAT_YOU_GET

OBJECTS = ("radical", "kanji", "vocabulary", "kana_vocabulary")
RATE_LIMIT_PREFIX = "ratelimit-"


# -- small helpers -------------------------------------------------------------


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def utc_today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def rate_limit_headers(headers: Any) -> dict[str, str]:
    return {str(k): str(v) for k, v in headers.items() if str(k).lower().startswith(RATE_LIMIT_PREFIX)}


def file_info(path: Path, *, lines: int | None = None) -> dict[str, Any]:
    info: dict[str, Any] = {"sha256": sha256_file(path), "bytes": path.stat().st_size}
    if lines is not None:
        info["lines"] = lines
    return info


def _open_private(path: Path, newline: str | None = None) -> Any:
    """Open a snapshot artifact 0600 from creation (personal data lives here)."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    return os.fdopen(fd, "w", encoding="utf-8", newline=newline)


def write_jsonl(path: Path, rows: Iterable[dict[str, Any]]) -> int:
    """Write compact JSONL (UTF-8, ensure_ascii=False) and return the line count."""
    count = 0
    with _open_private(Path(path), newline="\n") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")))
            fh.write("\n")
            count += 1
    return count


def write_json(path: Path, payload: Any) -> None:
    with _open_private(Path(path)) as fh:
        fh.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


def assert_no_token(directory: Path, token: str) -> None:
    """Raise if the token appears in any file of the snapshot directory."""
    needle = token.encode("utf-8")
    for path in sorted(directory.rglob("*")):
        if path.is_file() and needle in path.read_bytes():
            raise RuntimeError(f"Token leaked into snapshot artifact: {path.name}")


# -- normalization ---------------------------------------------------------------


def normalize_subject(item: dict[str, Any]) -> dict[str, Any]:
    """Minimal subject record (§5.1): no mnemonics, images, audio or URLs."""
    data = item.get("data") or {}
    meanings = [
        {
            "meaning": m.get("meaning"),
            "primary": bool(m.get("primary")),
            "accepted_answer": bool(m.get("accepted_answer")),
        }
        for m in data.get("meanings") or []
        if isinstance(m, dict)
    ]
    auxiliary = [
        {"meaning": a.get("meaning"), "type": a.get("type")}
        for a in data.get("auxiliary_meanings") or []
        if isinstance(a, dict)
    ]
    readings = [
        {
            "reading": r.get("reading"),
            "primary": bool(r.get("primary")),
            "accepted_answer": bool(r.get("accepted_answer")),
            "type": r.get("type"),
        }
        for r in data.get("readings") or []
        if isinstance(r, dict)
    ]
    return {
        "id": item.get("id"),
        "object": item.get("object"),
        "characters": data.get("characters"),
        "slug": data.get("slug"),
        "level": data.get("level"),
        "hidden_at": data.get("hidden_at"),
        "data_updated_at": item.get("data_updated_at"),
        "meanings": meanings,
        "auxiliary_meanings": auxiliary,
        "readings": readings,
        "parts_of_speech": list(data.get("parts_of_speech") or []),
    }


def normalize_study_material(item: dict[str, Any]) -> dict[str, Any]:
    data = item.get("data") or {}
    return {
        "id": item.get("id"),
        "object": item.get("object"),
        "subject_id": data.get("subject_id"),
        "meaning_synonyms": list(data.get("meaning_synonyms") or []),
        "meaning_note": data.get("meaning_note"),
        "reading_note": data.get("reading_note"),
        "created_at": data.get("created_at"),
        "data_updated_at": item.get("data_updated_at"),
        "hidden": bool(data.get("hidden", False)),
    }


# -- statistics ------------------------------------------------------------------


def _empty_object_counter() -> dict[str, int]:
    return {obj: 0 for obj in OBJECTS}


def build_subjects_stats(
    normalized: list[dict[str, Any]],
    *,
    total_count: int | None,
    data_updated_at: str | None,
    page_count: int,
    rate_limit_seen: dict[str, str],
) -> dict[str, Any]:
    total = len(normalized)
    by_object_total = Counter(x["object"] for x in normalized)

    visible = [x for x in normalized if x["hidden_at"] is None]
    hidden = [x for x in normalized if x["hidden_at"] is not None]
    by_object_visible = Counter(x["object"] for x in visible)
    by_object_hidden = Counter(x["object"] for x in hidden)

    visible_scope = [
        x for x in visible if x["object"] in OBJECTS and isinstance(x["level"], int) and 1 <= x["level"] <= 60
    ]
    visible_outside = [
        x for x in visible if not (x["object"] in OBJECTS and isinstance(x["level"], int) and 1 <= x["level"] <= 60)
    ]
    hidden_scope = [
        x for x in hidden if x["object"] in OBJECTS and isinstance(x["level"], int) and 1 <= x["level"] <= 60
    ]

    visible_by_level: dict[str, dict[str, int]] = {}
    for level in range(1, 61):
        row = _empty_object_counter()
        for x in visible_scope:
            if x["level"] == level and x["object"] in row:
                row[x["object"]] += 1
        row["total"] = sum(row[obj] for obj in OBJECTS)
        visible_by_level[str(level)] = row

    hidden_by_level: dict[str, dict[str, int]] = {}
    for x in hidden_scope:
        key = str(x["level"])
        row = hidden_by_level.setdefault(key, {**_empty_object_counter(), "total": 0})
        if x["object"] in OBJECTS:
            row[x["object"]] += 1
            row["total"] += 1

    visible_counts = {
        "radicals": by_object_visible.get("radical", 0),
        "kanji": by_object_visible.get("kanji", 0),
        "vocabulary": by_object_visible.get("vocabulary", 0),
        "kana_vocabulary": by_object_visible.get("kana_vocabulary", 0),
        "vocabulary_plus_kana": by_object_visible.get("vocabulary", 0)
        + by_object_visible.get("kana_vocabulary", 0),
        "total": len(visible_scope),
    }
    public_report = {
        "radicals": sum(v[0] for v in REPORT_PUBLIC_LEVELS.values()),
        "kanji": sum(v[1] for v in REPORT_PUBLIC_LEVELS.values()),
        "vocabulary": sum(v[2] for v in REPORT_PUBLIC_LEVELS.values()),
        "kana_vocabulary": sum(v[3] for v in REPORT_PUBLIC_LEVELS.values()),
        "vocabulary_plus_kana": sum(v[2] + v[3] for v in REPORT_PUBLIC_LEVELS.values()),
        "total": sum(v[4] for v in REPORT_PUBLIC_LEVELS.values()),
    }
    wyg = REPORT_WHAT_YOU_GET
    what_you_get = {
        "radicals": wyg["radicals"],
        "kanji": wyg["kanji"],
        "vocabulary": wyg["vocabulary"],
        "kana_vocabulary": None,
        "vocabulary_plus_kana": wyg["vocabulary"],
        "total": wyg["total"],
    }

    def diff(a: dict[str, Any], b: dict[str, Any]) -> dict[str, int]:
        return {
            k: int(a[k]) - int(b[k])
            for k in ("radicals", "kanji", "vocabulary", "kana_vocabulary", "vocabulary_plus_kana", "total")
            if a.get(k) is not None and b.get(k) is not None
        }

    mismatched_levels: list[dict[str, Any]] = []
    for level in range(1, 61):
        report = REPORT_PUBLIC_LEVELS[level]
        api_row = visible_by_level[str(level)]
        api_tuple = (
            api_row["radical"], api_row["kanji"], api_row["vocabulary"], api_row["kana_vocabulary"], api_row["total"],
        )
        if api_tuple != report:
            mismatched_levels.append(
                {
                    "level": level,
                    "api": list(api_tuple),
                    "report": list(report),
                    "diff": [a - b for a, b in zip(api_tuple, report)],
                }
            )

    characters_null_visible = Counter(
        x["object"] for x in visible_scope if x["characters"] in (None, "")
    )
    kana_without_readings = sum(1 for x in visible_scope if x["object"] == "kana_vocabulary" and not x["readings"])
    vocab_without_primary = sum(
        1
        for x in visible_scope
        if x["object"] == "vocabulary" and not any(r.get("primary") for r in x["readings"])
    )

    return {
        "total_count_api": total_count,
        "fetched": total,
        "counts_match": total_count == total if total_count is not None else None,
        "pages": page_count,
        "data_updated_at": data_updated_at,
        "rate_limit_headers": rate_limit_seen,
        "counts": {
            "by_object": {
                "total": {obj: by_object_total.get(obj, 0) for obj in OBJECTS},
                "visible": {obj: by_object_visible.get(obj, 0) for obj in OBJECTS},
                "hidden": {obj: by_object_hidden.get(obj, 0) for obj in OBJECTS},
            },
            "visible_total": len(visible),
            "hidden_total": len(hidden),
            "visible_in_scope": len(visible_scope),
            "visible_outside_levels_1_60": len(visible_outside),
            "visible_by_level": visible_by_level,
            "hidden_by_level": dict(sorted(hidden_by_level.items(), key=lambda kv: int(kv[0]))),
            "hidden_levels": sorted({int(x["level"]) for x in hidden_scope if isinstance(x["level"], int)}),
            "characters_null_visible": {obj: characters_null_visible.get(obj, 0) for obj in OBJECTS},
            "kana_vocabulary_without_readings": kana_without_readings,
            "vocabulary_without_primary_reading": vocab_without_primary,
        },
        "reconciliation": {
            "api_visible": visible_counts,
            "public_pages_report_2026_12_30": public_report,
            "diff_vs_public_pages_report": diff(visible_counts, public_report),
            "what_you_get": what_you_get,
            "diff_vs_what_you_get": diff(visible_counts, what_you_get),
            "per_level_mismatches_vs_report": mismatched_levels,
        },
    }


def build_study_materials_stats(
    normalized: list[dict[str, Any]],
    *,
    total_count: int | None,
    data_updated_at: str | None,
    page_count: int,
) -> dict[str, Any]:
    with_synonyms = [x for x in normalized if x["meaning_synonyms"]]
    with_note = [x for x in normalized if x["meaning_note"] or x["reading_note"]]
    return {
        "total_count_api": total_count,
        "fetched": len(normalized),
        "counts_match": total_count == len(normalized) if total_count is not None else None,
        "pages": page_count,
        "data_updated_at": data_updated_at,
        "records_with_meaning_synonyms": len(with_synonyms),
        "records_with_notes": len(with_note),
        "total_meaning_synonyms": sum(len(x["meaning_synonyms"]) for x in normalized),
    }


# -- main flow -------------------------------------------------------------------


def fetch_snapshot(out_dir: Path, *, token: str | None = None, token_path: str | Path | None = None) -> dict[str, Any]:
    """Fetch all Phase 1 API endpoints and write the snapshot directory."""
    if token is None:
        token = load_token(token_path)
    out_dir = Path(out_dir)
    if out_dir.exists() and (not out_dir.is_dir() or any(out_dir.iterdir())):
        raise FileExistsError(
            f"snapshot directory already exists: {out_dir} "
            "(refusing to overwrite; remove it or choose another --out)"
        )
    out_dir.mkdir(parents=True, exist_ok=True)
    try:
        out_dir.chmod(0o700)  # snapshots carry private notes and the account id
    except OSError:
        pass
    generated_at = utc_now()
    snapshot_date = utc_today()

    with WaniKaniClient(token) as client:
        # T1.2 — /v2/user
        user_response = client.request("GET", "/user")
        user_payload = user_response.json()
        user_data = user_payload.get("data") or {}
        sub = user_data.get("subscription") or {}
        user_rate_headers = rate_limit_headers(user_response.headers)

        # T1.3 — /v2/subjects (full traversal)
        subject_items: list[dict[str, Any]] = []
        subject_pages = 0
        subject_total_count: int | None = None
        subject_data_updated_at: str | None = None
        subject_rate_headers: dict[str, str] = {}
        seen_subject_ids: set[int] = set()
        for page in client.iter_pages("/subjects", params={"per_page": 1000}):
            subject_pages += 1
            subject_rate_headers.update(page.rate_limit_headers)
            if subject_total_count is None:
                subject_total_count = page.total_count
                subject_data_updated_at = page.data_updated_at
            for item in page.data:
                sid = item.get("id")
                if sid in seen_subject_ids:
                    raise RuntimeError(f"Duplicate subject id in API response: {sid}")
                seen_subject_ids.add(sid)
                subject_items.append(item)

        # T1.4 — /v2/study_materials (account baseline, local only)
        material_items: list[dict[str, Any]] = []
        material_pages = 0
        material_total_count: int | None = None
        material_data_updated_at: str | None = None
        material_rate_headers: dict[str, str] = {}
        seen_material_ids: set[int] = set()
        for page in client.iter_pages("/study_materials", params={"per_page": 500}):
            material_pages += 1
            material_rate_headers.update(page.rate_limit_headers)
            if material_total_count is None:
                material_total_count = page.total_count
                material_data_updated_at = page.data_updated_at
            for item in page.data:
                mid = item.get("id")
                if mid in seen_material_ids:
                    raise RuntimeError(f"Duplicate study material id in API response: {mid}")
                seen_material_ids.add(mid)
                material_items.append(item)

    # Write raw JSONL.
    subjects_raw_path = out_dir / "subjects.raw.jsonl"
    n_raw = write_jsonl(subjects_raw_path, subject_items)

    normalized_subjects = [normalize_subject(item) for item in subject_items]
    subjects_norm_path = out_dir / "subjects.normalized.jsonl"
    n_norm = write_jsonl(subjects_norm_path, normalized_subjects)

    materials_raw_path = out_dir / "study_materials.raw.jsonl"
    m_raw = write_jsonl(materials_raw_path, material_items)
    normalized_materials = [normalize_study_material(item) for item in material_items]
    materials_norm_path = out_dir / "study_materials.normalized.jsonl"
    m_norm = write_jsonl(materials_norm_path, normalized_materials)

    subjects_stats = build_subjects_stats(
        normalized_subjects,
        total_count=subject_total_count,
        data_updated_at=subject_data_updated_at,
        page_count=subject_pages,
        rate_limit_seen=subject_rate_headers,
    )
    subjects_stats["date"] = snapshot_date
    subjects_stats["files"] = {
        "subjects.raw.jsonl": file_info(subjects_raw_path, lines=n_raw),
        "subjects.normalized.jsonl": file_info(subjects_norm_path, lines=n_norm),
    }
    write_json(out_dir / "subjects.stats.json", subjects_stats)

    materials_stats = build_study_materials_stats(
        normalized_materials,
        total_count=material_total_count,
        data_updated_at=material_data_updated_at,
        page_count=material_pages,
    )
    materials_stats["date"] = snapshot_date
    materials_stats["files"] = {
        "study_materials.raw.jsonl": file_info(materials_raw_path, lines=m_raw),
        "study_materials.normalized.jsonl": file_info(materials_norm_path, lines=m_norm),
    }
    write_json(out_dir / "study_materials.stats.json", materials_stats)

    observed_any = bool(user_rate_headers or subject_rate_headers or material_rate_headers)
    meta = {
        "snapshot_date": snapshot_date,
        "generated_at": generated_at,
        "api": {"base_url": API_BASE_URL, "revision": API_REVISION},
        "user": {
            "id": user_data.get("id"),
            "data_updated_at": user_payload.get("data_updated_at"),
            "subscription": {
                "active": sub.get("active"),
                "type": sub.get("type"),
                "max_level_granted": sub.get("max_level_granted"),
                "period_ends_at": sub.get("period_ends_at"),
            },
        },
        "rate_limit_observation": {
            "documented_headers": ["RateLimit-Limit", "RateLimit-Remaining", "RateLimit-Reset"],
            "observed_headers": {
                "user": user_rate_headers,
                "subjects": subject_rate_headers,
                "study_materials": material_rate_headers,
            },
            "any_observed": observed_any,
            "note": (
                "RateLimit-* headers were observed on the responses."
                if observed_any
                else "No RateLimit-* headers on /v2/user, /v2/subjects or /v2/study_materials; "
                "the client keeps its own 48 RPM limiter and retries 429 via RateLimit-Reset when present."
            ),
        },
        "files": {
            "subjects.raw.jsonl": file_info(subjects_raw_path, lines=n_raw),
            "subjects.normalized.jsonl": file_info(subjects_norm_path, lines=n_norm),
            "subjects.stats.json": file_info(out_dir / "subjects.stats.json"),
            "study_materials.raw.jsonl": file_info(materials_raw_path, lines=m_raw),
            "study_materials.normalized.jsonl": file_info(materials_norm_path, lines=m_norm),
            "study_materials.stats.json": file_info(out_dir / "study_materials.stats.json"),
        },
    }
    write_json(out_dir / "meta.json", meta)

    # Hard guarantee: the token is not present in any snapshot artifact.
    assert_no_token(out_dir, token)
    return meta


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fetch the official WaniKani snapshot (Phase 1).")
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Output directory (default: snapshots/<UTC date>)",
    )
    parser.add_argument("--token-file", type=Path, default=None, help="Path to the read-only token file")
    args = parser.parse_args(argv)

    out_dir = args.out or (Path("snapshots") / utc_today())
    token = load_token(args.token_file)
    meta = fetch_snapshot(out_dir, token=token)
    print(f"Snapshot written to {out_dir}")
    # The account id stays in the local meta.json; do not echo it to the terminal.
    subscription = meta["user"]["subscription"]
    print(
        "Subscription: "
        f"active={subscription.get('active')} type={subscription.get('type')} "
        f"max_level_granted={subscription.get('max_level_granted')}"
    )
    print(f"RateLimit-* headers observed: {meta['rate_limit_observation']['any_observed']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
