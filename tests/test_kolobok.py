import json
import zipfile

from krabiki.kolobok import (
    build_derived,
    katakana_to_hiragana,
    nfc,
    normalize_reading,
    parse_row,
    strip_edge_markers,
    strip_redirect_parenthetical,
)
from krabiki.matching import (
    KolobokStore,
    build_sqlite_store,
    match_subject,
    pos_match,
    resolve_redirect,
)


# ---------------------------------------------------------------------------
# Tiny Rich structured-content builders
# ---------------------------------------------------------------------------


def span_tag(text, content, code=None):
    data = {"class": "tag", "content": content}
    if code:
        data["code"] = code
    return {"tag": "span", "content": text, "data": data}


def glossary_ul(items):
    lis = [{"tag": "li", "content": item} for item in items]
    return {"tag": "ul", "data": {"content": "glossary"}, "content": lis}


def sense_node(*children):
    return {"tag": "li", "data": {"content": "sense"}, "content": list(children)}


def sense_group(*children):
    return {
        "tag": "li",
        "data": {"content": "sense-group"},
        "content": list(children),
    }


def glossary_tree(groups):
    return [
        {
            "type": "structured-content",
            "content": [
                *groups,
                {
                    "tag": "div",
                    "data": {"content": "attribution"},
                    "content": {"tag": "a", "content": "JMdict"},
                },
            ],
        }
    ]


def make_row(
    expression,
    reading,
    sequence,
    glossary,
    *,
    rules="",
    tags="",
    score=0,
):
    return [expression, reading, tags, rules, score, glossary, sequence, ""]


# ---------------------------------------------------------------------------
# T2.1: normalization and parser
# ---------------------------------------------------------------------------


def test_normalization_rules():
    assert katakana_to_hiragana("バイキング") == "ばいきんぐ"
    assert katakana_to_hiragana("ヴァヽヾ") == "ゔぁゝゞ"
    assert normalize_reading(" バイキング ") == "ばいきんぐ"
    # NFC composes combining dakuten
    assert nfc("か\u3099") == "が"
    assert strip_edge_markers("〜才") == "才"
    assert strip_edge_markers("我が〜") == "我が"
    assert strip_edge_markers("某～") == "某"
    assert strip_edge_markers("お〜い") == "お〜い"  # only edges
    assert strip_redirect_parenthetical("谷山－志村予想（たにやましむらよそう）") == "谷山－志村予想"


def test_parse_rich_senses_pos_glosses_and_constraints():
    xref = {
        "tag": "div",
        "data": {"content": "xref"},
        "content": [
            {
                "tag": "div",
                "data": {"content": "xref-content"},
                "content": [
                    {"tag": "span", "data": {"content": "reference-label"}, "content": "см. также"},
                    {"tag": "a", "content": "丸"},
                ],
            },
            {"tag": "div", "data": {"content": "xref-glossary"}, "content": "① круг"},
        ],
    }
    note = {
        "tag": "div",
        "data": {"content": "sense-note"},
        "content": [
            {"tag": "div", "data": {"content": "sense-note-label"}, "content": "Примечание"},
            {"tag": "div", "data": {"content": "sense-note-content"}, "content": "иногда ноль"},
        ],
    }
    form_special = {
        "tag": "span",
        "content": [
            {"tag": "span", "data": {"class": "form-special"}, "content": "〔"},
            {"tag": "span", "content": "только バイキング"},
            {"tag": "span", "data": {"class": "form-special"}, "content": "〕"},
        ],
    }
    example = {
        "tag": "div",
        "data": {"content": "example-sentence"},
        "content": "Пример, который не должен попасть в terms",
    }
    groups = [
        sense_group(
            span_tag("сущ.", "part-of-speech-info", "n"),
            span_tag("разг.", "misc-info", "col"),
            sense_node(
                glossary_ul(["круг", "кружок"]),
                note,
                xref,
                example,
            ),
            sense_node(
                {"tag": "ul", "data": {"content": "glossary"}, "content": {"tag": "li", "content": "точка"}},
                span_tag("еда", "field-info", "food"),
                form_special,
            ),
        ),
        sense_group(
            span_tag("гл.", "part-of-speech-info", "v5k"),
            span_tag("перех.", "part-of-speech-info", "vt"),
            sense_node(glossary_ul(["открывать"])),
        ),
    ]
    row = make_row("○", "まる", 100, glossary_tree(groups))
    parsed = parse_row(row)
    assert parsed["kind"] == "glossary"
    assert parsed["expression"] == "○"
    assert parsed["reading_norm"] == "まる"
    assert len(parsed["senses"]) == 3

    s1, s2, s3 = parsed["senses"]
    assert (s1["sense_idx"], s1["group_idx"]) == (1, 1)
    assert s1["pos"] == ["n"]
    assert s1["glosses"] == ["круг", "кружок"]
    assert s1["constraints"]["misc"] == ["col"]
    assert s1["constraints"]["notes"] == ["иногда ноль"]
    assert s1["constraints"]["xref"] == ["см. также 丸 — ① круг"]
    assert "Пример" not in json.dumps(parsed, ensure_ascii=False)

    assert s2["sense_idx"] == 2
    assert s2["glosses"] == ["точка"]
    assert s2["constraints"]["misc"] == ["col"]  # group-level inherited
    assert s2["constraints"]["field"] == ["food"]  # sense-level own
    assert s2["constraints"]["form_special"] == ["〔только バイキング〕"]

    assert s3["pos"] == ["v5k", "vt"]
    assert s3["glosses"] == ["открывать"]


