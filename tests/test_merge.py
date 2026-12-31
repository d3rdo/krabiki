"""Pure merge rules (report §9.2)."""

from __future__ import annotations

from krabiki.merge import merge_synonyms, normalize_key, unique_synonyms


def test_normalize_key_nfc_trim_whitespace_casefold_keeps_yo():
    assert normalize_key("  Кошка  ") == "кошка"
    assert normalize_key("кошка\t мышь") == "кошка мышь"
    assert normalize_key("всё") != normalize_key("все")
    assert normalize_key("всё", fold_yo=True) == normalize_key("все", fold_yo=True)
    # NFC: decomposed "й" equals composed "й"
    assert normalize_key("и\u0306") == normalize_key("й")


def test_merge_keeps_before_order_and_spelling_adds_only_new():
    plan = merge_synonyms(["Мой ответ", "кошка"], ["кошка", "кот", "Кот "])
    assert plan.before == ["Мой ответ", "кошка"]
    assert plan.added == ["кот"]
    assert plan.target == ["Мой ответ", "кошка", "кот"]
    assert plan.skipped_existing == ["кошка"]
    assert plan.skipped_duplicate == ["Кот "]
    assert plan.overflow == []


def test_merge_does_not_fold_yo_by_default():
    plan = merge_synonyms(["все"], ["всё"])
    assert plan.added == ["всё"]
    assert plan.target == ["все", "всё"]
    plan_folded = merge_synonyms(["все"], ["всё"], fold_yo=True)
    assert plan_folded.added == []


def test_merge_respects_limit_and_user_values_win():
    before = ["a", "b", "c"]
    plan = merge_synonyms(before, ["d", "e", "f"], limit=4)
    assert plan.target == ["a", "b", "c", "d"]
    assert plan.added == ["d"]
    assert plan.overflow == ["e", "f"]


def test_merge_overflow_skips_duplicates_of_overflow_items():
    plan = merge_synonyms(["a"], ["b", "c", "b"], limit=2)
    assert plan.added == ["b"]
    assert plan.overflow == ["c"]
    assert plan.target == ["a", "b"]


def test_merge_empty_desired_is_noop():
    plan = merge_synonyms(["a"], [])
    assert plan.added == []
    assert plan.target == ["a"]
    assert plan.changed is False


def test_merge_skips_empty_and_dedupes_desired():
    plan = merge_synonyms([], ["x", " ", "X", "y"])
    assert plan.added == ["x", "y"]
    assert plan.skipped_invalid == [" "]
    assert plan.skipped_duplicate == ["X"]


def test_unique_synonyms_keeps_first_spelling():
    assert unique_synonyms(["кот", "кот ", "Кот", "кошка"]) == ["кот", "кошка"]
    assert unique_synonyms(["все", "всё"]) == ["все", "всё"]
