"""Guidelines v2 artifacts, frozen v1 hashes, 64-char limit and radical/kanji rules."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from krabiki.editing import compose_kanji_synonyms, compose_radical_synonyms
from krabiki.validate import ValidationConfig, validate_answer_list

ROOT = Path(__file__).resolve().parents[1]

V1_HASHES = {
    "prompts/guidelines-v1.md": "a79682c093954b7609aae6ff155d2a0d4e8bf8b7f353d484b5d8bb0fdf6717f8",
    "prompts/generation-v1.md": "06a4ee21ecaff1d417dcc2155b3e0af4310d487595cb6a9f8fbad1a055657b1b",
    "prompts/qa-v1.md": "e350a216236434d614988eff6688a3cba34132931bef61d190b47eed6f9a2145",
    "prompts/schemas/generation.schema.json": "9024ec47c1cc0e343181b9e3ed4bdd530dae0302714ec9a6f69e378735b35b00",
    "prompts/schemas/qa.schema.json": "0fadc27a38a859d4859c4c1d407274c69f23c0dbb44e1128eb1c4810e93de537",
}


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.mark.skipif(
    not (ROOT / "prompts").is_dir(),
    reason="prompt files are not part of the published repository",
)
def test_v1_prompts_frozen_and_v2_created():
    for rel, expected in V1_HASHES.items():
        assert sha(ROOT / rel) == expected, rel
    v2_files = [
        "prompts/guidelines-v2.md",
        "prompts/generation-v2.md",
        "prompts/qa-v2.md",
        "prompts/schemas/generation-v2.schema.json",
        "prompts/schemas/qa-v2.schema.json",
    ]
    for rel in v2_files:
        path = ROOT / rel
        assert path.exists(), rel
        assert sha(path) != V1_HASHES.get(rel.replace("-v2", "-v1"))
        assert len(sha(path)) == 64
    guidelines = (ROOT / "prompts/guidelines-v2.md").read_text(encoding="utf-8")
    assert "буквальный перевод" in guidelines
    assert "KANJIDIC2" in guidelines
    assert "64" in guidelines
    gen = (ROOT / "prompts/generation-v2.md").read_text(encoding="utf-8")
    assert "Радикалы (v2)" in gen and "Кандзи (v2)" in gen
    qa = (ROOT / "prompts/qa-v2.md").read_text(encoding="utf-8")
    assert "Специальные типы (v2)" in qa
    gen_schema = json.loads((ROOT / "prompts/schemas/generation-v2.schema.json").read_text(encoding="utf-8"))
    assert gen_schema["title"] == "krabiki_generation_v2"
    assert gen_schema["properties"]["answer_ru"]["items"]["maxLength"] == 64
    qa_schema = json.loads((ROOT / "prompts/schemas/qa-v2.schema.json").read_text(encoding="utf-8"))
    assert qa_schema["title"] == "krabiki_qa_v2"


def test_max_chars_default_is_64():
    cfg = ValidationConfig()
    assert cfg.max_chars == 64
    assert cfg.min_answers == 1 and cfg.max_answers == 4 and cfg.hard_max_answers == 8
    assert cfg.warn_chars == 40 and cfg.warn_words == 5
    answer64 = "а" * 64
    answer65 = "а" * 65
    issues64 = validate_answer_list([answer64], cfg)
    assert all(i["severity"] != "error" for i in issues64)
    assert {i["code"] for i in issues64} == {"long_answer"}
    issues = validate_answer_list([answer65], cfg)
    assert {i["code"] for i in issues} == {"too_long"}
    assert all(i["severity"] == "error" for i in issues)
    # 41 chars -> warning only (unless words <=5)
    issues41 = validate_answer_list(["а" * 41], cfg)
    assert {i["code"] for i in issues41} == {"long_answer"}
    assert all(i["severity"] == "warning" for i in issues41)


def test_radical_and_kanji_v2_composition():
    # Radical: 1-2 literal answers, dedup, literal priority.
    assert compose_radical_synonyms(["земля", "поверхность земли", "третий"]) == [
        "земля",
        "поверхность земли",
    ]
    assert compose_radical_synonyms(["Земля", "земля"]) == ["Земля"]
    assert compose_radical_synonyms(["холмы"]) == ["холмы"]

    # Kanji: literal first, then KANJIDIC2, dedup, max 4.
    assert compose_kanji_synonyms(
        ["жизнь"], ["жизнь", "настоящий", "подлинный", "рождение", "лишнее"]
    ) == ["жизнь", "настоящий", "подлинный", "рождение"]
    assert compose_kanji_synonyms(["один"], ["один", "единица"]) == ["один", "единица"]
    # 々 (id 856) has no KANJIDIC2 entry: literal-only even if extra passed.
    assert compose_kanji_synonyms(["повтор", "повторение"], ["нечто"], has_kanjidic2=False) == [
        "повтор",
        "повторение",
    ]
    # Results fit the validator.
    assert validate_answer_list(["жизнь", "настоящий", "подлинный", "рождение"]) == []
