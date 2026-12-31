#!/usr/bin/env python3
"""Select the Phase 2 PoC sample (T2.4) and the golden-set file.

Deterministic: fixed RNG seed per object/band cell and explicit pinned tricky
subjects.  Reads the official Phase 1 snapshot (read-only) and the local
shortlists produced by ``tools/match_subjects.py``.

Outputs:
* ``docs/poc/poc-sample.json`` — 125 stratified subjects with shortlist summary;
* ``docs/poc/golden-set.json`` — 80 of them with empty ``golden_answers`` for
  the owner to fill in.
"""

from __future__ import annotations

import argparse
import collections
import json
import random
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from krabiki.matching import REASON_TEXT_RU  # noqa: E402

SEED = 20261230

BANDS = ("1-3", "10-20", "30-40", "50-60")


def band(level: int | None) -> str | None:
    if level is None:
        return None
    if 1 <= level <= 3:
        return "1-3"
    if 10 <= level <= 20:
        return "10-20"
    if 30 <= level <= 40:
        return "30-40"
    if 50 <= level <= 60:
        return "50-60"
    return None


# T2.4: 15 radicals + 25 kanji + 70 vocabulary + 15 kana = 125 subjects.
SAMPLE_QUOTAS: dict[tuple[str, str], int] = {
    ("radical", "1-3"): 4,
    ("radical", "10-20"): 5,
    ("radical", "30-40"): 3,
    ("radical", "50-60"): 3,
    ("kanji", "1-3"): 4,
    ("kanji", "10-20"): 7,
    ("kanji", "30-40"): 7,
    ("kanji", "50-60"): 7,
    ("vocabulary", "1-3"): 10,
    ("vocabulary", "10-20"): 20,
    ("vocabulary", "30-40"): 20,
    ("vocabulary", "50-60"): 20,
    ("kana_vocabulary", "1-3"): 4,
    ("kana_vocabulary", "10-20"): 9,
    ("kana_vocabulary", "30-40"): 2,
}

# Golden set: 10 radicals + 15 kanji + 45 vocabulary + 10 kana = 80.
GOLDEN_QUOTAS: dict[tuple[str, str], int] = {
    ("radical", "1-3"): 3,
    ("radical", "10-20"): 3,
    ("radical", "30-40"): 2,
    ("radical", "50-60"): 2,
    ("kanji", "1-3"): 3,
    ("kanji", "10-20"): 4,
    ("kanji", "30-40"): 4,
    ("kanji", "50-60"): 4,
    ("vocabulary", "1-3"): 10,
    ("vocabulary", "10-20"): 12,
    ("vocabulary", "30-40"): 12,
    ("vocabulary", "50-60"): 11,
    ("kana_vocabulary", "1-3"): 4,
    ("kana_vocabulary", "10-20"): 4,
    ("kana_vocabulary", "30-40"): 2,
}

# Explicit tricky cases from report §15.1 and the measured shortlist classes.
SAMPLE_PINS: dict[str, list[int]] = {
    "radical": [1, 66, 8773, 8771, 377, 8797],
    "kanji": [449, 856, 850, 510],
    "vocabulary": [
        # 1-3: multiple sequences / two readings / weak fallback / no candidate
        2486, 2614, 2505, 8959, 2539, 2579, 2519, 2490, 2630, 2632,
        # 10-20: 開く / 開ける pair, suru-base, edge, names, pos mismatch
        3561, 3185, 3149, 3563, 3580, 3538, 7537, 3255, 3527, 3765,
        4260, 3848, 4244, 4170, 3951,
        # 30-40: redirects, edge, suru, geography, rare/field terms
        7771, 5458, 5531, 6305, 9047, 3207, 5490, 5923, 5495, 5331,
        5749, 5994, 7608, 6418,
        # 50-60: edge, names, weak/fallback, rare/archaic/register
        8624, 9334, 9100, 9101, 7413, 9098, 9104, 2734, 8649, 8196,
        8080, 9102, 7362,
    ],
    "kana_vocabulary": [
        # 1-3
        9183, 9180, 9179, 9177,
        # 10-20
        9176, 9221, 9230, 9231, 9228, 9223,
        # 30-40 (only kana in this band; 50-60 has no kana cards at all)
        9233, 9234,
    ],
}

GOLDEN_CORE: dict[str, list[int]] = {
    "radical": [1, 66, 8771, 377, 8797],
    "kanji": [449, 856, 850],
    "vocabulary": [
        2486, 2490, 2539, 2579, 2614, 2505, 8959, 2519, 2630,
        3561, 3185, 3149, 3563, 3538, 3255, 3527, 4260,
        7771, 5458, 5531, 6305, 9047, 3207, 5490, 5923, 5331,
        8624, 9334, 9100, 7413, 2734, 8080,
    ],
    "kana_vocabulary": [
        9183, 9180, 9179, 9177,
        9176, 9221, 9230, 9231,
        9233, 9234,
    ],
}