def test_parse_info_gloss_only_fallback():
    info = {
        "tag": "div",
        "data": {"content": "info-gloss"},
        "content": [
            {"tag": "div", "data": {"content": "info-gloss-label"}, "content": "Пояснение"},
            {
                "tag": "div",
                "data": {"content": "info-gloss-content"},
                "content": "знак повтора в катакане",
            },
        ],
    }
    group = sense_group(
        span_tag("неклассиф.", "part-of-speech-info", "unc"),
        sense_node(info),
    )
    parsed = parse_row(make_row("ヾ", "ヾ", 10, glossary_tree([group])))
    assert parsed["kind"] == "glossary"
    assert parsed["senses"][0]["glosses"] == ["знак повтора в катакане"]
    assert "info_gloss" not in parsed["senses"][0]["constraints"]


def test_parse_redirect_row():
    redirect_node = {
        "tag": "div",
        "data": {"content": "redirect-glossary"},
        "content": [
            "⟶",
            {
                "tag": "a",
                "content": [
                    {"tag": "ruby", "content": ["なる", {"tag": "rt", "content": "なる"}]},
                    "ほど",
                ],
                "href": "?query=%E3%81%AA%E3%82%8B%E3%81%BB%E3%81%A9&wildcards=off&primary_reading=",
            },
        ],
    }
    glossary = [
        {"type": "structured-content", "content": redirect_node},
        ["なるほど", ["вариант написания: 成程"]],
    ]
    parsed = parse_row(make_row("成程", "", -500, glossary))
    assert parsed["kind"] == "redirect"
    assert parsed["redirect"]["target"] == "なるほど"
    assert parsed["redirect"]["target_query"] == "なるほど"
    assert parsed["redirect"]["summary_target"] == "なるほど"
    assert parsed["redirect"]["notes"] == ["вариант написания: 成程"]


# ---------------------------------------------------------------------------
# T2.2/T2.3: derived SQLite store, index, redirects, matching
# ---------------------------------------------------------------------------


