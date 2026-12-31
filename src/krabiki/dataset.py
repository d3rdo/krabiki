"""Public dataset and manifest: canonical serialization and validation (T4.2).

The public dataset contains **only** numeric WaniKani ``subject_id`` values and
our own Russian ``meaning_synonyms``.  No WaniKani content, tokens, account
ids, notes, snapshot paths or personal data may ever appear here.

Canonical form (data-schema.md §2.2):

* UTF-8 without BOM, single trailing ``\\n``;
* array sorted by ``subject_id`` ascending;
* object keys ordered ``subject_id``, ``meaning_synonyms``;
* compact JSON (``separators=(",", ":")``, ``ensure_ascii=False``).
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from .validate import ValidationConfig, normalize_for_match, validate_answer_list

SCHEMA_VERSION = 1
DATA_LICENSE = "CC-BY-SA-4.0"
DATASET_FILENAME = "dataset.json"
MANIFEST_FILENAME = "manifest.json"
SHA256SUMS_FILENAME = "SHA256SUMS"

_SEMVER_RE = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z$")
_CJK_RE = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
_HTML_RE = re.compile(r"<[a-zA-Z!/][^>]*>")

# Human-readable source names that must be present in manifest.sources.
REQUIRED_SOURCE_MARKERS = (
    ("Колобок",),
    ("Jitendex",),
    ("JMdict",),
    ("KANJIDIC2",),
)
FORBIDDEN_MANIFEST_MARKERS = (
    "snapshots/",
    "raw/",
    "journal/",
    "meaning_note",
    "reading_note",
    "account_id",
    "access_token",
    "Bearer ",
    "BEGIN PRIVATE",
)
PLACEHOLDER_VALUES = {"", "TBD", "TODO", "null", "None", "NoneType", "N/A", "<...>", "?"}


class DatasetError(ValueError):
    """Raised when a dataset or manifest fails validation."""


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _is_iso_utc(value: Any) -> bool:
    return isinstance(value, str) and bool(_ISO_RE.match(value))


def _issue(code: str, severity: str, message: str) -> dict[str, str]:
    return {"code": code, "severity": severity, "message": message}


# -- records ----------------------------------------------------------------------


def validate_dataset_record(
    record: Any, cfg: ValidationConfig | None = None
) -> list[dict[str, str]]:
    """Validate one public dataset record (exactly two keys, 1-4 valid answers)."""
    cfg = cfg or ValidationConfig()
    issues: list[dict[str, str]] = []
    if not isinstance(record, dict):
        return [_issue("not_object", "error", "dataset record must be an object")]
    keys = set(record)
    if keys != {"subject_id", "meaning_synonyms"}:
        issues.append(
            _issue(
                "bad_keys",
                "error",
                f"record must contain exactly subject_id and meaning_synonyms, got {sorted(keys)}",
            )
        )
        return issues
    sid = record.get("subject_id")
    if not isinstance(sid, int) or isinstance(sid, bool) or sid <= 0:
        issues.append(_issue("bad_subject_id", "error", "subject_id must be a positive integer"))
    issues.extend(validate_answer_list(record.get("meaning_synonyms"), cfg))
    return issues


def validate_dataset_records(
    records: Any,
    *,
    cfg: ValidationConfig | None = None,
    expected_count: int | None = None,
    expected_ids: Iterable[int] | None = None,
) -> dict[str, Any]:
    """Validate the list of dataset records: schema, uniqueness, sorting, coverage."""
    cfg = cfg or ValidationConfig()
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    if not isinstance(records, list):
        return {
            "valid": False,
            "errors": [_issue("not_list", "error", "dataset top-level must be an array")],
            "warnings": [],
            "subject_count": 0,
        }
    prev_sid: int | None = None
    seen: set[int] = set()
    by_answer_count: Counter[int] = Counter()
    for idx, record in enumerate(records):
        issues = validate_dataset_record(record, cfg)
        for item in issues:
            entry = {**item, "index": idx}
            if isinstance(record, dict) and isinstance(record.get("subject_id"), int):
                entry["subject_id"] = record.get("subject_id")
            (errors if item["severity"] == "error" else warnings).append(entry)
        if isinstance(record, dict) and isinstance(record.get("subject_id"), int) and not isinstance(
            record.get("subject_id"), bool
        ):
            sid = record["subject_id"]
            if sid in seen:
                errors.append(
                    {
                        **_issue("duplicate_subject_id", "error", f"duplicate subject_id {sid}"),
                        "subject_id": sid,
                        "index": idx,
                    }
                )
            seen.add(sid)
            if prev_sid is not None and sid <= prev_sid:
                errors.append(
                    {
                        **_issue(
                            "not_sorted",
                            "error",
                            f"subject_id {sid} is not strictly greater than previous {prev_sid}",
                        ),
                        "subject_id": sid,
                        "index": idx,
                    }
                )
            prev_sid = sid
            answers = record.get("meaning_synonyms")
            if isinstance(answers, list):
                by_answer_count[len(answers)] += 1
    if expected_count is not None and len(records) != expected_count:
        errors.append(
            _issue(
                "count_mismatch",
                "error",
                f"expected {expected_count} records, got {len(records)}",
            )
        )
    if expected_ids is not None:
        expected = {int(x) for x in expected_ids}
        missing = sorted(expected - seen)
        unknown = sorted(seen - expected)
        if missing:
            errors.append(
                _issue("missing_subjects", "error", f"{len(missing)} expected subjects missing")
            )
        if unknown:
            errors.append(
                _issue("unknown_subjects", "error", f"{len(unknown)} unexpected subjects")
            )
    return {
        "valid": not errors,
        "errors": errors,
        "warnings": warnings,
        "subject_count": len(records),
        "by_answer_count": {str(k): v for k, v in sorted(by_answer_count.items())},
    }


def canonical_dataset_bytes(records: Sequence[Mapping[str, Any]]) -> bytes:
    """Serialize records into the canonical dataset.json bytes."""
    ordered = sorted(
        (
            {
                "subject_id": int(rec["subject_id"]),
                "meaning_synonyms": list(rec["meaning_synonyms"]),
            }
            for rec in records
        ),
        key=lambda r: r["subject_id"],
    )
    text = json.dumps(ordered, ensure_ascii=False, separators=(",", ":")) + "\n"
    return text.encode("utf-8")


def write_dataset(path: str | Path, records: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Write canonical dataset.json; return sha256/count metadata."""
    data = canonical_dataset_bytes(records)
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    return {
        "path": str(target),
        "bytes": len(data),
        "sha256": sha256_hex(data),
        "subject_count": len(records),
    }


