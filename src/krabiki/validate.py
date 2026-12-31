"""Automatic validation (§7.3) and golden-set evaluation for Phase 2 PoC."""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_CJK_RE = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\u3005\u3006]")
_HTML_RE = re.compile(r"<[a-zA-Z!/][^>]*>")
_MARKDOWN_RE = re.compile(r"(\*\*|`|^#{1,6}\s)")
_CYRILLIC_RE = re.compile(r"[А-Яа-яЁё]")
_LATIN_RE = re.compile(r"[A-Za-z]")
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_LIST_SEPARATOR_RE = re.compile(r"[;|\n\r]|(?:\s/\s)|、")


def _nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text or "")


def normalize_for_match(text: str) -> str:
    """Loose Russian comparison form (case, ё/е, whitespace, edge punctuation)."""
    value = _nfc(text).lower().replace("ё", "е")
    value = re.sub(r"\s+", " ", value).strip()
    value = value.strip(" .,;:!?")
    return value


def _is_nfc(text: str) -> bool:
    return _nfc(text) == text


@dataclass
class ValidationConfig:
    min_answers: int = 1
    max_answers: int = 4
    hard_max_answers: int = 8
    max_chars: int = 64
    warn_chars: int = 40
    warn_words: int = 5
    allow_cjk: bool = False
    require_cyrillic: bool = True
    forbid_parentheses: bool = False


def _issue(code: str, severity: str, message: str) -> dict[str, str]:
    return {"code": code, "severity": severity, "message": message}


def validate_answer_text(
    answer: Any, cfg: ValidationConfig | None = None
) -> list[dict[str, str]]:
    cfg = cfg or ValidationConfig()
    issues: list[dict[str, str]] = []
    if not isinstance(answer, str):
        return [_issue("not_string", "error", "answer is not a string")]
    if not answer.strip():
        return [_issue("empty", "error", "answer is empty")]
    if answer != answer.strip():
        issues.append(_issue("edge_whitespace", "warning", "leading/trailing whitespace"))
    if not _is_nfc(answer):
        issues.append(_issue("not_nfc", "warning", "answer is not Unicode NFC"))
    if _CONTROL_RE.search(answer) or "\n" in answer or "\r" in answer:
        issues.append(_issue("control_char", "error", "control character/newline"))
    if _HTML_RE.search(answer):
        issues.append(_issue("contains_html", "error", "HTML tag found"))
    if _MARKDOWN_RE.search(answer):
        issues.append(_issue("contains_markdown", "warning", "markdown markup found"))
    if _LIST_SEPARATOR_RE.search(answer):
        issues.append(
            _issue(
                "list_in_one_answer",
                "error",
                "several answers or list separator in one string",
            )
        )
    if _CJK_RE.search(answer) and not cfg.allow_cjk:
        issues.append(_issue("contains_japanese", "error", "Japanese characters in answer"))
    if _LATIN_RE.search(answer):
        issues.append(_issue("contains_latin", "warning", "Latin letters in answer"))
        if cfg.require_cyrillic and not _CYRILLIC_RE.search(answer):
            issues.append(_issue("no_cyrillic", "error", "answer has no Cyrillic letters"))
    if len(answer) > cfg.max_chars:
        issues.append(_issue("too_long", "error", f"longer than {cfg.max_chars} chars"))
    elif len(answer) > cfg.warn_chars:
        issues.append(_issue("long_answer", "warning", "longer than recommended"))
    if len(answer.split()) > cfg.warn_words:
        issues.append(_issue("many_words", "warning", "more than 5 words"))
    if cfg.forbid_parentheses and ("(" in answer or ")" in answer):
        issues.append(_issue("contains_parentheses", "warning", "parentheses in answer"))
    return issues


def validate_answer_list(
    answers: Any, cfg: ValidationConfig | None = None
) -> list[dict[str, str]]:
    cfg = cfg or ValidationConfig()
    issues: list[dict[str, str]] = []
    if not isinstance(answers, list):
        return [_issue("answers_not_list", "error", "answer_ru is not a list")]
    if len(answers) < cfg.min_answers:
        issues.append(_issue("no_answers", "error", "empty answer list"))
    if len(answers) > cfg.hard_max_answers:
        issues.append(
            _issue("too_many_answers", "error", f"more than {cfg.hard_max_answers} answers")
        )
    elif len(answers) > cfg.max_answers:
        issues.append(
            _issue(
                "too_many_answers",
                "error",
                f"more than {cfg.max_answers} answers (PoC limit)",
            )
        )
    seen: set[str] = set()
    for idx, answer in enumerate(answers):
        for item in validate_answer_text(answer, cfg):
            issues.append({**item, "index": idx})
        if isinstance(answer, str):
            norm = normalize_for_match(answer)
            if norm and norm in seen:
                issues.append(
                    {
                        **_issue("duplicate_answer", "error", "duplicate answer"),
                        "index": idx,
                    }
                )
            seen.add(norm)
    return issues