def build_test_store(tmp_path):
    rows = [
        make_row(
            "開く",
            "ひらく",
            100,
            glossary_tree(
                [
                    sense_group(
                        span_tag("гл.", "part-of-speech-info", "v5k"),
                        span_tag("перех.", "part-of-speech-info", "vt"),
                        sense_node(glossary_ul(["открывать"])),
                    )
                ]
            ),
            rules="v5",
        ),
        make_row(
            "開く",
            "あく",
            200,
            glossary_tree(
                [
                    sense_group(
                        span_tag("гл.", "part-of-speech-info", "v5k"),
                        span_tag("неперех.", "part-of-speech-info", "vi"),
                        sense_node(glossary_ul(["открываться"])),
                    )
                ]
            ),
            rules="v5",
        ),
        make_row(
            "食べる",
            "たべる",
            300,
            glossary_tree(
                [
                    sense_group(
                        span_tag("гл.", "part-of-speech-info", "v1"),
                        span_tag("перех.", "part-of-speech-info", "vt"),
                        sense_node(glossary_ul(["есть"])),
                    )
                ]
            ),
        ),
        make_row(
            "攻撃",
            "こうげき",
            400,
            glossary_tree(
                [
                    sense_group(
                        span_tag("сущ.", "part-of-speech-info", "n"),
                        span_tag("сущ. гл.", "part-of-speech-info", "vs"),
                        sense_node(glossary_ul(["атака"])),
                    )
                ]
            ),
        ),
        make_row(
            "成程",
            "",
            -500,
            [
                {
                    "type": "structured-content",
                    "content": {
                        "tag": "div",
                        "data": {"content": "redirect-glossary"},
                        "content": [
                            "⟶",
                            {
                                "tag": "a",
                                "content": "なるほど",
                                "href": "?query=%E3%81%AA%E3%82%8B%E3%81%BB%E3%81%A9",
                            },
                        ],
                    },
                },
                ["なるほど", ["вариант написания: 成程"]],
            ],
        ),
        make_row(
            "なるほど",
            "なるほど",
            500,
            glossary_tree(
                [
                    sense_group(
                        span_tag("межд.", "part-of-speech-info", "int"),
                        sense_node(glossary_ul(["вот как"])),
                    )
                ]
            ),
        ),
        make_row(
            "我が",
            "わが",
            600,
            glossary_tree(
                [
                    sense_group(
                        span_tag("опр.", "part-of-speech-info", "adj-pn"),
                        sense_node(glossary_ul(["мой"])),
                    )
                ]
            ),
        ),
        make_row(
            "海魚",
            "かいぎょ",
            700,
            glossary_tree(
                [
                    sense_group(
                        span_tag("сущ.", "part-of-speech-info", "n"),
                        sense_node(glossary_ul(["морская рыба"])),
                    )
                ]
            ),
        ),
        make_row(
            "海魚",
            "",
            -700,
            [
                {
                    "type": "structured-content",
                    "content": {
                        "tag": "div",
                        "data": {"content": "redirect-glossary"},
                        "content": [
                            "⟶",
                            {
                                "tag": "a",
                                "content": "海魚",
                                "href": "?query=%E6%B5%B7%E9%AD%9A&primary_reading=%E3%81%8B%E3%81%84%E3%81%8E%E3%82%87",
                            },
                        ],
                    },
                }
            ],
        ),
        make_row(
            "今日は",
            "こんにちは",
            800,
            glossary_tree(
                [
                    sense_group(
                        span_tag("межд.", "part-of-speech-info", "int"),
                        sense_node(glossary_ul(["здравствуйте"])),
                    )
                ]
            ),
        ),
        make_row(
            "三",
            "さん",
            900,
            glossary_tree(
                [
                    sense_group(
                        span_tag("числ.", "part-of-speech-info", "num"),
                        sense_node(glossary_ul(["три"])),
                    )
                ]
            ),
        ),
        make_row(
            "三",
            "さん",
            901,
            glossary_tree(
                [
                    sense_group(
                        span_tag("числ.", "part-of-speech-info", "num"),
                        sense_node(glossary_ul(["три (омоним)"])),
                    )
                ]
            ),
        ),
        make_row(
            "バイキング",
            "バイキング",
            1000,
            glossary_tree(
                [
                    sense_group(
                        span_tag("сущ.", "part-of-speech-info", "n"),
                        sense_node(glossary_ul(["викинг"])),
                    ),
                    sense_group(
                        span_tag("сущ.", "part-of-speech-info", "n"),
                        sense_node(glossary_ul(["шведский стол"])),
                    ),
                ]
            ),
        ),
        make_row(
            "ヾ",
            "ヾ",
            1100,
            glossary_tree(
                [
                    sense_group(
                        span_tag("неклассиф.", "part-of-speech-info", "unc"),
                        sense_node(
                            {
                                "tag": "div",
                                "data": {"content": "info-gloss"},
                                "content": [
                                    {
                                        "tag": "div",
                                        "data": {"content": "info-gloss-content"},
                                        "content": "знак повтора",
                                    }
                                ],
                            }
                        ),
                    )
                ]
            ),
        ),
    ]
    zip_path = tmp_path / "mini.zip"
    with zipfile.ZipFile(zip_path, "w") as archive:
        archive.writestr(
            "term_bank_1.json",
            json.dumps(rows, ensure_ascii=False),
        )
    derived = tmp_path / "derived"
    manifest = build_derived(zip_path, derived, verify_sha256=False)
    assert manifest["counts"]["rows"] == len(rows)
    assert manifest["counts"]["redirect_rows"] == 2
    db_path = build_sqlite_store(derived)
    return KolobokStore(db_path)