REASON_TAGS = {
    "multiple_sequences": "multiple_sequences",
    "pos_mismatch": "pos_mismatch",
    "redirect_resolved": "redirect",
    "edge_marker_stripped": "edge_marker",
    "suru_base": "suru_base",
    "spelling_only": "spelling_only",
    "reading_only": "reading_only_weak" ,
    "no_candidate": "missing_exact_pair",
    "kana_alternate_form": "kana_alternate_form",
}


def shortlist_summary(m: dict[str, Any]) -> dict[str, Any]:
    candidates = []
    for cand in m.get("candidates", [])[:3]:
        candidates.append(
            {
                "sequence": cand["sequence"],
                "expression": cand["expression"],
                "reading": cand["reading"],
                "match_type": cand["match_type"],
                "pos": cand["pos"],
                "pos_match": cand["pos_match"],
                "senses": [
                    {
                        "sense_idx": sense["sense_idx"],
                        "pos": sense["pos"],
                        "glosses": sense["glosses"][:6],
                        "constraints": sense["constraints"],
                    }
                    for sense in cand.get("senses", [])[:4]
                ],
            }
        )
    out = {
        "class": m["class"],
        "reasons": m["reasons"],
        "reasons_ru": [
            REASON_TEXT_RU.get(r, r) for r in m["reasons"]
        ],
        "candidates": candidates,
    }
    weak = m.get("weak_candidates") or []
    if weak:
        out["weak_candidates"] = [
            {
                "sequence": cand["sequence"],
                "expression": cand["expression"],
                "reading": cand["reading"],
                "match_type": cand["match_type"],
                "glosses": [g for s in cand.get("senses", [])[:2] for g in s["glosses"][:3]],
            }
            for cand in weak[:3]
        ]
    return out


def complex_tags(m: dict[str, Any]) -> list[str]:
    tags = []
    for reason in m["reasons"]:
        tag = REASON_TAGS.get(reason)
        if tag and tag not in tags:
            tags.append(tag)
    if m["class"] == "fallback" and m["object"] in ("vocabulary", "kana_vocabulary"):
        if "missing_exact_pair" not in tags:
            tags.append("missing_exact_pair")
    return tags


def subject_minimal(subject: dict[str, Any], shortlist: dict[str, Any]) -> dict[str, Any]:
    readings = [
        {
            "reading": r["reading"],
            "primary": r.get("primary", False),
            "accepted_answer": r.get("accepted_answer", True),
            "type": r.get("type"),
        }
        for r in subject.get("readings", [])
    ]
    aux = subject.get("auxiliary_meanings") or []
    return {
        "subject_id": subject["id"],
        "object": subject["object"],
        "level": subject["level"],
        "characters": subject.get("characters"),
        "slug": subject.get("slug"),
        "readings": readings,
        "parts_of_speech": subject.get("parts_of_speech") or [],
        "accepted_meanings": [
            m["meaning"]
            for m in subject.get("meanings", [])
            if m.get("accepted_answer", True)
        ],
        "rejected_meanings": [
            m["meaning"]
            for m in subject.get("meanings", [])
            if not m.get("accepted_answer", True)
        ],
        "whitelist": [a["meaning"] for a in aux if a.get("type") == "whitelist"],
        "blacklist": [a["meaning"] for a in aux if a.get("type") == "blacklist"],
        "shortlist_class": shortlist["class"],
        "shortlist_reasons": shortlist["reasons"],
        "complex_tags": complex_tags(shortlist),
        "candidate_count": len(shortlist.get("candidates", [])),
    }


def fill_cell(
    eligible: list[dict[str, Any]],
    need: int,
    rng_seed: str,
) -> list[int]:
    """Round-robin across levels inside a band for even level coverage."""
    rng = random.Random(rng_seed)
    by_level: dict[int, list[int]] = collections.defaultdict(list)
    for subject in eligible:
        by_level[int(subject["level"])].append(int(subject["id"]))
    for ids in by_level.values():
        ids.sort()
        rng.shuffle(ids)
    levels = sorted(by_level)
    picked: list[int] = []
    while len(picked) < need and levels:
        progressed = False
        for level in levels:
            if len(picked) >= need:
                break
            if by_level[level]:
                picked.append(by_level[level].pop())
                progressed = True
        if not progressed:
            break
    return picked


