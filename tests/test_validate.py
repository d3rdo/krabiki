import json

from krabiki.llm import (
    build_generation_messages,
    compact_subject,
    load_json,
    split_prompt,
    write_generation_requests,
)
from krabiki.validate import (
    ValidationConfig,
    check_golden_file,
    evaluate_golden,
    validate_answer_list,
    validate_generation_outputs,
    validate_generation_record,
)


def codes(issues):
    return {i["code"] for i in issues}


def test_answer_validation_positive_and_negative():
    cfg = ValidationConfig()
    assert validate_answer_list(["открываться", "открывать"], cfg) == []

    issues = validate_answer_list(["открывать; открываться"], cfg)
    assert "list_in_one_answer" in codes(issues)

    issues = validate_answer_list(["есть", "Есть"], cfg)
    assert "duplicate_answer" in codes(issues)

    issues = validate_answer_list(["есть", "есть"], cfg)
    assert "duplicate_answer" in codes(issues)

    issues = validate_answer_list(["открывать", "ёлка", "ёлка"], cfg)
    assert "duplicate_answer" in codes(issues)

    issues = validate_answer_list(["открывать"], cfg)
    assert issues == []

    issues = validate_answer_list(["ひらく"], cfg)
    assert "contains_japanese" in codes(issues)

    issues = validate_answer_list(["<b>открывать</b>"], cfg)
    assert "contains_html" in codes(issues)

    issues = validate_answer_list(["open"], cfg)
    assert "no_cyrillic" in codes(issues)
    assert "contains_latin" in codes(issues)

    issues = validate_answer_list([], cfg)
    assert "no_answers" in codes(issues)

    issues = validate_answer_list(["один", "два", "три", "четыре", "пять"], cfg)
    assert "too_many_answers" in codes(issues)

    issues = validate_answer_list(["   "], cfg)
    assert "empty" in codes(issues)


def test_validate_generation_record_and_outputs():
    good = {
        "subject_id": 1,
        "answer_ru": ["открываться"],
        "strategy": "dictionary_selection",
        "selected_candidates": [{"sequence": 1, "sense_idx": 1}],
        "reasons": ["смысл 1 совпадает"],
    }
    assert validate_generation_record(good) == []

    bad = {**good, "answer_ru": ["открываться", "открываться"]}
    assert "duplicate_answer" in codes(validate_generation_record(bad))

    mismatched = {**good, "subject_id": 2}
    assert "subject_id_mismatch" in codes(
        validate_generation_record(mismatched, expected_subject_id=1)
    )

    report = validate_generation_outputs([good], expected_ids=[1, 2])
    assert report["missing_subject_ids"] == [2]
    assert report["valid"] is False

    report = validate_generation_outputs([good, good], expected_ids=[1])
    assert report["valid"] is False
    assert report["unknown_subject_ids"] == []
    record_issues = report["per_record"][1]["issues"]
    assert "duplicate_subject_id" in codes(record_issues)


def test_golden_check_and_evaluate():
    golden = {
        "records": [
            {
                "subject_id": 1,
                "object": "vocabulary",
                "golden_answers": [],
                "golden_notes": "",
            },
            {
                "subject_id": 2,
                "object": "vocabulary",
                "golden_answers": ["открывать"],
                "golden_notes": "",
            },
            {
                "subject_id": 3,
                "object": "vocabulary",
                "golden_answers": ["большой", "огромный"],
                "golden_notes": "",
            },
        ]
    }
    check = check_golden_file(golden)
    assert check["total"] == 3
    assert check["filled"] == 2
    assert check["pending"] == 1
    assert check["ok"] is True
    assert check["complete"] is False

    invalid = {
        "records": [
            {
                "subject_id": 1,
                "golden_answers": ["открывать; закрывать"],
                "golden_notes": "",
            }
        ]
    }
    assert check_golden_file(invalid)["ok"] is False

    predictions = [
        {
            "subject_id": 2,
            "answer_ru": ["открывать"],
            "strategy": "dictionary_selection",
            "selected_candidates": [],
            "reasons": ["x"],
        },
        {
            "subject_id": 3,
            "answer_ru": ["Большой", "огромный"],
            "strategy": "dictionary_selection",
            "selected_candidates": [],
            "reasons": ["x"],
        },
    ]
    evaluation = evaluate_golden(golden, predictions)
    summary = evaluation["summary"]
    assert summary["golden_answered"] == 2
    assert summary["match_any_rate"] == 1.0
    assert summary["strict_set_match_rate"] == 1.0
    assert summary["acceptable_rate"] == 1.0
    assert summary["acceptable_source"] == "strict_set_proxy"

    # extra non-golden answer makes strict proxy fail
    extra = [predictions[0], {**predictions[1], "answer_ru": ["большой", "громадный"]}]
    summary2 = evaluate_golden(golden, extra)["summary"]
    assert summary2["match_any_rate"] == 1.0
    assert summary2["strict_set_match_rate"] == 0.5

    # QA verdicts override the proxy and are reported explicitly
    qa = {2: {"acceptable": True}, 3: {"acceptable": False}}
    summary3 = evaluate_golden(golden, extra, qa_results=qa)["summary"]
    assert summary3["acceptable_rate"] == 0.5
    assert summary3["acceptable_source"] == "qa_results"


