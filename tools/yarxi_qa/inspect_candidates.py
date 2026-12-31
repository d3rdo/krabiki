#!/usr/bin/env python3
"""Inspect specific kanji: WK accepted meanings, KANJIDIC2 meanings, our answers,
literal/KD2 decomposition, Yarxi gloss and the reverse translation map.

Usage: python3 tools/yarxi_qa/inspect_candidates.py 泉 鉛 党 爪
"""
from __future__ import annotations

import gzip
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORK = ROOT / "raw/work"
SNAPSHOT = ROOT / "snapshots/2026-12-30/subjects.normalized.jsonl"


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
    todo_path = WORK / "en_todo.txt"
    if todo_path.exists():
        for line in todo_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                idx, en = line.split("\t", 1)
                todo[idx] = en.strip().lower()
    return {todo[i]: truth[i] for i in todo if i in truth}


def load_kanjidic() -> dict[str, list[str]]:
    path = ROOT / "data/sources/kanjidic2.xml.gz"
    if not path.exists():
        return {}
    root = ET.parse(gzip.open(path)).getroot()
    kd: dict[str, list[str]] = {}
    for ch in root.findall("character"):
        lit = ch.findtext("literal")
        kd[lit] = [
            m.text
            for m in ch.findall(".//meaning")
            if m.text and m.attrib.get("m_lang") in (None, "en")
        ]
    return kd


def good_kd(m: str) -> bool:
    return not re.search(r"radical \(no\.", m, re.I) and bool(re.search(r"[A-Za-z]", m))


def main(argv: list[str]) -> int:
    chars = argv[1:]
    if not chars:
        print(__doc__)
        return 2
    subs = [json.loads(l) for l in SNAPSHOT.open(encoding="utf-8")]
    kanji = {s["characters"]: s for s in subs if s.get("object") == "kanji" and not s.get("hidden_at")}
    ds = {r["subject_id"]: r["meaning_synonyms"] for r in json.loads((ROOT / "dataset.json").read_text(encoding="utf-8"))}

    TR = load_translation_map() if (WORK / "en_todo.txt").exists() else {}
    rev: dict[str, list[str]] = {}
    for en, ru in TR.items():
        rev.setdefault(ru, []).append(en)

    def trm(en: str) -> str | None:
        ru = TR.get(en.strip().lower())
        if not ru:
            return None
        if ru.strip().startswith("-") or ru.strip().endswith("-"):
            return None
        return ru

    KD = load_kanjidic()
    Y: dict[str, str | None] = {}
    yarxi_path = ROOT / "raw/jardic/yarxi_articles.jsonl"
    if yarxi_path.exists():
        for a in (json.loads(l) for l in yarxi_path.open(encoding="utf-8")):
            m = re.search(r"\{\\j ([^}]+)\}", a.get("text", ""))
            if m:
                mm = re.search(r"\{\\n ([^{}]*)\}", a["text"])
                Y[m.group(1).strip()] = mm.group(1).strip() if mm else None

    for ch in chars:
        s = kanji.get(ch)
        if s is None:
            print(f"=== {ch}: not a visible WK kanji")
            continue
        sid = s["id"]
        acc = [m["meaning"] for m in s.get("meanings") or [] if m.get("accepted_answer")]
        kd = KD.get(ch, [])
        kd2 = [m for m in kd if good_kd(m)][:2]
        literal = [trm(en) for en in acc if trm(en)]
        kd_ru = [trm(en) for en in kd2 if trm(en)]
        print(f"=== {ch} id={sid} L{s.get('level')}")
        print("  WK:", acc, "-> lit:", literal)
        print("  KD all:", kd)
        print("  KD top2:", kd2, "->", kd_ru)
        print("  ours:", ds.get(sid), "| Y:", Y.get(ch))
        print("  rev:", {a: rev.get(a) for a in ds.get(sid, [])})
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
