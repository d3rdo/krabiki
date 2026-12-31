"""Tests for the coverage helpers and classification rules (T1.5)."""

from __future__ import annotations

from krabiki.coverage import (
    RichIndex,
    WarodaiIndex,
    classify_lexical,
    katakana_to_hiragana,
    normalize_reading,
    normalization_variants,
    num,
    pct,
    subject_reading,
)


def vocab(chars: str, reading: str, level: int = 1, *, obj: str = "vocabulary", sid: int = 1) -> dict:
    if obj == "kana_vocabulary":
        readings = []
    else:
        readings = [{"reading": reading, "primary": True, "accepted_answer": True, "type": None}]
    return {
        "id": sid,
        "object": obj,
        "characters": chars,
        "slug": chars,
        "level": level,
        "hidden_at": None,
        "data_updated_at": "2026-01-01T00:00:00Z",
        "meanings": [{"meaning": "x", "primary": True, "accepted_answer": True}],
        "auxiliary_meanings": [],
        "readings": readings,
        "parts_of_speech": [],
    }


def make_rich() -> RichIndex:
    rich = RichIndex()
    rich.direct = {
        ("犬", "いぬ"): {1},
        ("富士山", "ふじさん"): {2},
        ("海魚", "かいぎょ"): {3},
        ("我が", "わが"): {4},
        ("安心", "あんしん"): {5},
        ("正す", "ただす"): {10, 11},
    }
    rich.seq_readings = {
        1: {"いぬ"},
        2: {"ふじさん"},
        3: {"かいぎょ"},
        4: {"わが"},
        5: {"あんしん"},
        6: {"なるほど"},
        7: {"こんにちは"},
        10: {"ただす"},
        11: {"ただす"},
    }
    rich.redirects = {"成程": [(None, 6)]}
    rich.finalize()
    return rich


def test_katakana_to_hiragana():
    assert katakana_to_hiragana("バイキング") == "ばいきんぐ"
    assert katakana_to_hiragana("コーヒー") == "こーひー"
    assert normalize_reading("ヴァイオリン") == "ゔぁいおりん"
    assert normalize_reading("カタカナ") == "かたかな"


def test_subject_reading_primary_and_kana():
    subject = vocab("開く", "ひらく", sid=1)
    subject["readings"].append({"reading": "あく", "primary": False, "accepted_answer": True, "type": None})
    assert subject_reading(subject) == "ひらく"
    assert subject_reading(vocab("バイキング", "", obj="kana_vocabulary")) == "ばいきんぐ"


def test_normalization_variants_edge_and_suru():
    assert list(normalization_variants("我が〜", "わが")) == [("edge_marker", "我が", "わが")]
    assert list(normalization_variants("某〜", "ぼう")) == [("edge_marker", "某", "ぼう")]
    assert list(normalization_variants("〜才", "さい")) == [("edge_marker", "才", "さい")]
    assert list(normalization_variants("安心する", "あんしんする")) == [("suru_stem", "安心", "あんしん")]
    assert list(normalization_variants("食べる", "たべる")) == []


def test_classify_direct_and_multi_sequence():
    rich = make_rich()
    result = classify_lexical(vocab("犬", "いぬ"), rich, {}, WarodaiIndex({}))
    assert result.category == "direct"
    assert result.sequences == [1]
    multi = classify_lexical(vocab("正す", "ただす"), rich, {}, WarodaiIndex({}))
    assert multi.category == "direct"
    assert multi.sequences == [10, 11]


def test_classify_redirect():
    rich = make_rich()
    result = classify_lexical(vocab("成程", "なるほど"), rich, {}, WarodaiIndex({}))
    assert result.category == "redirect"
    assert result.sequences == [6]


def test_classify_normalize_edge_and_suru():
    rich = make_rich()
    edge = classify_lexical(vocab("我が〜", "わが"), rich, {}, WarodaiIndex({}))
    assert edge.category == "normalize"
    assert edge.normalize_kind == "edge_marker"
    assert edge.matched_expression == "我が"
    suru = classify_lexical(vocab("安心する", "あんしんする"), rich, {}, WarodaiIndex({}))
    assert suru.category == "normalize"
    assert suru.normalize_kind == "suru_stem"
    assert suru.sequences == [5]


def test_classify_jmdict_variant_only_with_rich_sequence():
    rich = make_rich()
    jmdict = {("こんにちは", "こんにちは"): {7}}
    result = classify_lexical(
        vocab("こんにちは", "", obj="kana_vocabulary"), rich, jmdict, WarodaiIndex({})
    )
    assert result.category == "jmdict_variant"
    assert result.sequences == [7]
    # A JMdict sequence absent from Rich is not a candidate.
    result = classify_lexical(
        vocab("こんにちは", "", obj="kana_vocabulary"), rich, {("こんにちは", "こんにちは"): {999}}, WarodaiIndex({})
    )
    assert result.category == "no_candidate"


def test_classify_warodai_exact():
    rich = make_rich()
    warodai = WarodaiIndex({("しんじゅく", "新宿"): "008-46-28"})
    result = classify_lexical(vocab("新宿", "しんじゅく"), rich, {}, warodai)
    assert result.category == "warodai_exact"
    assert result.warodai_id == "008-46-28"


def test_classify_reading_only_and_spelling_only():
    rich = make_rich()
    reading_only = classify_lexical(vocab("ふじ山", "ふじさん"), rich, {}, WarodaiIndex({}))
    assert reading_only.category == "reading_only"
    assert reading_only.candidate_expressions == ["富士山"]
    spelling_only = classify_lexical(vocab("海魚", "うみざかな"), rich, {}, WarodaiIndex({}))
    assert spelling_only.category == "spelling_only"
    assert spelling_only.candidate_readings == ["かいぎょ"]


def test_classify_no_candidate():
    rich = make_rich()
    result = classify_lexical(vocab("未知", "みち"), rich, {}, WarodaiIndex({}))
    assert result.category == "no_candidate"
    assert result.sequences == []


def test_number_and_percent_formatting():
    assert num(6836) == "6 836"
    assert pct(0.9904915) == "99,049%"