def test_prompt_and_dry_run_requests(tmp_path):
    from pathlib import Path

    if not (Path(__file__).resolve().parents[1] / "prompts" / "generation-v1.md").exists():
        import pytest

        pytest.skip("prompt files are not part of the published repository")
    system, user = split_prompt("prompts/generation-v1.md")
    assert "JSON" in system
    assert "{{SUBJECT_JSON}}" in user

    shortlist = {
        "subject_id": 7771,
        "object": "vocabulary",
        "level": 30,
        "characters": "成程",
        "slug": "成程",
        "readings": ["なるほど"],
        "accepted_readings": ["なるほど"],
        "primary_reading": "なるほど",
        "parts_of_speech": ["adverb", "expression"],
        "accepted_meanings": ["I See"],
        "rejected_meanings": [],
        "whitelist": ["Got It"],
        "blacklist": [],
        "class": "review",
        "reasons": ["spelling_only", "redirect_resolved"],
        "candidates": [
            {
                "sequence": 1375820,
                "expression": "なるほど",
                "reading": "なるほど",
                "match_type": "redirect",
                "matched_subject_reading": "成程",
                "score": 200,
                "rules": "",
                "tags": "",
                "pos": ["adv"],
                "pos_match": True,
                "senses": [
                    {
                        "sense_idx": 1,
                        "group_idx": 1,
                        "pos": ["adv"],
                        "pos_match": True,
                        "glosses": ["вот как", "понятно"],
                        "constraints": {},
                    }
                ],
                "reasons": ["redirect_resolved"],
                "flags": [],
                "redirect": {"from_sequence": -1375820, "target": "なるほど", "depth": 1},
            }
        ],
    }
    payload = compact_subject(shortlist)
    assert payload["subject_id"] == 7771
    assert payload["readings"] == ["なるほど"]
    assert payload["dictionary_candidates"][0]["senses"][0]["glosses"] == [
        "вот как",
        "понятно",
    ]
    assert payload["dictionary_candidates"][0]["redirect"]["from_sequence"] == -1375820

    # fallback records never pass candidate glosses to the LLM
    fallback = {
        **shortlist,
        "subject_id": 9334,
        "class": "fallback",
        "reasons": ["reading_only"],
        "candidates": [],
        "weak_candidates": [
            {"sequence": 1, "expression": "レント", "reading": "レント", "senses": []}
        ],
    }
    assert compact_subject(fallback)["dictionary_candidates"] == []

    messages = build_generation_messages(shortlist)
    assert messages[0]["role"] == "system"
    assert json.loads(messages[1]["content"].split("JSON):\n", 1)[1].rsplit("\n\nВерни", 1)[0])[
        "subject_id"
    ] == 7771

    schema = load_json("prompts/schemas/generation.schema.json")
    assert schema["required"] == [
        "subject_id",
        "answer_ru",
        "strategy",
        "selected_candidates",
        "reasons",
    ]

    out = tmp_path / "req.jsonl"
    summary = write_generation_requests(
        {7771: shortlist}, [7771], out, model="gpt-5-mini"
    )
    assert summary["requests"] == 1
    lines = out.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    req = json.loads(lines[0])
    assert req["custom_id"] == "gen-007771"
    assert req["subject_id"] == 7771
    assert req["response_format"]["type"] == "json_schema"
    assert len(req["messages"]) == 2
    assert summary["estimated_cost_usd"] > 0
