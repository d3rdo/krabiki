"""Numbers from the Stage 1 research report (30.12.2026) used as a baseline.

``REPORT_PUBLIC_LEVELS[level] = (radicals, kanji, vocabulary, kana, total)``
is the table from §6.5 "Разбивка по всем уровням" of
``docs/research/WaniKani RU — Research Report.md``.  The vocabulary column
excludes Kana Vocabulary (``kana`` column).

Other constants come from §3.1, §4, §6.1 and §6.4 of the same report.
"""

from __future__ import annotations

# §6.5 — counts parsed from the public /level/N pages on 30.12.2026.
REPORT_PUBLIC_LEVELS: dict[int, tuple[int, int, int, int, int]] = {
    1: (25, 18, 37, 0, 80),  # radicals, kanji, vocab, kana, total
    2: (33, 35, 77, 2, 147),  # radicals, kanji, vocab, kana, total
    3: (27, 30, 67, 6, 130),  # radicals, kanji, vocab, kana, total
    4: (37, 40, 107, 7, 191),  # radicals, kanji, vocab, kana, total
    5: (29, 46, 132, 6, 213),  # radicals, kanji, vocab, kana, total
    6: (21, 36, 119, 7, 183),  # radicals, kanji, vocab, kana, total
    7: (20, 37, 122, 2, 181),  # radicals, kanji, vocab, kana, total
    8: (14, 34, 127, 6, 181),  # radicals, kanji, vocab, kana, total
    9: (19, 41, 138, 5, 203),  # radicals, kanji, vocab, kana, total
    10: (17, 43, 146, 7, 213),  # radicals, kanji, vocab, kana, total
    11: (14, 39, 139, 0, 192),  # radicals, kanji, vocab, kana, total
    12: (12, 40, 148, 1, 201),  # radicals, kanji, vocab, kana, total
    13: (15, 35, 126, 2, 178),  # radicals, kanji, vocab, kana, total
    14: (7, 33, 130, 0, 170),  # radicals, kanji, vocab, kana, total
    15: (9, 38, 126, 2, 175),  # radicals, kanji, vocab, kana, total
    16: (5, 33, 134, 1, 173),  # radicals, kanji, vocab, kana, total
    17: (8, 35, 124, 1, 168),  # radicals, kanji, vocab, kana, total
    18: (8, 31, 125, 1, 165),  # radicals, kanji, vocab, kana, total
    19: (6, 32, 122, 0, 160),  # radicals, kanji, vocab, kana, total
    20: (6, 32, 123, 0, 161),  # radicals, kanji, vocab, kana, total
    21: (8, 35, 111, 0, 154),  # radicals, kanji, vocab, kana, total
    22: (10, 38, 129, 0, 177),  # radicals, kanji, vocab, kana, total
    23: (7, 36, 121, 0, 164),  # radicals, kanji, vocab, kana, total
    24: (8, 35, 142, 0, 185),  # radicals, kanji, vocab, kana, total
    25: (6, 37, 123, 1, 167),  # radicals, kanji, vocab, kana, total
    26: (6, 34, 130, 0, 170),  # radicals, kanji, vocab, kana, total
    27: (7, 28, 111, 0, 146),  # radicals, kanji, vocab, kana, total
    28: (7, 35, 131, 0, 173),  # radicals, kanji, vocab, kana, total
    29: (6, 35, 122, 0, 163),  # radicals, kanji, vocab, kana, total
    30: (5, 33, 115, 1, 154),  # radicals, kanji, vocab, kana, total
    31: (6, 38, 115, 0, 159),  # radicals, kanji, vocab, kana, total
    32: (6, 35, 122, 0, 163),  # radicals, kanji, vocab, kana, total
    33: (7, 34, 116, 0, 157),  # radicals, kanji, vocab, kana, total
    34: (5, 33, 119, 0, 157),  # radicals, kanji, vocab, kana, total
    35: (5, 38, 118, 0, 161),  # radicals, kanji, vocab, kana, total
    36: (3, 38, 113, 1, 155),  # radicals, kanji, vocab, kana, total
    37: (6, 36, 120, 0, 162),  # radicals, kanji, vocab, kana, total
    38: (4, 37, 117, 0, 158),  # radicals, kanji, vocab, kana, total
    39: (8, 34, 109, 0, 151),  # radicals, kanji, vocab, kana, total
    40: (5, 36, 135, 0, 176),  # radicals, kanji, vocab, kana, total
    41: (5, 33, 109, 0, 147),  # radicals, kanji, vocab, kana, total
    42: (4, 33, 106, 0, 143),  # radicals, kanji, vocab, kana, total
    43: (3, 34, 110, 0, 147),  # radicals, kanji, vocab, kana, total
    44: (2, 34, 103, 0, 139),  # radicals, kanji, vocab, kana, total
    45: (2, 34, 105, 0, 141),  # radicals, kanji, vocab, kana, total
    46: (1, 36, 104, 0, 141),  # radicals, kanji, vocab, kana, total
    47: (2, 38, 103, 0, 143),  # radicals, kanji, vocab, kana, total
    48: (2, 36, 104, 1, 143),  # radicals, kanji, vocab, kana, total
    49: (3, 35, 108, 0, 146),  # radicals, kanji, vocab, kana, total
    50: (3, 35, 97, 0, 135),  # radicals, kanji, vocab, kana, total
    51: (0, 34, 89, 0, 123),  # radicals, kanji, vocab, kana, total
    52: (1, 36, 104, 0, 141),  # radicals, kanji, vocab, kana, total
    53: (1, 34, 110, 0, 145),  # radicals, kanji, vocab, kana, total
    54: (0, 35, 118, 0, 153),  # radicals, kanji, vocab, kana, total
    55: (2, 34, 84, 0, 120),  # radicals, kanji, vocab, kana, total
    56: (0, 35, 95, 0, 130),  # radicals, kanji, vocab, kana, total
    57: (2, 34, 97, 0, 133),  # radicals, kanji, vocab, kana, total
    58: (0, 34, 84, 0, 118),  # radicals, kanji, vocab, kana, total
    59: (1, 34, 80, 0, 115),  # radicals, kanji, vocab, kana, total
    60: (0, 33, 78, 0, 111),  # radicals, kanji, vocab, kana, total
}

