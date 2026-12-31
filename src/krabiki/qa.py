"""QA helpers: batch validation, QA verdicts, manual queue, golden regression."""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from .validate import (
    ValidationConfig,
    evaluate_golden,
    normalize_for_match,
    validate_answer_list,
    validate_generation_record,
)

QA_VERDICTS = ("accept", "revise", "reject")
QA_ISSUE_CODES = (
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
    "other",
)


def validate_qa_verdict(record: Any) -> list[dict[str, str]]:
    """Structural check for qa.schema.json v1/v2 output."""
    issues: list[dict[str, str]] = []
    if not isinstance(record, dict):
        return [{"code": "not_object", "severity": "error", "message": "verdict is not an object"}]
    required = {
        "subject_id",
        "acceptable",
        "verdict",
        "issues",
        "corrected_answers",
        "comment",
    }
    missing = required - set(record)
    if missing:
        issues.append(
            {"code": "missing_field", "severity": "error", "message": f"missing: {sorted(missing)}"}
        )
    sid = record.get("subject_id")
    if not isinstance(sid, int) or isinstance(sid, bool):
        issues.append({"code": "bad_subject_id", "severity": "error", "message": "bad subject_id"})
    verdict = record.get("verdict")
    if verdict not in QA_VERDICTS:
        issues.append({"code": "bad_verdict", "severity": "error", "message": "invalid verdict"})
    acceptable = record.get("acceptable")
    if not isinstance(acceptable, bool):
        issues.append({"code": "bad_acceptable", "severity": "error", "message": "acceptable must be bool"})
    elif verdict == "accept" and not acceptable:
        issues.append(
            {"code": "inconsistent_verdict", "severity": "error", "message": "accept must be acceptable"}
        )
    elif verdict in ("revise", "reject") and acceptable:
        issues.append(
            {"code": "inconsistent_verdict", "severity": "error", "message": "revise/reject not acceptable"}
        )
    codes = record.get("issues")
    if not isinstance(codes, list):
        issues.append({"code": "bad_issues", "severity": "error", "message": "issues must be a list"})
    elif verdict == "accept" and codes:
        issues.append(
            {"code": "inconsistent_verdict", "severity": "error", "message": "accept with issues"}
        )
    else:
        for code in codes:
            if code not in QA_ISSUE_CODES:
                issues.append(
                    {"code": "bad_issue_code", "severity": "error", "message": f"unknown issue {code!r}"}
                )
    corrected = record.get("corrected_answers")
    if not isinstance(corrected, list):
        issues.append(
            {"code": "bad_corrected_answers", "severity": "error", "message": "corrected_answers must be list"}
        )
    else:
        if len(corrected) > 4:
            issues.append(
                {"code": "too_many_corrected", "severity": "error", "message": "more than 4 corrected answers"}
            )
        if verdict == "accept" and corrected:
            issues.append(
                {
                    "code": "inconsistent_verdict",
                    "severity": "error",
                    "message": "accept must have empty corrected_answers",
                }
            )
        if verdict in ("revise", "reject") and (not corrected or len(corrected) == 0):
            issues.append(
                {
                    "code": "missing_corrected_answers",
                    "severity": "error",
                    "message": "revise/reject should propose corrected answers",
                }
            )
    if not isinstance(record.get("comment"), str):
        issues.append({"code": "bad_comment", "severity": "error", "message": "comment must be string"})
    return issues


def validate_batch(
    records: Sequence[Mapping[str, Any]], cfg: ValidationConfig | None = None
) -> dict[str, Any]:
    """Run the automatic validator over generated/editing records."""
    cfg = cfg or ValidationConfig()
    per_record: list[dict[str, Any]] = []
    error_records: list[int] = []
    warnings_by_code: Counter[str] = Counter()
    errors_by_code: Counter[str] = Counter()
    seen: set[int] = set()
    for rec in records:
        sid = rec.get("subject_id")
        answers = rec.get("russian_synonyms")
        if answers is None:
            answers = rec.get("answer_ru")
        issues = validate_answer_list(answers, cfg)
        if not isinstance(rec.get("russian_synonyms"), list) and not isinstance(
            rec.get("answer_ru"), list
        ):
            issues = validate_generation_record(rec, cfg=cfg)
        for item in issues:
            if item["severity"] == "error":
                errors_by_code[item["code"]] += 1
            else:
                warnings_by_code[item["code"]] += 1
        err_count = sum(1 for i in issues if i["severity"] == "error")
        warn_count = sum(1 for i in issues if i["severity"] == "warning")
        if err_count:
            error_records.append(int(sid) if isinstance(sid, int) else -1)
        per_record.append(
            {
                "subject_id": sid,
                "issues": issues,
                "errors": err_count,
                "warnings": warn_count,
            }
        )
    dup_errors = 0
    for rec in records:
        sid = rec.get("subject_id")
        if isinstance(sid, int):
            if sid in seen:
                dup_errors += 1
                error_records.append(sid)
            seen.add(sid)
    return {
        "records": len(records),
        "errors": sum(errors_by_code.values()) + dup_errors,
        "warnings": sum(warnings_by_code.values()),
        "errors_by_code": dict(sorted(errors_by_code.items())),
        "warnings_by_code": dict(sorted(warnings_by_code.items())),
        "error_records": sorted(set(error_records)),
        "duplicate_subject_id": dup_errors,
        "valid": (sum(errors_by_code.values()) + dup_errors) == 0,
        "per_record": per_record,
    }