def select_subjects(
    visible: dict[int, dict[str, Any]],
    shortlists: dict[int, dict[str, Any]],
    quotas: dict[tuple[str, str], int],
    pins: dict[str, list[int]],
    *,
    seed: int,
    pool_ids: set[int] | None = None,
) -> tuple[list[int], list[str]]:
    warnings: list[str] = []
    selected: list[int] = []
    selected_set: set[int] = set()

    pinned_by_cell: dict[tuple[str, str], list[int]] = collections.defaultdict(list)
    for obj, ids in pins.items():
        for sid in ids:
            subject = visible.get(sid)
            if subject is None:
                warnings.append(f"pinned {obj} id={sid} not found among visible subjects")
                continue
            if subject["object"] != obj:
                warnings.append(
                    f"pinned id={sid} is {subject['object']}, expected {obj}"
                )
                continue
            b = band(subject["level"])
            cell = (obj, b)
            if b is None or cell not in quotas:
                warnings.append(f"pinned id={sid} level={subject['level']} outside bands")
                continue
            if pool_ids is not None and sid not in pool_ids:
                warnings.append(f"pinned id={sid} not in available pool for this set")
                continue
            if sid not in pinned_by_cell[cell]:
                pinned_by_cell[cell].append(sid)

    for cell, quota in quotas.items():
        obj, b = cell
        pins_cell = pinned_by_cell.get(cell, [])
        if len(pins_cell) > quota:
            warnings.append(
                f"{cell}: {len(pins_cell)} pins > quota {quota}, truncating"
            )
            pins_cell = pins_cell[:quota]
        chosen = [sid for sid in pins_cell if sid not in selected_set]
        for sid in chosen:
            selected.append(sid)
            selected_set.add(sid)
        need = quota - len(chosen)
        if need <= 0:
            continue
        eligible = [
            s
            for sid, s in visible.items()
            if s["object"] == obj
            and band(s["level"]) == b
            and sid not in selected_set
            and (pool_ids is None or sid in pool_ids)
        ]
        if len(eligible) < need:
            warnings.append(
                f"{cell}: only {len(eligible)} eligible for {need} remaining slots"
            )
        picked = fill_cell(eligible, need, f"{seed}:{obj}:{b}")
        for sid in picked:
            selected.append(sid)
            selected_set.add(sid)

    # keep a stable readable order: object order, level, id
    obj_order = {"radical": 0, "kanji": 1, "vocabulary": 2, "kana_vocabulary": 3}
    selected.sort(
        key=lambda sid: (
            obj_order.get(visible[sid]["object"], 9),
            visible[sid]["level"],
            sid,
        )
    )
    return selected, warnings