# §6.1 — "What you get" overview page.
REPORT_WHAT_YOU_GET = {"radicals": 491, "kanji": 2103, "vocabulary": 6831, "total": 9425}

# §6.4 — coverage over all visible lexical cards (public list: vocabulary + kana).
REPORT_COVERAGE = {
    "total": 6836,
    "direct": 6564,
    "redirect": 6,
    "normalize": 191,          # edge marker (71) + する-stem (120)
    "jmdict_variant": 8,
    "warodai_exact": 2,
    "reading_only": 10,
    "spelling_only": 2,
    "no_candidate": 53,
    "with_candidate": 6771,    # direct..warodai_exact (trusted candidates)
    "with_candidate_or_weak": 6781,
    "vocabulary": {
        "total": 6776, "direct": 6512, "with_candidate": 6711,
    },
    "kana": {
        "total": 60, "direct": 52, "with_candidate": 60,
    },
}

# §6.4 — KANJIDIC2 check over visible kanji from the public list.
REPORT_KANJIDIC2 = {"visible_kanji": 2104, "found": 2103, "missing": ["々"]}

# §6.1 — SHA-256 of the normalized public list (for reference only; the HTML
# snapshot itself was not preserved in the repository).
REPORT_PUBLIC_LIST_SHA256 = "b63e4c7c8613e415222e0cae955214d509c17aee7e9c423bc637cf7609ad7959"

# §3.1, §4 — source archive SHA-256 values recorded by the report.
REPORT_SOURCE_SHA256 = {
    "kolobok_v1.0.1_yomitan": "f0e8a6d8823398401994d0c7738aee4dca83b225bf276f9b08282cafbbac68b7",
    "kolobok_v1.0.1_yomitan_light": "35c3ada24cf8ccd3d5f5961d3c496108672426fdc34e7fc74079563825fc44e8",
    "warodai_txt_2026-10-22": "185b4b418566b5c277ff94853bfbfc9a00e3894ab798b81a631635e528b12385",
    "jmdict_e": "2c0cb0f0deaae6dd70afb8d16f78ed105350ca6604f90ec35831e760372b1198",
    "kanjidic2": "5a9e462c2f4ea3509ce43571b26b1a24a3afb364e91191a5ba86d8c38a290e47",
}

# §6.5 — per-level lexical coverage from public pages: (direct, trusted_candidates).
REPORT_LEVEL_COVERAGE: dict[int, tuple[int, int]] = {
    1: (36, 36),
    2: (77, 79),
    3: (63, 67),
    4: (112, 113),
    5: (132, 138),
    6: (122, 123),
    7: (113, 121),
    8: (128, 133),
    9: (136, 141),
    10: (149, 153),
    11: (130, 138),
    12: (142, 146),
    13: (120, 126),
    14: (121, 130),
    15: (123, 126),
    16: (129, 135),
    17: (125, 125),
    18: (121, 124),
    19: (116, 118),
    20: (121, 122),
    21: (104, 111),
    22: (122, 129),
    23: (115, 121),
    24: (131, 141),
    25: (116, 122),
    26: (126, 130),
    27: (102, 109),
    28: (128, 131),
    29: (117, 119),
    30: (110, 116),
    31: (109, 114),
    32: (118, 122),
    33: (112, 116),
    34: (114, 118),
    35: (112, 117),
    36: (111, 114),
    37: (115, 120),
    38: (108, 116),
    39: (102, 108),
    40: (129, 135),
    41: (105, 109),
    42: (104, 104),
    43: (107, 109),
    44: (102, 103),
    45: (103, 105),
    46: (103, 104),
    47: (100, 101),
    48: (105, 105),
    49: (105, 108),
    50: (94, 96),
    51: (86, 88),
    52: (100, 101),
    53: (108, 108),
    54: (117, 117),
    55: (82, 82),
    56: (93, 94),
    57: (96, 96),
    58: (83, 83),
    59: (78, 78),
    60: (76, 77),
}