def summarize_qa(verdicts: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    counts: Counter[str] = Counter()
    acceptable = 0
    total = 0
    issue_counts: Counter[str] = Counter()
    for item in verdicts:
        total += 1
        verdict = str(item.get("verdict") or "")
        counts[verdict] += 1
        if item.get("acceptable") is True:
            acceptable += 1
        for code in item.get("issues") or []:
            issue_counts[str(code)] += 1
    return {
        "total": total,
        "accept": counts.get("accept", 0),
        "revise": counts.get("revise", 0),
        "reject": counts.get("reject", 0),
        "acceptable": acceptable,
        "acceptable_rate": round(acceptable / total, 4) if total else 0.0,
        "issues_by_code": dict(sorted(issue_counts.items())),
        "all_accept": total > 0 and counts.get("accept", 0) == total,
    }


def _auto_warnings(record: Mapping[str, Any], cfg: ValidationConfig) -> list[dict[str, str]]:
    from .editing import warning_is_justified

    issues = validate_answer_list(record.get("russian_synonyms"), cfg)
    out: list[dict[str, str]] = []
    for item in issues:
        if item["severity"] == "warning" and not warning_is_justified(record, item["code"]):
            out.append(item)
    return out


def build_manual_queue(
    records: Iterable[Mapping[str, Any]],
    *,
    qa_results: Mapping[int, Mapping[str, Any]] | None = None,
    cfg: ValidationConfig | None = None,
) -> list[dict[str, Any]]:
    """Build the point-only manual queue (flags / unresolved QA disputes).

    Radicals, kanji, lexical fallbacks and review subjects are **not** added
    just because of their class: only explicit flags enter the queue.
    """
    cfg = cfg or ValidationConfig()
    queue: list[dict[str, Any]] = []
    for rec in records:
        sid = rec.get("subject_id")
        if not isinstance(sid, int):
            continue
        flags: list[str] = []
        status = rec.get("status")
        if status == "stale":
            flags.append("stale")
        review_reasons = list(rec.get("review_reasons") or [])
        if "override_needs_review" in review_reasons or "override_conflict" in review_reasons:
            flags.append("override_conflict")
        if any(str(x).startswith("uncertain") or x == "needs_review" for x in review_reasons):
            flags.append("uncertain")
        qa = (qa_results or {}).get(sid)
        if qa is None and isinstance(rec.get("qa"), Mapping):
            qa = (rec["qa"] or {}).get("agent")  # type: ignore[union-attr]
        if isinstance(qa, Mapping):
            verdict = qa.get("verdict")
            if verdict in ("revise", "reject") and status != "approved":
                codes = ",".join(str(x) for x in (qa.get("issues") or []))
                flags.append(f"qa_{verdict}:{codes}" if codes else f"qa_{verdict}")
            if qa.get("acceptable") is False and status != "approved":
                flags.append("qa_unacceptable")
        for item in _auto_warnings(rec, cfg):
            flags.append(f"warning:{item['code']}")
        # dedupe while preserving order
        seen_flags: list[str] = []
        for flag in flags:
            if flag not in seen_flags:
                seen_flags.append(flag)
        if seen_flags:
            queue.append(
                {
                    "subject_id": sid,
                    "subject_type": rec.get("subject_type"),
                    "level": rec.get("level"),
                    "status": status,
                    "flags": seen_flags,
                    "answers": list(rec.get("russian_synonyms") or []),
                }
            )
    queue.sort(key=lambda q: int(q["subject_id"]))
    return queue


def golden_regression(
    golden: Mapping[str, Any] | Sequence[Mapping[str, Any]],
    predictions: Sequence[Mapping[str, Any]] | Mapping[int, Mapping[str, Any]],
    *,
    qa_results: Mapping[int, Mapping[str, Any]] | None = None,
    cfg: ValidationConfig | None = None,
    threshold: float = 0.95,
) -> dict[str, Any]:
    """Run golden evaluation with the v2 validation config and gates."""
    cfg = cfg or ValidationConfig()
    evaluation = evaluate_golden(golden, predictions, qa_results=qa_results, cfg=cfg)
    summary = evaluation["summary"]
    summary = dict(summary)
    summary["threshold"] = threshold
    summary["match_any_threshold_met"] = summary["match_any_rate"] >= threshold
    summary["acceptable_threshold_met"] = summary["acceptable_rate"] >= threshold
    summary["passed"] = (
        summary["match_any_threshold_met"] and summary["acceptable_threshold_met"]
    )
    return {"summary": summary, "records": evaluation["records"]}


__all__ = [
    "QA_ISSUE_CODES",
    "QA_VERDICTS",
    "build_manual_queue",
    "golden_regression",
    "summarize_qa",
    "validate_batch",
    "validate_qa_verdict",
]