def golden_record(subject: dict[str, Any], shortlist: dict[str, Any]) -> dict[str, Any]:
    aux = subject.get("auxiliary_meanings") or []
    return {
        "subject_id": subject["id"],
        "object": subject["object"],
        "level": subject["level"],
        "characters": subject.get("characters"),
        "slug": subject.get("slug"),
        "readings": [
            {
                "reading": r["reading"],
                "primary": r.get("primary", False),
                "accepted_answer": r.get("accepted_answer", True),
                "type": r.get("type"),
            }
            for r in subject.get("readings", [])
        ],
        "parts_of_speech": subject.get("parts_of_speech") or [],
        "accepted_meanings": [
            m["meaning"]
            for m in subject.get("meanings", [])
            if m.get("accepted_answer", True)
        ],
        "rejected_meanings": [
            m["meaning"]
            for m in subject.get("meanings", [])
            if not m.get("accepted_answer", True)
        ],
        "whitelist": [a["meaning"] for a in aux if a.get("type") == "whitelist"],
        "blacklist": [a["meaning"] for a in aux if a.get("type") == "blacklist"],
        "shortlist": shortlist_summary(shortlist),
        "golden_answers": [],
        "golden_notes": "",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--subjects",
        default=str(ROOT / "snapshots/2026-12-30/subjects.normalized.jsonl"),
    )
    parser.add_argument(
        "--shortlists",
        default=str(ROOT / "raw/derived/kolobok-v1.0.1/shortlists-visible.jsonl"),
    )
    parser.add_argument(
        "--out-sample", default=str(ROOT / "docs/poc/poc-sample.json")
    )
    parser.add_argument(
        "--out-golden", default=str(ROOT / "docs/poc/golden-set.json")
    )
    parser.add_argument("--seed", type=int, default=SEED)
    args = parser.parse_args()

    visible = {
        s["id"]: s
        for s in (
            json.loads(line)
            for line in open(args.subjects, encoding="utf-8")
            if line.strip()
        )
        if s.get("hidden_at") is None
    }
    shortlists = {
        o["subject_id"]: o
        for o in (
            json.loads(line)
            for line in open(args.shortlists, encoding="utf-8")
            if line.strip()
        )
    }
    missing_short = [sid for sid in visible if sid not in shortlists]
    if missing_short:
        print(
            f"WARN: {len(missing_short)} visible subjects lack shortlists", file=sys.stderr
        )

    sample_ids, warnings = select_subjects(
        visible, shortlists, SAMPLE_QUOTAS, SAMPLE_PINS, seed=args.seed
    )
    for w in warnings:
        print("WARN:", w, file=sys.stderr)

    sample_records = [
        subject_minimal(visible[sid], shortlists[sid]) for sid in sample_ids
    ]
    sample_set = set(sample_ids)

    golden_ids, golden_warnings = select_subjects(
        visible,
        shortlists,
        GOLDEN_QUOTAS,
        GOLDEN_CORE,
        seed=args.seed + 1,
        pool_ids=sample_set,
    )
    for w in golden_warnings:
        print("WARN golden:", w, file=sys.stderr)
    golden_records = [
        golden_record(visible[sid], shortlists[sid]) for sid in golden_ids
    ]

    sample_structure = {
        "version": "poc-sample-v1",
        "seed": args.seed,
        "source": {
            "snapshot": "snapshots/2026-12-30/subjects.normalized.jsonl (Phase 1, read-only use)",
            "shortlists": "raw/derived/kolobok-v1.0.1/shortlists-visible.jsonl (local, outside git)",
            "dictionary": "Колобок 400k v1.0.1 Rich (CC BY-SA 4.0)",
        },
        "counts": {
            "total": len(sample_records),
            "by_object": dict(
                collections.Counter(r["object"] for r in sample_records)
            ),
            "by_object_band": {
                f"{r['object']}:{band(r['level'])}": 0 for r in sample_records
            },
            "by_class": dict(
                collections.Counter(r["shortlist_class"] for r in sample_records)
            ),
            "complex_tags": dict(
                collections.Counter(
                    tag for r in sample_records for tag in r["complex_tags"]
                )
            ),
        },
        "subjects": sample_records,
    }
    # fill by_object_band counts properly
    counter: collections.Counter[str] = collections.Counter()
    for r in sample_records:
        counter[f"{r['object']}:{band(r['level'])}"] += 1
    sample_structure["counts"]["by_object_band"] = dict(sorted(counter.items()))

    golden_structure = {
        "version": "golden-poc-v1",
        "status": "awaiting_human_answers",
        "seed": args.seed + 1,
        "source_sample": "docs/poc/poc-sample.json",
        "instructions_ru": (
            "Заполните для каждой записи поле golden_answers — от 1 до 4 коротких "
            "естественных русских ответов (как для meaning review WaniKani). "
            "Если словарный кандидат неверен, не используйте его; для радикалов "
            "дайте учебное название, для кандзи — краткое смысловое ядро, для "
            "имён — общепринятую транскрипцию. Поле golden_notes — для пояснений "
            "(необязательно). Пустой golden_answers означает «ещё не заполнено»."
        ),
        "fields": {
            "golden_answers": "list[str], 1–4 ответа; заполняет владелец",
            "golden_notes": "str, необязательное пояснение владельца",
            "shortlist.candidates": "подсказка из словаря (не является эталоном)",
        },
        "counts": {
            "total": len(golden_records),
            "by_object": dict(
                collections.Counter(r["object"] for r in golden_records)
            ),
            "by_object_band": {},
        },
        "records": golden_records,
    }
    gcounter: collections.Counter[str] = collections.Counter()
    for r in golden_records:
        gcounter[f"{r['object']}:{band(r['level'])}"] += 1
    golden_structure["counts"]["by_object_band"] = dict(sorted(gcounter.items()))

    out_sample = Path(args.out_sample)
    out_sample.parent.mkdir(parents=True, exist_ok=True)
    out_sample.write_text(
        json.dumps(sample_structure, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    out_golden = Path(args.out_golden)
    out_golden.parent.mkdir(parents=True, exist_ok=True)
    out_golden.write_text(
        json.dumps(golden_structure, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(
        f"sample: {len(sample_records)} -> {out_sample}; "
        f"golden: {len(golden_records)} -> {out_golden}"
    )
    print("sample by object:", sample_structure["counts"]["by_object"])
    print("sample by class:", sample_structure["counts"]["by_class"])
    print("sample complex tags:", sample_structure["counts"]["complex_tags"])
    print("golden by object:", golden_structure["counts"]["by_object"])
    print("golden by band:", golden_structure["counts"]["by_object_band"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