_GENERATION_KEYS = {
    "subject_id",
    "answer_ru",
    "strategy",
    "selected_candidates",
    "reasons",
}


def validate_generation_record(
    record: Any,
    *,
    expected_subject_id: int | None = None,
    cfg: ValidationConfig | None = None,
) -> list[dict[str, str]]:
    cfg = cfg or ValidationConfig()
    issues: list[dict[str, str]] = []
    if not isinstance(record, dict):
        return [_issue("not_object", "error", "output record is not an object")]
    sid = record.get("subject_id")
    if not isinstance(sid, int) or isinstance(sid, bool):
        issues.append(_issue("bad_subject_id", "error", "subject_id must be integer"))
    elif expected_subject_id is not None and sid != expected_subject_id:
        issues.append(
            _issue("subject_id_mismatch", "error", f"expected {expected_subject_id}, got {sid}")
        )
    unknown = set(record) - _GENERATION_KEYS
    if unknown:
        issues.append(
            _issue("unknown_field", "warning", f"unknown fields: {sorted(unknown)}")
        )
    issues.extend(validate_answer_list(record.get("answer_ru"), cfg))
    strategy = record.get("strategy")
    if strategy is not None and strategy not in (
        "dictionary_selection",
        "independent_formulation",
    ):
        issues.append(_issue("bad_strategy", "error", f"unexpected strategy {strategy!r}"))
    if not strategy:
        issues.append(_issue("missing_strategy", "warning", "strategy is missing"))
    selected = record.get("selected_candidates")
    if selected is not None:
        if not isinstance(selected, list):
            issues.append(_issue("bad_selected_candidates", "error", "must be a list"))
        else:
            for idx, item in enumerate(selected):
                if not (
                    isinstance(item, dict)
                    and isinstance(item.get("sequence"), int)
                    and isinstance(item.get("sense_idx"), int)
                ):
                    issues.append(
                        {
                            **_issue(
                                "bad_selected_candidates",
                                "error",
                                "candidate ref must be {sequence:int, sense_idx:int}",
                            ),
                            "index": idx,
                        }
                    )
    reasons = record.get("reasons")
    if not isinstance(reasons, list) or not reasons:
        issues.append(_issue("missing_reasons", "error", "reasons must be a non-empty list"))
    else:
        if len(reasons) > 5:
            issues.append(_issue("too_many_reasons", "warning", "more than 5 reasons"))
        for idx, reason in enumerate(reasons):
            if not isinstance(reason, str) or not reason.strip():
                issues.append(
                    {
                        **_issue("bad_reason", "error", "reason must be a non-empty string"),
                        "index": idx,
                    }
                )
    return issues


def _summarize_issues(issues: list[dict[str, Any]]) -> dict[str, int]:
    errors = sum(1 for i in issues if i["severity"] == "error")
    warnings = sum(1 for i in issues if i["severity"] == "warning")
    return {"errors": errors, "warnings": warnings}


