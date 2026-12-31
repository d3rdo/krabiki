#!/usr/bin/env python3
"""Kanji semantic-variant coverage from KANJIDIC2 in the current dataset.

For each visible kanji:
  - wk_ru: literal Russian translations of WK accepted meanings;
  - kd_ru: top-2 good KANJIDIC2 meanings translated to Russian (same map as
    the generation pipeline, raw/work/ru_map_*.tsv + en_todo.txt);
  - answers: current dataset.json.

Classifies: distinct KD2 semantic variant / KD2 gloss same as WK literal / no KD2.
"""
from __future__ import annotations

import gzip
import json
import re
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORK = ROOT / "raw/work"
SNAPSHOT = ROOT / "snapshots/2026-12-30/subjects.normalized.jsonl"


def norm(s: str) -> str:
    return s.lower().replace("ё", "е").strip()


def load_translation_map() -> dict[str, str]:
    truth: dict[str, str] = {}
    for f in range(1, 9):
        p = WORK / f"ru_map_{f:02d}.tsv"
        if p.exists():
            for line in p.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    idx, ru = line.split("\t", 1)
                    truth[idx] = ru
    todo: dict[str, str] = {}
    for line in (WORK / "en_todo.txt").read_text(encoding="utf-8").splitlines():
        if line.strip():
            idx, en = line.split("\t", 1)
            todo[idx] = en.strip().lower()
    return {todo[i]: truth[i] for i in todo if i in truth}


def good_kd(m: str) -> bool:
    return not re.search(r"radical \(no\.", m, re.I) and bool(re.search(r"[A-Za-z]", m))


def main() -> int:
    subs = [json.loads(l) for l in SNAPSHOT.open(encoding="utf-8")]
    kanji = [s for s in subs if s.get("object") == "kanji" and not s.get("hidden_at")]
    ds = {r["subject_id"]: r["meaning_synonyms"] for r in json.loads((ROOT / "dataset.json").read_text(encoding="utf-8"))}
    TR = load_translation_map()

    root = ET.parse(gzip.open(ROOT / "data/sources/kanjidic2.xml.gz")).getroot()
    KD: dict[str, list[str]] = {}
    for ch in root.findall("character"):
        KD[ch.findtext("literal")] = [
            m.text
            for m in ch.findall(".//meaning")
            if m.text and m.attrib.get("m_lang") in (None, "en")
        ]

    def trm(en: str) -> str | None:
        ru = TR.get(en.strip().lower())
        if not ru or ru.startswith("-") or ru.endswith("-"):
            return None
        return ru

    c: Counter[str] = Counter()
    no_kd: list[str] = []
    same_as_literal = 0
    for s in kanji:
        ch = s["characters"]
        accepted = [m["meaning"] for m in s.get("meanings") or [] if m.get("accepted_answer")]
        wk = [norm(x) for x in (trm(en) for en in accepted) if x]
        kd2 = [m for m in KD.get(ch, []) if good_kd(m)][:2]
        kd = [norm(x) for x in (trm(en) for en in kd2) if x]
        ans = [norm(x) for x in (ds.get(s["id"]) or [])]
        if not kd:
            no_kd.append(ch)
            c["no_kd2"] += 1
            continue
        sem = [a for a in ans if a in kd and a not in wk]
        if sem:
            c["distinct_kd2_semantic"] += 1
        else:
            c["kd2_same_as_literal"] += 1
            same_as_literal += 1

    total = len(kanji)
    print("kanji:", total)
    for k in ("distinct_kd2_semantic", "kd2_same_as_literal", "no_kd2"):
        print(f"  {k:22s} {c[k]:5d} {c[k] / total:6.2%}")
    print("  no_kd2 chars:", no_kd)
    print("  answers/kanji:", sorted(Counter(len(ds.get(s['id']) or []) for s in kanji).items()))
    print("  same-as-literal count:", same_as_literal)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