def parse_dataset_bytes(data: bytes) -> list[dict[str, Any]]:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise DatasetError(f"dataset is not valid UTF-8: {exc}") from None
    if text.startswith("\ufeff"):
        raise DatasetError("dataset must not start with a BOM")
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise DatasetError(f"dataset is not valid JSON: {exc}") from None
    if not isinstance(payload, list):
        raise DatasetError("dataset top-level must be a JSON array")
    return payload


# -- manifest ---------------------------------------------------------------------


def validate_manifest(
    manifest: Any,
    *,
    dataset_bytes: bytes | None = None,
    dataset_len: int | None = None,
    cfg: ValidationConfig | None = None,
) -> dict[str, Any]:
    """Validate manifest.json per data-schema.md §3/§7."""
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    if not isinstance(manifest, dict):
        return {
            "valid": False,
            "errors": [_issue("not_object", "error", "manifest must be a JSON object")],
            "warnings": [],
        }

    def err(code: str, message: str) -> None:
        errors.append(_issue(code, "error", message))

    required = (
        "schema_version",
        "dataset_version",
        "language",
        "license",
        "subject_count",
        "sha256",
        "dataset_file",
        "source_snapshot_at",
        "generated_at",
        "sources",
    )
    for field in required:
        if field not in manifest:
            err("missing_field", f"manifest missing required field {field!r}")
    if manifest.get("schema_version") != SCHEMA_VERSION:
        err("unsupported_schema_version", "schema_version must be 1")
    dv = manifest.get("dataset_version")
    if not isinstance(dv, str) or not _SEMVER_RE.match(dv):
        err("bad_dataset_version", "dataset_version must be SemVer MAJOR.MINOR.PATCH")
    if manifest.get("language") != "ru":
        err("bad_language", "language must be 'ru'")
    if manifest.get("license") != DATA_LICENSE:
        err("bad_license", f"license must be {DATA_LICENSE}")
    count = manifest.get("subject_count")
    if not isinstance(count, int) or isinstance(count, bool) or count <= 0:
        err("bad_subject_count", "subject_count must be a positive integer")
    elif dataset_len is not None and count != dataset_len:
        err("count_mismatch", f"subject_count {count} != dataset length {dataset_len}")
    sha = manifest.get("sha256")
    if not isinstance(sha, str) or not _SHA256_RE.match(sha):
        err("bad_sha256", "sha256 must be a 64-char lowercase hex string")
    elif dataset_bytes is not None and sha != sha256_hex(dataset_bytes):
        err("sha256_mismatch", "manifest sha256 does not match dataset.json bytes")
    if manifest.get("dataset_file") != DATASET_FILENAME:
        err("bad_dataset_file", "dataset_file must be 'dataset.json'")
    for field in ("source_snapshot_at", "generated_at"):
        if not _is_iso_utc(manifest.get(field)):
            err("bad_timestamp", f"{field} must be an ISO-8601 UTC timestamp")
    sources = manifest.get("sources")
    if not isinstance(sources, list) or not sources:
        err("bad_sources", "sources must be a non-empty array")
    else:
        names: list[str] = []
        for idx, src in enumerate(sources):
            if not isinstance(src, dict):
                err("bad_source", f"sources[{idx}] must be an object")
                continue
            for field in ("name", "role", "version", "license", "url"):
                value = src.get(field)
                if not isinstance(value, str) or not value.strip():
                    err("bad_source_field", f"sources[{idx}].{field} must be a non-empty string")
            if src.get("role") not in ("dictionary", "upstream", "reference"):
                err("bad_source_role", f"sources[{idx}].role is invalid")
            name = str(src.get("name") or "")
            names.append(name)
            if "warodai" in name.lower():
                err("forbidden_source", "Warodai must not be listed in public manifest sources")
            if src.get("sha256") is not None and not (
                isinstance(src.get("sha256"), str) and _SHA256_RE.match(src["sha256"])
            ):
                err("bad_source_sha256", f"sources[{idx}].sha256 is malformed")
            # Downloaded dictionary files require a SHA-256.
            if any(k in name.lower() for k in ("колобок", "jmdict", "kanjidic")):
                if not src.get("sha256"):
                    err("missing_source_sha256", f"sources[{idx}] requires sha256")
        low = " | ".join(names).lower()
        for markers in REQUIRED_SOURCE_MARKERS:
            if not any(marker.lower() in low for marker in markers):
                err("missing_required_source", f"manifest sources missing {markers[0]}")
    if "changelog" in manifest and not isinstance(manifest["changelog"], str):
        err("bad_changelog", "changelog must be a string")
    if "counts" in manifest and not isinstance(manifest["counts"], dict):
        err("bad_counts", "counts must be an object")

    # Forbidden content / placeholders anywhere in required strings.
    raw = json.dumps(manifest, ensure_ascii=False)
    for marker in FORBIDDEN_MANIFEST_MARKERS:
        if marker in raw:
            err("forbidden_content", f"manifest contains forbidden marker {marker!r}")
    if _CJK_RE.search(raw):
        err("forbidden_content", "manifest contains CJK characters")
    if _HTML_RE.search(raw):
        err("forbidden_content", "manifest contains HTML")
    for field in ("license", "dataset_version", "source_snapshot_at", "generated_at", "dataset_file"):
        value = manifest.get(field)
        if isinstance(value, str) and value.strip() in PLACEHOLDER_VALUES:
            err("placeholder", f"{field} contains a placeholder value")
    return {"valid": not errors, "errors": errors, "warnings": warnings}