def validate_generation_outputs(
    records: list[Any],
    expected_ids: list[int] | None = None,
    cfg: ValidationConfig | None = None,
) -> dict[str, Any]:
    """Validate a full generation output against the expected subject IDs."""
    cfg = cfg or ValidationConfig()
    seen: dict[int, int] = {}
    per_record: list[dict[str, Any]] = []
    global_issues: list[dict[str, Any]] = []
    for record in records:
        sid = record.get("subject_id") if isinstance(record, dict) else None
        issues = validate_generation_record(record, cfg=cfg)
        if isinstance(sid, int):
            seen[sid] = seen.get(sid, 0) + 1
            if seen[sid] > 1:
                issues.append(_issue("duplicate_subject_id", "error", f"duplicate {sid}"))
        per_record.append(
            {
                "subject_id": sid,
                "issues": issues,
                **_summarize_issues(issues),
            }
        )
    if expected_ids is not None:
        expected = set(expected_ids)
        got = set(seen)
        missing = sorted(expected - got)
        unknown = sorted(got - expected)
        if missing:
            global_issues.append(
                _issue("missing_subjects", "error", f"{len(missing)} subjects missing")
            )
        if unknown:
            global_issues.append(
                _issue("unknown_subjects", "error", f"{len(unknown)} unknown subjects")
            )
    else:
        missing, unknown = [], []

    all_issues = [i for r in per_record for i in r["issues"]]
    summary = _summarize_issues(all_issues + global_issues)
    error_records = [r["subject_id"] for r in per_record if r["errors"]]
    return {
        "records": len(records),
        "expected": len(expected_ids) if expected_ids is not None else None,
        "missing_subject_ids": missing,
        "unknown_subject_ids": unknown,
        "error_records": error_records,
        "errors": summary["errors"],
        "warnings": summary["warnings"],
        "valid": summary["errors"] == 0 and not missing and not unknown,
        "global_issues": global_issues,
        "per_record": per_record,
    }


def check_golden_file(
    golden: dict[str, Any], cfg: ValidationConfig | None = None
) -> dict[str, Any]:
    """Check a golden-set file for structure and filled answers."""
    cfg = cfg or ValidationConfig(
        min_answers=1, max_answers=8, hard_max_answers=8, require_cyrillic=True
    )
    records = golden.get("records") if isinstance(golden, dict) else golden
    if not isinstance(records, list):
        return {"ok": False, "error": "missing records list"}
    seen: set[int] = set()
    filled = 0
    pending = 0
    issues_by_subject: dict[int, list[dict[str, Any]]] = {}
    warnings_by_subject: dict[int, list[dict[str, Any]]] = {}
    for idx, rec in enumerate(records):
        if not isinstance(rec, dict):
            issues_by_subject[-1] = [_issue("bad_record", "error", f"record {idx} not object")]
            continue
        sid = rec.get("subject_id")
        if not isinstance(sid, int):
            issues_by_subject[-1] = [_issue("bad_subject_id", "error", f"record {idx}")]
            continue
        if sid in seen:
            issues_by_subject.setdefault(sid, []).append(
                _issue("duplicate_subject_id", "error", "duplicate subject id")
            )
        seen.add(sid)
        answers = rec.get("golden_answers")
        if not isinstance(answers, list):
            issues_by_subject.setdefault(sid, []).append(
                _issue("golden_answers_not_list", "error", "golden_answers must be list")
            )
            continue
        if len(answers) == 0:
            pending += 1
            continue
        filled += 1
        issues = validate_answer_list(answers, cfg)
        notes = rec.get("golden_notes", "")
        if notes is not None and not isinstance(notes, str):
            issues.append(_issue("bad_golden_notes", "error", "golden_notes must be string"))
        errs = [i for i in issues if i["severity"] == "error"]
        warns = [i for i in issues if i["severity"] == "warning"]
        if errs:
            issues_by_subject.setdefault(sid, []).extend(errs)
        if warns:
            warnings_by_subject.setdefault(sid, []).extend(warns)

    return {
        "total": len(records),
        "filled": filled,
        "pending": pending,
        "subjects_with_errors": len(issues_by_subject),
        "issues_by_subject": issues_by_subject,
        "warnings_by_subject": warnings_by_subject,
        "ok": len(issues_by_subject) == 0,
        "complete": pending == 0 and len(records) > 0,
    }


def load_records(path: str) -> list[dict[str, Any]]:
    """Load generation records from JSONL or JSON (list or {records:[...]})."""
    text = Path(path).read_text(encoding="utf-8").strip()
    if not text:
        return []
    if text.startswith("[") or text.startswith("{"):
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            data = None
        if data is not None:
            if isinstance(data, list):
                return data
            if isinstance(data, dict):
                for key in ("records", "outputs", "predictions"):
                    if isinstance(data.get(key), list):
                        return data[key]
                if "subject_id" in data:
                    return [data]
    records: list[dict[str, Any]] = []
    for line in text.splitlines():
        line = line.strip()
        if line:
            records.append(json.loads(line))
    return records