def subject(
    sid,
    obj,
    characters,
    readings=(),
    pos=(),
    meanings=("Meaning",),
    slug=None,
    level=1,
):
    return {
        "id": sid,
        "object": obj,
        "characters": characters,
        "slug": slug or characters,
        "level": level,
        "hidden_at": None,
        "data_updated_at": None,
        "meanings": [
            {"meaning": m, "primary": i == 0, "accepted_answer": True}
            for i, m in enumerate(meanings)
        ],
        "auxiliary_meanings": [],
        "readings": [
            {
                "reading": r,
                "primary": i == 0,
                "accepted_answer": True,
                "type": None,
            }
            for i, r in enumerate(readings)
        ],
        "parts_of_speech": list(pos),
    }


def test_index_and_matcher_end_to_end(tmp_path):
    store = build_test_store(tmp_path)
    try:
        # direct unique
        m = match_subject(
            store,
            subject(1, "vocabulary", "食べる", ["たべる"], ["transitive verb", "ichidan verb"]),
        )
        assert m["class"] == "exact"
        assert m["candidates"][0]["sequence"] == 300
        assert m["candidates"][0]["pos_match"] is True
        assert m["candidates"][0]["senses"][0]["glosses"] == ["есть"]

        # direct but multiple sequences -> review
        m = match_subject(
            store,
            subject(2, "vocabulary", "三", ["さん"], ["numeral"]),
        )
        assert m["class"] == "review"
        assert "multiple_sequences" in m["reasons"]
        assert {c["sequence"] for c in m["candidates"]} == {900, 901}

        # direct but POS mismatch -> review
        m = match_subject(
            store,
            subject(3, "vocabulary", "食べる", ["たべる"], ["noun"]),
        )
        assert m["class"] == "review"
        assert "pos_mismatch" in m["reasons"]
        assert m["candidates"][0]["pos_match"] is False

        # multi-reading subject -> both rows/sequences found -> review
        m = match_subject(
            store,
            subject(
                4,
                "vocabulary",
                "開く",
                ["ひらく", "あく"],
                ["godan verb", "intransitive verb", "transitive verb"],
            ),
        )
        assert m["class"] == "review"
        assert "multiple_sequences" in m["reasons"]
        assert {c["sequence"] for c in m["candidates"]} == {100, 200}

        # multi-sense same sequence stays exact (sense selection is LLM's job)
        m = match_subject(
            store,
            subject(5, "kana_vocabulary", "バイキング", [], ["noun"]),
        )
        assert m["class"] == "exact"
        assert len(m["candidates"][0]["senses"]) == 2
        assert [s["glosses"] for s in m["candidates"][0]["senses"]] == [
            ["викинг"],
            ["шведский стол"],
        ]

        # empty dictionary reading redirect resolves when reading is confirmed
        m = match_subject(
            store,
            subject(6, "vocabulary", "成程", ["なるほど"], ["adverb", "expression"]),
        )
        assert m["class"] == "review"
        assert "redirect_resolved" in m["reasons"]
        assert m["candidates"][0]["match_type"] == "redirect"
        assert m["candidates"][0]["sequence"] == 500
        assert m["candidates"][0]["expression"] == "なるほど"
        assert m["candidates"][0]["redirect"]["from_sequence"] == -500

        # redirect target reading mismatch -> not confirmed
        m = match_subject(
            store,
            subject(7, "vocabulary", "海魚", ["うみざかな"], ["noun"]),
        )
        assert m["class"] == "review"
        assert "spelling_only" in m["reasons"]
        assert "redirect_unresolved" in m["reasons"]
        assert m["candidates"][0]["match_type"] == "spelling_only"
        assert m["candidates"][0]["reading"] == "かいぎょ"
        assert "reading_mismatch" in m["candidates"][0]["flags"]
        assert m["redirect_failures"][0]["reason"] == "redirect_reading_mismatch"

        # edge marker normalization
        m = match_subject(
            store,
            subject(8, "vocabulary", "我が〜", ["わが"], ["adjective"]),
        )
        assert m["class"] == "review"
        assert "edge_marker_stripped" in m["reasons"]
        assert m["candidates"][0]["expression"] == "我が"
        assert m["candidates"][0]["match_type"] == "edge_marker"

        # suru base
        m = match_subject(
            store,
            subject(9, "vocabulary", "攻撃する", ["こうげきする"], ["する verb"]),
        )
        assert m["class"] == "review"
        assert "suru_base" in m["reasons"]
        assert m["candidates"][0]["sequence"] == 400
        assert m["candidates"][0]["expression"] == "攻撃"
        assert "suru_pos_not_confirmed" not in m["candidates"][0]["flags"]

        # kana vocabulary reading-only fallback (canonical form 今日は)
        m = match_subject(
            store,
            subject(10, "kana_vocabulary", "こんにちは", [], ["expression"]),
        )
        assert m["class"] == "review"
        assert "reading_only" in m["reasons"]
        assert "kana_alternate_form" in m["reasons"]
        assert m["candidates"][0]["expression"] == "今日は"
        assert m["candidates"][0]["sequence"] == 800

        # ordinary vocabulary reading-only weak -> fallback with weak_candidates
        m = match_subject(
            store,
            subject(11, "vocabulary", "漣斗", ["れんと"], ["proper noun"]),
        )
        assert m["class"] == "fallback"
        assert m["candidates"] == []

        # radical / kanji manual
        m = match_subject(store, subject(12, "radical", "一", [], [], ["Ground"]))
        assert m["class"] == "fallback"
        assert m["reasons"] == ["radical_manual_name"]
        m = match_subject(store, subject(13, "kanji", "一", ["いち"], [], ["One"]))
        assert m["class"] == "fallback"
        assert m["reasons"] == ["kanji_manual_formulation"]

        # info-gloss-only row got glosses through parser
        row = store.rows_by_sequence(1100)[0]
        assert store.senses(row["row_id"])[0]["glosses"] == ["знак повтора"]
    finally:
        store.close()


