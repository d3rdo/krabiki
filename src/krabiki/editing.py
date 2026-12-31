"""Internal editing records, public overrides and release assembly (T4.2/T5.x).

Editing records live locally (``raw/editing/editing.jsonl``, git-ignored) and
contain provenance, semantic source fingerprints, QA results and statuses.
Public overrides (``data/overrides.jsonl``) are safe to publish: only
``subject_id``, our answers, a reason code, a short note without WaniKani
content, author and date.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from . import dataset as dataset_mod
from .kolobok import nfc, normalize_reading
from .validate import (
    ValidationConfig,
    normalize_for_match,
    validate_answer_list,
)

STATUSES = (
    "draft",
    "generated",
    "auto_invalid",
    "auto_validated",
    "qa_revise",
    "qa_reject",
    "qa_accept",
    "manual_review",
    "approved",
    "rejected",
    "stale",
)
SUBJECT_TYPES = ("radical", "kanji", "vocabulary", "kana_vocabulary")
STRATEGIES = ("dictionary_selection", "independent_formulation", "manual_override")
SOURCES = (
    "kolobok",
    "kanjidic2",
    "literal_translation",
    "independent",
    "manual_override",
    "combined",
)
REASON_CODES = (
    "wrong_meaning",
    "extra_meaning",
    "missing_main_meaning",
    "wrong_pos_or_transitivity",
    "wrong_verb_form",
    "unnatural_russian",
    "calque",
    "wrong_name",
    "invented_name_meaning",
    "kanji_reading_instead_of_meaning",
    "wrong_radical_meaning",
    "katakana_source_meaning",
    "duplicate_answer",
    "list_in_one_answer",
    "contains_html_or_foreign",
    "rejected_meaning_used",
    "too_many_or_empty",
    "manual_review",
    "preferred_variant",
    "other",
)

_CJK_RE = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
_HTML_RE = re.compile(r"<[a-zA-Z!/][^>]*>")
_ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z$")
_SHA_RE = re.compile(r"^[0-9a-f]{64}$")

STATUS_TRANSITIONS: dict[str, set[str]] = {
    "draft": {"generated", "rejected"},
    "generated": {"auto_validated", "auto_invalid", "manual_review", "rejected"},
    "auto_validated": {"qa_accept", "auto_invalid", "manual_review", "rejected"},
    "auto_invalid": {"generated", "rejected"},
    "qa_accept": {"approved", "manual_review", "stale"},
    "qa_revise": {"generated", "manual_review", "rejected", "approved"},
    "qa_reject": {"generated", "manual_review", "rejected"},
    "manual_review": {"approved", "rejected", "generated"},
    "approved": {"stale"},
    "rejected": {"generated", "manual_review"},
    "stale": {"generated", "manual_review", "approved"},
}


class EditingError(ValueError):
    """Raised on malformed editing records/overrides."""


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_json(value: Any) -> str:
    return sha256_text(canonical_json(value))


def _norm_meaning_list(values: Iterable[str]) -> list[str]:
    return sorted({nfc(str(v)).strip().lower() for v in values if str(v).strip()})


def _subject_meanings(subject: Mapping[str, Any]) -> tuple[list[str], list[dict[str, str]]]:
    """Return accepted meanings (non-primary first in stable sorted order) + aux."""
    meanings = subject.get("meanings") or []
    accepted: list[str] = []
    auxiliary: list[dict[str, str]] = []
    for item in meanings:
        if isinstance(item, dict) and item.get("accepted_answer") and item.get("meaning"):
            accepted.append(str(item["meaning"]))
    for item in subject.get("auxiliary_meanings") or []:
        if isinstance(item, dict) and item.get("meaning"):
            auxiliary.append(
                {
                    "meaning": nfc(str(item["meaning"])).strip().lower(),
                    "type": str(item.get("type") or ""),
                }
            )
    auxiliary.sort(key=lambda x: (x["type"], x["meaning"]))
    return accepted, auxiliary


def _subject_readings(subject: Mapping[str, Any]) -> dict[str, Any]:
    readings = subject.get("readings") or []
    primary = sorted(
        {
            normalize_reading(r.get("reading"))
            for r in readings
            if isinstance(r, dict) and r.get("primary") and r.get("reading")
        }
    )
    accepted = sorted(
        {
            normalize_reading(r.get("reading"))
            for r in readings
            if isinstance(r, dict) and r.get("accepted_answer") and r.get("reading")
        }
    )
    # Some normalized rows only carry a single accepted reading string (allow both shapes).
    for r in subject.get("accepted_readings") or []:
        if isinstance(r, str) and r:
            accepted = sorted(set(accepted) | {normalize_reading(r)})
    if not primary and subject.get("primary_reading"):
        primary = [normalize_reading(subject["primary_reading"])]
    if not accepted and subject.get("readings") and isinstance(subject["readings"][0], str):
        accepted = sorted({normalize_reading(r) for r in subject["readings"] if r})
    return {"primary": primary, "accepted": accepted}


def source_fingerprint(subject: Mapping[str, Any]) -> str:
    """Semantic SHA-256 fingerprint of a normalized subject (data-schema §4.3).

    Included: object, characters (NFC), normalized readings, sorted POS,
    sorted accepted meanings, auxiliary meanings, slug for radicals and
    whitelist/blacklist if present.
    Excluded: level, hidden_at, mnemonics, examples, audio, images, URLs, dates.
    """
    obj = str(subject.get("object") or "")
    accepted, auxiliary = _subject_meanings(subject)
    payload: dict[str, Any] = {
        "object": obj,
        "characters": nfc(str(subject.get("characters") or "")) or None,
        "readings": _subject_readings(subject),
        "parts_of_speech": sorted({str(p) for p in subject.get("parts_of_speech") or []}),
        "accepted_meanings": _norm_meaning_list(accepted),
        "auxiliary_meanings": auxiliary,
    }
    if obj == "radical":
        payload["radical_slug"] = str(subject.get("slug") or "")
    whitelist = [a["meaning"] for a in auxiliary if a["type"] == "whitelist"]
    blacklist = [a["meaning"] for a in auxiliary if a["type"] == "blacklist"]
    if whitelist:
        payload["whitelist"] = sorted(set(whitelist))
    if blacklist:
        payload["blacklist"] = sorted(set(blacklist))
    return sha256_json(payload)


def transition_status(record: dict[str, Any], new_status: str, *, at: str | None = None) -> dict[str, Any]:
    if new_status not in STATUSES:
        raise EditingError(f"unknown status {new_status!r}")
    old = record.get("status")
    allowed = STATUS_TRANSITIONS.get(str(old), set())
    if new_status not in allowed:
        raise EditingError(f"invalid status transition {old!r} → {new_status!r}")
    record["status"] = new_status
    record["updated_at"] = at or utc_now()
    if new_status == "approved":
        record["reviewed_at"] = at or utc_now()
    return record


def make_editing_record(
    *,
    subject_id: int,
    subject_type: str,
    level: int,
    source_version: str,
    fingerprint: str,
    provenance: Mapping[str, Any],
    russian_synonyms: Sequence[str],
    reasons: Sequence[str],
    status: str = "generated",
    review_reasons: Sequence[str] | None = None,
    qa: Mapping[str, Any] | None = None,
    created_at: str | None = None,
    updated_at: str | None = None,
    reviewed_at: str | None = None,
) -> dict[str, Any]:
    now = created_at or utc_now()
    record: dict[str, Any] = {
        "subject_id": int(subject_id),
        "subject_type": subject_type,
        "level": int(level),
        "source_version": source_version,
        "source_fingerprint": fingerprint,
        "provenance": dict(provenance),
        "russian_synonyms": list(russian_synonyms),
        "reasons": list(reasons),
        "status": status,
        "review_reasons": list(review_reasons or []),
        "qa": dict(qa or {}),
        "manual_override": False,
        "overrides": [],
        "created_at": now,
        "updated_at": updated_at or now,
        "reviewed_at": reviewed_at,
    }
    return record


def validate_editing_record(
    record: Any, cfg: ValidationConfig | None = None
) -> list[dict[str, str]]:
    cfg = cfg or ValidationConfig()
    issues: list[dict[str, str]] = []

    def err(code: str, msg: str) -> None:
        issues.append({"code": code, "severity": "error", "message": msg})

    if not isinstance(record, dict):
        return [{"code": "not_object", "severity": "error", "message": "record is not an object"}]
    sid = record.get("subject_id")
    if not isinstance(sid, int) or isinstance(sid, bool) or sid <= 0:
        err("bad_subject_id", "subject_id must be a positive integer")
    if record.get("subject_type") not in SUBJECT_TYPES:
        err("bad_subject_type", "invalid subject_type")
    level = record.get("level")
    if not isinstance(level, int) or isinstance(level, bool) or not 1 <= level <= 60:
        err("bad_level", "level must be 1..60")
    for field in ("source_version", "source_fingerprint"):
        value = record.get(field)
        if not isinstance(value, str) or not value.strip():
            err("missing_field", f"{field} is required")
    fp = record.get("source_fingerprint")
    if isinstance(fp, str) and not _SHA_RE.match(fp):
        err("bad_source_fingerprint", "source_fingerprint must be sha256 hex")
    prov = record.get("provenance")
    if not isinstance(prov, dict):
        err("bad_provenance", "provenance must be an object")
    else:
        if prov.get("strategy") not in STRATEGIES:
            err("bad_strategy", "provenance.strategy is invalid")
        if prov.get("source") not in SOURCES:
            err("bad_source", "provenance.source is invalid")
        for field in (
            "dictionary_version",
            "dictionary_sha256",
            "batch_id",
            "generated_by",
            "generated_at",
            "prompt_versions",
            "input_hash",
            "output_hash",
        ):
            if field not in prov:
                err("missing_provenance_field", f"provenance.{field} is required")
        if not isinstance(prov.get("candidate_sequence_ids", []), list):
            err("bad_candidate_sequence_ids", "candidate_sequence_ids must be a list")
        if not isinstance(prov.get("sense_refs", []), list):
            err("bad_sense_refs", "sense_refs must be a list")
        pv = prov.get("prompt_versions")
        if not isinstance(pv, dict) or not {"guidelines", "generation"}.issubset(pv):
            err("bad_prompt_versions", "prompt_versions must contain guidelines/generation")
    issues.extend(validate_answer_list(record.get("russian_synonyms"), cfg))
    reasons = record.get("reasons")
    if not isinstance(reasons, list) or not reasons or any(
        not isinstance(r, str) or not r.strip() for r in reasons
    ):
        err("bad_reasons", "reasons must be a non-empty list of strings")
    if record.get("status") not in STATUSES:
        err("bad_status", "invalid status")
    if not isinstance(record.get("manual_override"), bool):
        err("bad_manual_override", "manual_override must be boolean")
    if not isinstance(record.get("overrides", []), list):
        err("bad_overrides", "overrides must be a list")
    for field in ("created_at", "updated_at"):
        if not isinstance(record.get(field), str) or not _ISO_RE.match(record[field]):
            err("bad_timestamp", f"{field} must be ISO UTC")
    return issues


# -- JSONL IO ---------------------------------------------------------------------


def _write_jsonl(path: Path, rows: Iterable[Mapping[str, Any]]) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")))
            fh.write("\n")
            count += 1
    return count


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def load_editing(path: str | Path) -> list[dict[str, Any]]:
    return _read_jsonl(Path(path))


def write_editing(path: str | Path, records: Iterable[Mapping[str, Any]]) -> int:
    ordered = sorted((dict(r) for r in records), key=lambda r: int(r["subject_id"]))
    seen: set[int] = set()
    for rec in ordered:
        sid = int(rec["subject_id"])
        if sid in seen:
            raise EditingError(f"duplicate subject_id in editing records: {sid}")
        seen.add(sid)
    return _write_jsonl(Path(path), ordered)


def batch_manifest(
    batch_id: str,
    records: Sequence[Mapping[str, Any]],
    *,
    prompt_versions: Mapping[str, str],
    subject_ids: Sequence[int] | None = None,
) -> dict[str, Any]:
    by_id = sorted(
        (dict(r) for r in records),
        key=lambda r: int(r.get("subject_id", 0)),
    )
    if subject_ids is not None:
        wanted = {int(x) for x in subject_ids}
        by_id = [r for r in by_id if int(r["subject_id"]) in wanted]
    payload = {
        "batch_id": batch_id,
        "subject_ids": [int(r["subject_id"]) for r in by_id],
        "prompt_versions": dict(prompt_versions),
    }
    return {
        "batch_id": batch_id,
        "count": len(by_id),
        "first_subject_id": int(by_id[0]["subject_id"]) if by_id else None,
        "last_subject_id": int(by_id[-1]["subject_id"]) if by_id else None,
        "input_hash": sha256_json({**payload, "kind": "input"}),
        "output_hash": sha256_json({"kind": "output", "records": by_id}),
        "prompt_versions": dict(prompt_versions),
    }


# -- overrides --------------------------------------------------------------------


def validate_override_record(
    record: Any, cfg: ValidationConfig | None = None
) -> list[dict[str, str]]:
    cfg = cfg or ValidationConfig()
    issues: list[dict[str, str]] = []
    if not isinstance(record, dict):
        return [{"code": "not_object", "severity": "error", "message": "override must be an object"}]
    allowed = {"subject_id", "meaning_synonyms", "reason_code", "note", "author", "created_at", "supersedes"}
    extra = set(record) - allowed
    if extra:
        issues.append(
            {"code": "unknown_field", "severity": "error", "message": f"unknown override fields: {sorted(extra)}"}
        )
    sid = record.get("subject_id")
    if not isinstance(sid, int) or isinstance(sid, bool) or sid <= 0:
        issues.append({"code": "bad_subject_id", "severity": "error", "message": "bad subject_id"})
    issues.extend(validate_answer_list(record.get("meaning_synonyms"), cfg))
    if record.get("reason_code") not in REASON_CODES:
        issues.append({"code": "bad_reason_code", "severity": "error", "message": "invalid reason_code"})
    author = record.get("author")
    if not isinstance(author, str) or not author.strip():
        issues.append({"code": "bad_author", "severity": "error", "message": "author is required"})
    created = record.get("created_at")
    if not isinstance(created, str) or not _ISO_RE.match(created):
        issues.append({"code": "bad_timestamp", "severity": "error", "message": "created_at ISO UTC required"})
    supersedes = record.get("supersedes")
    if supersedes is not None and not isinstance(supersedes, (str, int)):
        issues.append({"code": "bad_supersedes", "severity": "error", "message": "supersedes must be null/id"})
    note = record.get("note")
    if note is not None:
        if not isinstance(note, str):
            issues.append({"code": "bad_note", "severity": "error", "message": "note must be a string"})
        else:
            if _CJK_RE.search(note) or _HTML_RE.search(note):
                issues.append(
                    {"code": "forbidden_note", "severity": "error", "message": "note contains forbidden content"}
                )
            if any(m in note.lower() for m in ("bearer ", "token=", "http://", "https://", "meaning_note", "reading_note")):
                issues.append(
                    {"code": "forbidden_note", "severity": "error", "message": "note contains forbidden marker"}
                )
    return issues


def load_overrides(path: str | Path) -> list[dict[str, Any]]:
    rows = _read_jsonl(Path(path))
    errors: list[str] = []
    for idx, row in enumerate(rows):
        issues = validate_override_record(row)
        if issues:
            errors.append(f"line {idx + 1}: {issues[0]['message']}")
    if errors:
        raise EditingError("invalid overrides: " + "; ".join(errors[:5]))
    return rows


def write_overrides(path: str | Path, overrides: Iterable[Mapping[str, Any]]) -> int:
    rows = [dict(r) for r in overrides]
    for row in rows:
        issues = validate_override_record(row)
        if issues:
            raise EditingError(f"invalid override for {row.get('subject_id')}: {issues[0]['message']}")
    rows.sort(key=lambda r: (int(r["subject_id"]), str(r.get("created_at") or "")))
    return _write_jsonl(Path(path), rows)


def active_overrides_map(overrides: Iterable[Mapping[str, Any]]) -> dict[int, dict[str, Any]]:
    """Latest active override per subject (by created_at, then input order)."""
    result: dict[int, dict[str, Any]] = {}
    for idx, row in enumerate(overrides):
        sid = int(row["subject_id"])
        created = str(row.get("created_at") or "")
        prev = result.get(sid)
        if prev is None or (created, idx) >= (str(prev.get("created_at") or ""), prev.get("_idx", -1)):
            item = dict(row)
            item["_idx"] = idx
            result[sid] = item
    for item in result.values():
        item.pop("_idx", None)
    return result


def apply_override_to_record(
    record: dict[str, Any],
    override: Mapping[str, Any],
    *,
    at: str | None = None,
) -> dict[str, Any]:
    """Apply one active override; mark needs_review if fingerprint changed."""
    sid = int(record["subject_id"])
    if int(override["subject_id"]) != sid:
        raise EditingError("override subject mismatch")
    prev_answers = list(record.get("russian_synonyms") or [])
    new_answers = list(override["meaning_synonyms"])
    entry: dict[str, Any] = {
        "author": override.get("author"),
        "at": override.get("created_at"),
        "previous_answers": prev_answers,
        "new_answers": new_answers,
        "reason_code": override.get("reason_code"),
        "note": override.get("note"),
        "base_source_fingerprint": record.get("source_fingerprint"),
    }
    history = list(record.get("overrides") or [])
    # If the record was regenerated with a new fingerprint, an old override
    # stays but needs explicit re-confirmation.
    if history:
        last_base = history[-1].get("base_source_fingerprint")
        if last_base and last_base != record.get("source_fingerprint"):
            review_reasons = list(record.get("review_reasons") or [])
            if "override_needs_review" not in review_reasons:
                review_reasons.append("override_needs_review")
            record["review_reasons"] = review_reasons
            record["status"] = "stale"
            record["updated_at"] = at or override.get("created_at") or utc_now()
            record["manual_override"] = True
            return record
    if history and (history[-1].get("author"), history[-1].get("at"), history[-1].get("reason_code"), history[-1].get("new_answers")) == (
        entry.get("author"), entry.get("at"), entry.get("reason_code"), entry.get("new_answers")
    ):
        # Already applied (idempotent release rebuild): keep a single history entry.
        record["russian_synonyms"] = new_answers
        record["status"] = "approved"
        record["manual_override"] = True
        record["updated_at"] = at or override.get("created_at") or utc_now()
        record["reviewed_at"] = at or override.get("created_at") or utc_now()
        return record
    history.append(entry)
    record["overrides"] = history
    record["russian_synonyms"] = new_answers
    record["status"] = "approved"
    record["manual_override"] = True
    record["updated_at"] = at or override.get("created_at") or utc_now()
    record["reviewed_at"] = at or override.get("created_at") or utc_now()
    qa = dict(record.get("qa") or {})
    qa["human"] = {
        "reviewed": True,
        "verdict": "accept",
        "reviewed_by": override.get("author"),
        "reviewed_at": override.get("created_at"),
    }
    record["qa"] = qa
    return record


def apply_overrides(
    records: Iterable[Mapping[str, Any]],
    overrides: Iterable[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    result = [dict(r) for r in records]
    by_id = {int(r["subject_id"]): r for r in result}
    active = active_overrides_map(overrides)
    for sid, override in active.items():
        rec = by_id.get(sid)
        if rec is None:
            raise EditingError(f"override subject {sid} has no editing record")
        apply_override_to_record(rec, override)
    return result


# -- rule helpers (guidelines v2) -------------------------------------------------


def compose_radical_synonyms(
    literal_answers: Sequence[str], *, max_answers: int = 2
) -> list[str]:
    """Radical rule v2: 1-2 short literal translations, deduplicated."""
    out: list[str] = []
    seen: set[str] = set()
    for value in literal_answers:
        text = nfc(str(value)).strip()
        if not text:
            continue
        key = normalize_for_match(text)
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(text)
        if len(out) >= max_answers:
            break
    return out


def compose_kanji_synonyms(
    literal_answers: Sequence[str],
    kanjidic2_answers: Sequence[str],
    *,
    max_answers: int = 4,
    has_kanjidic2: bool = True,
) -> list[str]:
    """Kanji rule v2: literal translation first, then top KANJIDIC2 meanings.

    ``々`` (no KANJIDIC2 entry) receives only the literal translation.
    """
    out: list[str] = []
    seen: set[str] = set()
    values = list(literal_answers) + (list(kanjidic2_answers) if has_kanjidic2 else [])
    for value in values:
        text = nfc(str(value)).strip()
        if not text:
            continue
        key = normalize_for_match(text)
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(text)
        if len(out) >= max_answers:
            break
    return out


def compose_lexical_answer_count(answers: Sequence[str]) -> int:
    return len(answers)


# -- warning justification helper ------------------------------------------------


def warning_is_justified(record: Mapping[str, Any], code: str) -> bool:
    reasons = {str(x) for x in (record.get("review_reasons") or [])}
    if code in reasons or f"warning:{code}" in reasons:
        return True
    for override in record.get("overrides") or []:
        if isinstance(override, dict) and code in str(override.get("note") or ""):
            return True
    return False


# -- release build ----------------------------------------------------------------


def _release_gate_issues(
    record: Mapping[str, Any], cfg: ValidationConfig
) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """Return (blocking issues, justified/unjustified warnings) for one record."""
    blocking: list[dict[str, str]] = []
    warnings: list[dict[str, str]] = []
    if record.get("status") != "approved":
        blocking.append(
            {"code": "not_approved", "severity": "error", "message": f"status={record.get('status')!r}"}
        )
    answers = record.get("russian_synonyms")
    issues = validate_answer_list(answers, cfg)
    for item in issues:
        if item["severity"] == "error":
            blocking.append(item)
        else:
            if not warning_is_justified(record, item["code"]):
                blocking.append(
                    {
                        **item,
                        "code": f"unjustified_warning:{item['code']}",
                        "severity": "error",
                    }
                )
            else:
                warnings.append(item)
    qa = record.get("qa") or {}
    agent = qa.get("agent") if isinstance(qa, dict) else None
    if isinstance(agent, dict):
        verdict = agent.get("verdict")
        if verdict in ("revise", "reject") and not record.get("manual_override"):
            blocking.append(
                {
                    "code": "qa_not_accept",
                    "severity": "error",
                    "message": f"QA verdict {verdict} without override",
                }
            )
        if verdict != "accept" and not record.get("manual_override") and record.get("status") == "approved":
            # QA dict present but no accept and no override.
            if not (agent.get("acceptable") is True):
                blocking.append(
                    {
                        "code": "qa_not_acceptable",
                        "severity": "error",
                        "message": "QA agent did not accept the record",
                    }
                )
    elif not record.get("manual_override"):
        blocking.append(
            {
                "code": "qa_missing",
                "severity": "error",
                "message": "no agent QA verdict and no override",
            }
        )
    if "override_needs_review" in (record.get("review_reasons") or []):
        blocking.append(
            {
                "code": "override_needs_review",
                "severity": "error",
                "message": "override requires re-confirmation after fingerprint change",
            }
        )
    return blocking, warnings


def build_release(
    editing_records: Iterable[Mapping[str, Any]],
    overrides: Iterable[Mapping[str, Any]],
    *,
    out_dir: str | Path,
    dataset_version: str,
    manifest_sources: Sequence[Mapping[str, Any]],
    source_snapshot_at: str,
    generated_at: str | None = None,
    changelog: str | None = None,
    counts: Mapping[str, Any] | None = None,
    expected_count: int | None = None,
    cfg: ValidationConfig | None = None,
    write: bool = True,
) -> dict[str, Any]:
    """Assemble dataset.json + manifest.json + SHA256SUMS from approved records."""
    cfg = cfg or ValidationConfig()
    records = apply_overrides(editing_records, overrides)
    records.sort(key=lambda r: int(r["subject_id"]))
    seen: set[int] = set()
    blocking: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    for rec in records:
        sid = int(rec["subject_id"])
        if sid in seen:
            blocking.append({"code": "duplicate_subject_id", "severity": "error", "subject_id": sid})
        seen.add(sid)
        issues, rec_warnings = _release_gate_issues(rec, cfg)
        for item in issues:
            blocking.append({**item, "subject_id": sid})
        for item in rec_warnings:
            warnings.append({**item, "subject_id": sid})
    # Records on hold (stale/rejected/etc.) that are not approved block a full release
    # unless they are simply absent from the dataset?  For the Phase 5 full release
    # every visible subject must be approved; builder therefore only emits approved
    # records and reports non-approved counts as blocking when expected_count is set.
    approved = [r for r in records if r.get("status") == "approved" and not _release_gate_issues(r, cfg)[0]]
    dataset_records = [
        {"subject_id": int(r["subject_id"]), "meaning_synonyms": [str(x) for x in r["russian_synonyms"]]}
        for r in approved
    ]
    dataset_records.sort(key=lambda r: r["subject_id"])
    if expected_count is not None and len(dataset_records) != expected_count:
        blocking.append(
            {
                "code": "count_mismatch",
                "severity": "error",
                "message": f"expected {expected_count} approved subjects, got {len(dataset_records)}",
            }
        )
    if blocking:
        return {
            "ok": False,
            "errors": blocking,
            "warnings": warnings,
            "subject_count": len(dataset_records),
            "dataset_version": dataset_version,
        }
    data = dataset_mod.canonical_dataset_bytes(dataset_records)
    sha = dataset_mod.sha256_hex(data)
    gen_at = generated_at or utc_now()
    manifest = dataset_mod.build_manifest(
        data,
        subject_count=len(dataset_records),
        dataset_version=dataset_version,
        generated_at=gen_at,
        source_snapshot_at=source_snapshot_at,
        sources=manifest_sources,
        changelog=changelog,
        counts=counts,
    )
    manifest_report = dataset_mod.validate_manifest(
        manifest, dataset_bytes=data, dataset_len=len(dataset_records), cfg=cfg
    )
    if not manifest_report["valid"]:
        return {
            "ok": False,
            "errors": manifest_report["errors"],
            "warnings": warnings,
            "subject_count": len(dataset_records),
            "dataset_version": dataset_version,
        }
    report: dict[str, Any] = {
        "ok": True,
        "errors": [],
        "warnings": warnings,
        "subject_count": len(dataset_records),
        "dataset_version": dataset_version,
        "sha256": sha,
        "bytes": len(data),
        "manifest": manifest,
        "by_answer_count": dict(
            sorted(Counter(len(r["meaning_synonyms"]) for r in dataset_records).items())
        ),
    }
    if write:
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        ds_info = dataset_mod.write_dataset(out / dataset_mod.DATASET_FILENAME, dataset_records)
        man_info = dataset_mod.write_manifest(out / dataset_mod.MANIFEST_FILENAME, manifest)
        checksums = [
            f"{ds_info['sha256']}  {dataset_mod.DATASET_FILENAME}\n",
            f"{man_info['sha256']}  {dataset_mod.MANIFEST_FILENAME}\n",
        ]
        (out / dataset_mod.SHA256SUMS_FILENAME).write_text(
            "".join(
                sorted(checksums, key=lambda line: line.split("  ", 1)[1].strip())
            ),
            encoding="utf-8",
        )
        report["paths"] = {
            "dataset": str(out / dataset_mod.DATASET_FILENAME),
            "manifest": str(out / dataset_mod.MANIFEST_FILENAME),
            "sha256sums": str(out / dataset_mod.SHA256SUMS_FILENAME),
        }
        report["manifest_sha256"] = man_info["sha256"]
    return report


__all__ = [
    "EditingError",
    "REASON_CODES",
    "SOURCES",
    "STATUSES",
    "STATUS_TRANSITIONS",
    "SUBJECT_TYPES",
    "STRATEGIES",
    "active_overrides_map",
    "apply_override_to_record",
    "apply_overrides",
    "batch_manifest",
    "build_release",
    "canonical_json",
    "compose_kanji_synonyms",
    "compose_radical_synonyms",
    "load_editing",
    "load_overrides",
    "make_editing_record",
    "sha256_json",
    "source_fingerprint",
    "transition_status",
    "validate_editing_record",
    "validate_override_record",
    "warning_is_justified",
    "write_editing",
    "write_overrides",
]