def evaluate_golden(
    golden: dict[str, Any],
    predictions: list[dict[str, Any]] | dict[int, dict[str, Any]],
    *,
    qa_results: dict[int, dict[str, Any]] | None = None,
    cfg: ValidationConfig | None = None,
) -> dict[str, Any]:
    """Compare generated answers with the filled part of the golden set.

    ``strict_set_match`` is a conservative automatic proxy: every generated
    answer must be among the golden answers and at least one must match.  If
    ``qa_results`` (per-subject ``acceptable`` verdicts) are supplied, the
    reported ``acceptable_rate`` uses them; otherwise it equals
    ``strict_set_match_rate`` and is labelled as a proxy.
    """
    cfg = cfg or ValidationConfig()
    records = golden.get("records", golden) if isinstance(golden, dict) else golden
    pred_map: dict[int, dict[str, Any]] = {}
    if isinstance(predictions, dict):
        pred_map = {int(k): v for k, v in predictions.items()}
    else:
        for pred in predictions:
            sid = pred.get("subject_id")
            if isinstance(sid, int):
                pred_map[sid] = pred

    answered = [
        rec
        for rec in records
        if isinstance(rec.get("golden_answers"), list) and rec["golden_answers"]
    ]
    per_subject: list[dict[str, Any]] = []
    totals = {
        "golden_answered": len(answered),
        "predicted": 0,
        "structural_valid": 0,
        "match_any": 0,
        "strict_set_match": 0,
        "golden_coverage_sum": 0.0,
        "acceptable": 0,
    }
    for rec in answered:
        sid = rec["subject_id"]
        gold_answers = rec["golden_answers"]
        gold_norm = [normalize_for_match(a) for a in gold_answers]
        gold_set = set(gold_norm)
        pred = pred_map.get(sid)
        entry: dict[str, Any] = {
            "subject_id": sid,
            "object": rec.get("object"),
            "golden_answers": gold_answers,
        }
        if pred is None:
            entry.update(
                {
                    "predicted": None,
                    "issues": [_issue("missing_prediction", "error", "no prediction")],
                    "match_any": False,
                    "strict_set_match": False,
                    "golden_coverage": 0.0,
                    "acceptable": False,
                }
            )
            per_subject.append(entry)
            continue
        totals["predicted"] += 1
        answers = pred.get("answer_ru") if isinstance(pred, dict) else None
        issues = validate_generation_record(pred, expected_subject_id=sid, cfg=cfg)
        errs = sum(1 for i in issues if i["severity"] == "error")
        structural_valid = errs == 0
        pred_norm = (
            [normalize_for_match(a) for a in answers if isinstance(a, str)]
            if isinstance(answers, list)
            else []
        )
        matched = [a for a in pred_norm if a in gold_set]
        match_any = len(matched) > 0
        strict_set = (
            structural_valid
            and len(pred_norm) > 0
            and all(a in gold_set for a in pred_norm)
            and match_any
        )
        coverage = (
            len([g for g in gold_norm if g in set(pred_norm)]) / len(gold_norm)
            if gold_norm
            else 0.0
        )
        qa_accept = None
        if qa_results and sid in qa_results:
            qa_accept = bool(qa_results[sid].get("acceptable"))
        acceptable = qa_accept if qa_accept is not None else strict_set
        if structural_valid:
            totals["structural_valid"] += 1
        totals["match_any"] += int(match_any)
        totals["strict_set_match"] += int(strict_set)
        totals["golden_coverage_sum"] += coverage
        totals["acceptable"] += int(bool(acceptable))
        entry.update(
            {
                "predicted": answers,
                "issues": issues,
                "structural_valid": structural_valid,
                "match_any": match_any,
                "strict_set_match": strict_set,
                "golden_coverage": round(coverage, 3),
                "qa_acceptable": qa_accept,
                "acceptable": bool(acceptable),
            }
        )
        per_subject.append(entry)

    n = totals["golden_answered"]
    denom = n or 1
    summary = {
        "golden_answered": n,
        "predicted": totals["predicted"],
        "structural_valid_rate": round(totals["structural_valid"] / denom, 4),
        "match_any_rate": round(totals["match_any"] / denom, 4),
        "strict_set_match_rate": round(totals["strict_set_match"] / denom, 4),
        "mean_golden_coverage": round(totals["golden_coverage_sum"] / denom, 4),
        "acceptable_rate": round(totals["acceptable"] / denom, 4),
        "acceptable_source": "qa_results" if qa_results else "strict_set_proxy",
        "threshold_95_percent": round(totals["acceptable"] / denom, 4) >= 0.95,
    }
    return {"summary": summary, "records": per_subject}