def test_pos_mapping_prefix_and_unknown():
    ok, ev = pos_match(["godan verb", "transitive verb"], ["v5k", "vt"])
    assert ok is True
    assert ev["matched_codes"] == ["v5k", "vt"]

    ok, _ = pos_match(["noun"], ["v1", "vt"])
    assert ok is False

    ok, _ = pos_match([], ["n"])
    assert ok is None

    ok, _ = pos_match(["some unknown pos"], ["n"])
    assert ok is None


def test_redirect_cycle_and_depth_protection():
    class FakeStore:
        def __init__(self):
            self.seq_to_abs = {}

        def redirect_by_row(self, row_id):
            return None

        def redirect(self, sequence):
            return {
                "sequence": sequence,
                "expression": "x",
                "reading": "",
                "reading_norm": "x",
                "target": "y",
                "target_query": "y",
                "target_reading": "",
                "summary_target": "y",
                "notes": [],
            }

        def rows_by_sequence(self, sequence):
            return []

        def rows_by_key(self, expression, reading_norm):
            # ping-pong between two negative sequences -> cycle must be caught
            return [
                {
                    "row_id": 1,
                    "expression": "y",
                    "reading": "",
                    "reading_norm": "y",
                    "sequence": -2 if expression == "y" else -1,
                    "kind": "redirect",
                    "score": 0,
                    "rules": "",
                    "tags": "",
                    "term_tags": "",
                }
            ]

    result = resolve_redirect(
        FakeStore(), {"sequence": -1, "row_id": 1, "expression": "x", "reading": ""}
        , max_depth=4
    )
    assert result["ok"] is False
    assert result["reason"] in {"redirect_cycle", "redirect_target_not_found", "redirect_depth_exceeded"}