def build_manifest(
    dataset_bytes: bytes,
    *,
    subject_count: int,
    dataset_version: str,
    generated_at: str,
    source_snapshot_at: str,
    sources: Sequence[Mapping[str, Any]],
    changelog: str | None = None,
    counts: Mapping[str, Any] | None = None,
    extra: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    manifest: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "dataset_version": dataset_version,
        "language": "ru",
        "license": DATA_LICENSE,
        "subject_count": int(subject_count),
        "sha256": sha256_hex(dataset_bytes),
        "dataset_file": DATASET_FILENAME,
        "source_snapshot_at": source_snapshot_at,
        "generated_at": generated_at,
        "sources": [dict(s) for s in sources],
    }
    if changelog is not None:
        manifest["changelog"] = changelog
    if counts is not None:
        manifest["counts"] = dict(counts)
    if extra:
        manifest.update(dict(extra))
    return manifest


def write_manifest(path: str | Path, manifest: Mapping[str, Any]) -> dict[str, Any]:
    data = (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    return {"path": str(target), "bytes": len(data), "sha256": sha256_hex(data)}


# -- loaders ----------------------------------------------------------------------


def load_dataset_file(
    path: str | Path,
    *,
    manifest_path: str | Path | None = None,
    cfg: ValidationConfig | None = None,
    expected_count: int | None = None,
) -> dict[str, Any]:
    """Load dataset.json and validate it (and manifest.json when present)."""
    cfg = cfg or ValidationConfig()
    dataset_path = Path(path)
    data = dataset_path.read_bytes()
    records = parse_dataset_bytes(data)
    sha = sha256_hex(data)
    validation = validate_dataset_records(records, cfg=cfg, expected_count=expected_count)
    errors = list(validation["errors"])

    manifest: dict[str, Any] | None = None
    manifest_report: dict[str, Any] | None = None
    mpath = Path(manifest_path) if manifest_path is not None else dataset_path.parent / MANIFEST_FILENAME
    if manifest_path is not None or mpath.exists():
        try:
            manifest = json.loads(mpath.read_text(encoding="utf-8"))
        except FileNotFoundError:
            errors.append(_issue("manifest_missing", "error", f"manifest not found: {mpath}"))
        except json.JSONDecodeError as exc:
            errors.append(_issue("bad_manifest_json", "error", f"manifest JSON error: {exc}"))
        else:
            manifest_report = validate_manifest(
                manifest, dataset_bytes=data, dataset_len=len(records), cfg=cfg
            )
            errors.extend(manifest_report["errors"])
    return {
        "dataset_path": str(dataset_path),
        "manifest_path": str(mpath) if (manifest_path is not None or mpath.exists()) else None,
        "records": records,
        "sha256": sha,
        "bytes": len(data),
        "manifest": manifest,
        "validation": validation,
        "manifest_validation": manifest_report,
        "errors": errors,
        "valid": not errors,
    }


def load_release(
    dataset_path: str | Path,
    manifest_path: str | Path | None = None,
    *,
    cfg: ValidationConfig | None = None,
    expected_count: int | None = None,
) -> dict[str, Any]:
    """Strict loader for the importer: raise :class:`DatasetError` on any error.

    ``manifest.json`` is required: without it the dataset sha256 is not verified.
    When ``manifest_path`` is omitted it is looked up next to the dataset file.
    """
    result = load_dataset_file(
        dataset_path,
        manifest_path=manifest_path,
        cfg=cfg,
        expected_count=expected_count,
    )
    if result["manifest"] is None:
        mpath = (
            Path(manifest_path)
            if manifest_path is not None
            else Path(dataset_path).parent / MANIFEST_FILENAME
        )
        raise DatasetError(
            f"manifest.json is required to verify the dataset sha256: not found: {mpath}"
        )
    if not result["valid"]:
        messages = "; ".join(
            f"{e.get('code')}: {e.get('message')}" for e in result["errors"][:5]
        )
        raise DatasetError(f"Dataset validation failed: {messages}")
    return result


def manifest_sources_from_lock(lock_path: str | Path) -> list[dict[str, Any]]:
    """Build manifest.sources entries from sources.lock.json (no Warodai)."""
    lock = json.loads(Path(lock_path).read_text(encoding="utf-8"))
    src = lock.get("sources") or {}
    kolobok = src.get("kolobok_v1.0.1_yomitan_rich") or {}
    jmdict = src.get("jmdict_e") or {}
    kanjidic = src.get("kanjidic2") or {}
    if not (kolobok and jmdict and kanjidic):
        raise DatasetError("sources.lock.json is missing required dictionary entries")
    return [
        {
            "name": "Колобок 400k",
            "role": "dictionary",
            "edition": "Rich (Yomitan)",
            "version": "v" + str(kolobok.get("version") or "1.0.1"),
            "url": "https://github.com/ganqqwerty/jp-ru-kolobok-dictionary/releases/tag/v1.0.1",
            "license": "CC-BY-SA-4.0",
            "sha256": kolobok.get("sha256"),
        },
        {
            "name": "Jitendex",
            "role": "upstream",
            "version": "as included in Колобок 400k v1.0.1",
            "url": "https://jitendex.org/",
            "license": "CC-BY-SA-4.0",
        },
        {
            "name": "EDRDG JMdict",
            "role": "upstream",
            "version": str(jmdict.get("version") or "created 2026-12-30"),
            "url": "https://www.edrdg.org/pub/Nihongo/JMdict_e.gz",
            "license": "EDRDG general dictionary licence / CC-BY-SA-4.0 (designated components)",
            "sha256": jmdict.get("sha256"),
        },
        {
            "name": "EDRDG KANJIDIC2",
            "role": "dictionary",
            "version": str(kanjidic.get("version") or "file_version 4, database_version 2026-364"),
            "url": "https://www.edrdg.org/kanjidic/kanjidic2.xml.gz",
            "license": "EDRDG general dictionary licence / CC-BY-SA-4.0 (designated components)",
            "sha256": kanjidic.get("sha256"),
        },
    ]


def answers_from_dataset(records: Iterable[Mapping[str, Any]]) -> dict[int, list[str]]:
    result: dict[int, list[str]] = {}
    for rec in records:
        result[int(rec["subject_id"])] = [str(x) for x in rec["meaning_synonyms"]]
    return result


# -- release validator (§7) -------------------------------------------------------


def validate_release(
    dataset_path: str | Path,
    manifest_path: str | Path,
    *,
    overrides_path: str | Path | None = None,
    expected_count: int | None = None,
    cfg: ValidationConfig | None = None,
) -> dict[str, Any]:
    """Full release validator: schema/count/sha256/license/sources/forbidden data."""
    cfg = cfg or ValidationConfig()
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    dataset_path = Path(dataset_path)
    manifest_path = Path(manifest_path)
    data = dataset_path.read_bytes()
    records = parse_dataset_bytes(data)
    sha = sha256_hex(data)

    # Canonical byte check (same records must serialize identically).
    if canonical_dataset_bytes(records) != data:
        errors.append(
            _issue(
                "not_canonical",
                "error",
                "dataset.json is not in canonical form (sorted/compact/one trailing newline)",
            )
        )

    ds_report = validate_dataset_records(
        records, cfg=cfg, expected_count=expected_count
    )
    errors.extend(ds_report["errors"])
    warnings.extend(ds_report["warnings"])

    # Forbidden content in dataset text: only numbers, Russian answers and JSON syntax.
    text = data.decode("utf-8")
    if _CJK_RE.search(text):
        errors.append(_issue("forbidden_content", "error", "dataset contains CJK characters"))
    if _HTML_RE.search(text):
        errors.append(_issue("forbidden_content", "error", "dataset contains HTML"))
    for marker in ("http://", "https://", "@", "token", "Bearer", "meaning_note", "reading_note"):
        if marker in text:
            errors.append(
                _issue("forbidden_content", "error", f"dataset contains forbidden marker {marker!r}")
            )

    manifest: Any = None
    manifest_report: dict[str, Any] | None = None
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        errors.append(_issue("manifest_missing", "error", f"manifest not found: {manifest_path}"))
    except json.JSONDecodeError as exc:
        errors.append(_issue("bad_manifest_json", "error", f"manifest JSON error: {exc}"))
    else:
        manifest_report = validate_manifest(
            manifest, dataset_bytes=data, dataset_len=len(records), cfg=cfg
        )
        errors.extend(manifest_report["errors"])
        warnings.extend(manifest_report["warnings"])

    overrides_report: dict[str, Any] | None = None
    if overrides_path is not None:
        from .editing import load_overrides, validate_override_record

        opath = Path(overrides_path)
        if not opath.exists():
            errors.append(_issue("overrides_missing", "error", f"overrides not found: {opath}"))
        else:
            overrides = load_overrides(opath)
            known_ids = {int(r["subject_id"]) for r in records if isinstance(r, dict) and "subject_id" in r}
            override_errors: list[dict[str, Any]] = []
            for idx, rec in enumerate(overrides):
                for item in validate_override_record(rec, cfg):
                    override_errors.append({**item, "index": idx})
                sid = rec.get("subject_id") if isinstance(rec, dict) else None
                if isinstance(sid, int) and sid not in known_ids:
                    override_errors.append(
                        {
                            **_issue("override_unknown_subject", "error", f"override subject {sid} not in dataset"),
                            "subject_id": sid,
                            "index": idx,
                        }
                    )
            overrides_report = {
                "count": len(overrides),
                "valid": not override_errors,
                "errors": override_errors,
            }
            errors.extend(override_errors)

    result = {
        "valid": not errors,
        "errors": errors,
        "warnings": warnings,
        "dataset_file": str(dataset_path),
        "manifest_file": str(manifest_path),
        "subject_count": len(records),
        "sha256": sha,
        "license": manifest.get("license") if isinstance(manifest, dict) else None,
        "dataset_version": manifest.get("dataset_version") if isinstance(manifest, dict) else None,
        "json_parse": True,
        "by_answer_count": ds_report["by_answer_count"],
        "overrides": overrides_report,
    }
    return result


__all__ = [
    "DATA_LICENSE",
    "DATASET_FILENAME",
    "DatasetError",
    "MANIFEST_FILENAME",
    "SCHEMA_VERSION",
    "SHA256SUMS_FILENAME",
    "answers_from_dataset",
    "build_manifest",
    "canonical_dataset_bytes",
    "load_dataset_file",
    "load_release",
    "manifest_sources_from_lock",
    "parse_dataset_bytes",
    "sha256_file",
    "sha256_hex",
    "validate_dataset_record",
    "validate_dataset_records",
    "validate_manifest",
    "validate_release",
    "write_dataset",
    "write_manifest",
]
