"""QA batch validation, verdicts, point manual queue and 50-card audit rules."""

from __future__ import annotations

from krabiki.audit import evaluate_audit, level_band, stratified_audit_sample
from krabiki.qa import (
    build_manual_queue,
    golden_regression,
    summarize_qa,
    validate_batch,
    validate_qa_verdict,
)
from krabiki.validate import ValidationConfig


def rec(sid, *, type_="vocabulary", level=1, cls="exact", status="approved", answers=None, qa=None, review_reasons=None):
    return {
        "subject_id": sid,
        "subject_type": type_,
        "level": level,
        "class": cls,
        "status": status,
        "russian_synonyms": list(answers or ["слово"]),
        "reasons": ["x"],
        "review_reasons": list(review_reasons or [cls]),
        "qa": qa or {"agent": {"verdict": "accept", "acceptable": True, "issues": [], "corrected_answers": [], "comment": ""}},
        "manual_override": False,
        "overrides": [],
    }


def test_validate_batch_and_qa_verdicts():
    records = [
        {"subject_id": 1, "russian_synonyms": ["один"]},
        {"subject_id": 2, "russian_synonyms": ["два; три"]},
        {"subject_id": 3, "russian_synonyms": ["всё", "все"]},
        {"subject_id": 4, "russian_synonyms": ["слово"]},
        {"subject_id": 4, "russian_synonyms": ["слово"]},
    ]
    report = validate_batch(records)
    assert report["records"] == 5
    assert report["valid"] is False
    assert report["duplicate_subject_id"] == 1
    assert "list_in_one_answer" in report["errors_by_code"]
    assert "duplicate_answer" in report["errors_by_code"]
    assert 2 in report["error_records"]

    good = {
        "subject_id": 1,
        "acceptable": True,
        "verdict": "accept",
        "issues": [],
        "corrected_answers": [],
        "comment": "ok",
    }
    assert validate_qa_verdict(good) == []
    revise = {
        "subject_id": 1,
        "acceptable": False,
        "verdict": "revise",
        "issues": ["wrong_meaning"],
        "corrected_answers": ["правильно"],
        "comment": "fix",
    }
    assert validate_qa_verdict(revise) == []
    assert any(
        i["code"] == "missing_corrected_answers"
        for i in validate_qa_verdict({**revise, "corrected_answers": []})
    )
    assert any(
        i["code"] == "inconsistent_verdict"
        for i in validate_qa_verdict({**good, "acceptable": False})
    )
    assert any(
        i["code"] == "bad_issue_code"
        for i in validate_qa_verdict({**revise, "issues": ["nonsense"]})
    )

    summary = summarize_qa([good, revise])
    assert summary["total"] == 2
    assert summary["accept"] == 1 and summary["revise"] == 1
    assert summary["acceptable_rate"] == 0.5
    assert summary["all_accept"] is False
    assert summary["issues_by_code"] == {"wrong_meaning": 1}


def test_manual_queue_is_point_only_not_by_class():
    clean = [
        rec(1, type_="radical", cls="fallback", status="approved"),
        rec(2, type_="kanji", cls="fallback", status="approved"),
        rec(3, type_="vocabulary", cls="fallback", status="approved"),
        rec(4, type_="vocabulary", cls="review", status="approved"),
    ]
    assert build_manual_queue(clean) == []

    flagged = [
        rec(10, status="qa_revise", qa={"agent": {"verdict": "revise", "acceptable": False, "issues": ["wrong_meaning"]}}),
        rec(11, answers=["очень длинное слово " * 5]),  # > 5 words/fewer? make warning below
        rec(12, status="stale"),
        rec(13, review_reasons=["exact", "override_needs_review"]),
        rec(14, review_reasons=["exact", "uncertain"]),
        rec(15, answers=["a" * 50]),  # no cyrillic error + latin warning -> warning
    ]
    # Use a clearly warned answer (>40 chars but valid Cyrillic).
    flagged[1]["russian_synonyms"] = ["очень длинное русское слово для проверки предупреждения"]
    flagged[5]["russian_synonyms"] = ["а" * 48]  # 48 chars -> warning long_answer
    queue = build_manual_queue(flagged)
    by_id = {q["subject_id"]: q for q in queue}
    assert set(by_id) == {10, 11, 12, 13, 14, 15}
    assert any(f.startswith("qa_revise") for f in by_id[10]["flags"])
    assert any(f.startswith("warning:") for f in by_id[11]["flags"])
    assert "stale" in by_id[12]["flags"]
    assert "override_conflict" in by_id[13]["flags"]
    assert "uncertain" in by_id[14]["flags"]
    assert any(f.startswith("warning:") for f in by_id[15]["flags"])
    # A justified warning does not enter the queue.
    justified = rec(16, answers=["а" * 48], review_reasons=["exact", "long_answer"])
    assert build_manual_queue([justified]) == []


def test_stratified_audit_sample_deterministic_and_covers_types():
    records = []
    sid = 1
    specs = [
        ("radical", 491, [1, 11, 21, 31, 41, 51]),
        ("kanji", 2104, [1, 11, 21, 31, 41, 51]),
        ("vocabulary", 6776, [1, 11, 21, 31, 41, 51]),
        ("kana_vocabulary", 60, [1, 11, 21, 31]),
    ]
    for type_, count, levels in specs:
        classes = ["exact", "review", "fallback"]
        for i in range(count):
            records.append(
                rec(
                    sid,
                    type_=type_,
                    level=levels[i % len(levels)] + (i % 10),
                    cls=classes[i % len(classes)],
                )
            )
            sid += 1
    sample1 = stratified_audit_sample(records, n=50, seed="1.0.0")
    sample2 = stratified_audit_sample(records, n=50, seed="1.0.0")
    sample3 = stratified_audit_sample(records, n=50, seed="2.0.0")
    assert len(sample1) == 50
    assert [r["subject_id"] for r in sample1] == [r["subject_id"] for r in sample2]
    assert [r["subject_id"] for r in sample1] != [r["subject_id"] for r in sample3]
    assert len({r["subject_id"] for r in sample1}) == 50
    assert {r["subject_type"] for r in sample1} == {
        "radical",
        "kanji",
        "vocabulary",
        "kana_vocabulary",
    }
    # small input returns min(50, N)
    assert len(stratified_audit_sample(records[:5], n=50, seed="x")) == 5
    assert level_band(1) == "1-10" and level_band(10) == "1-10"
    assert level_band(11) == "11-20" and level_band(60) == "51-60"
    assert level_band(None) == "unknown"


def test_audit_threshold_7_percent_and_systematic():
    def verdicts(n, bad, code="wrong_meaning", codes=None):
        rows = [{"subject_id": i, "verdict": "accept"} for i in range(n - bad)]
        if codes is None:
            codes = [code] * bad
        rows += [
            {"subject_id": 100 + i, "verdict": "revise", "issue_code": codes[i]}
            for i in range(bad)
        ]
        return rows

    ok3 = evaluate_audit(verdicts(50, 3))
    assert ok3["unacceptable"] == 3
    assert ok3["unacceptable_rate"] == 0.06
    assert ok3["threshold_ok"] is True
    assert ok3["passed"] is False  # 3 identical codes -> systematic flag
    ok2 = evaluate_audit(verdicts(50, 2, codes=["wrong_meaning", "wrong_name"]))
    assert ok2["threshold_ok"] is True and ok2["passed"] is True
    stop4 = evaluate_audit(verdicts(50, 4))
    assert stop4["unacceptable"] == 4
    assert stop4["unacceptable_rate"] == 0.08
    assert stop4["threshold_ok"] is False
    assert stop4["passed"] is False
    # different single issue codes avoid systematic flag but threshold still applies
    mixed = [
        {"subject_id": 1, "verdict": "accept"},
        {"subject_id": 2, "verdict": "revise", "issue_code": "wrong_meaning"},
        {"subject_id": 3, "verdict": "reject", "issue_code": "wrong_name"},
    ] + [{"subject_id": i, "verdict": "accept"} for i in range(4, 51)]
    report = evaluate_audit(mixed)
    assert report["unacceptable"] == 2 and report["threshold_ok"] is True
    assert report["systematic_codes"] == []
    assert report["passed"] is True


def test_golden_regression_wrapper():
    golden = {
        "records": [
            {"subject_id": 1, "golden_answers": ["один"]},
            {"subject_id": 2, "golden_answers": ["два"]},
        ]
    }
    preds = [
        {
            "subject_id": 1,
            "answer_ru": ["один"],
            "strategy": "dictionary_selection",
            "selected_candidates": [],
            "reasons": ["x"],
        },
        {
            "subject_id": 2,
            "answer_ru": ["два"],
            "strategy": "dictionary_selection",
            "selected_candidates": [],
            "reasons": ["x"],
        },
    ]
    report = golden_regression(golden, preds, cfg=ValidationConfig())
    assert report["summary"]["passed"] is True
    assert report["summary"]["match_any_rate"] == 1.0
    assert report["summary"]["acceptable_rate"] == 1.0
