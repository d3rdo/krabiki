#!/usr/bin/env python3
"""Compare our kanji answers (dataset.json) with Yarxi Russian glosses (``\\n``).

Reads a normalized subjects snapshot, the release dataset and the extracted
Yarxi articles; writes one JSONL row per kanji with the match kind.

Usage:
  python3 tools/yarxi_qa/kanji_compare.py \
    --snapshot snapshots/2026-12-30/subjects.normalized.jsonl \
    --dataset dataset.json \
    --yarxi raw/jardic/yarxi_articles.jsonl \
    --out raw/jardic/kanji_match_rows.jsonl
"""
from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

try:  # optional dependency; fallback below
    import snowballstemmer

    _STEMMER = snowballstemmer.RussianStemmer()

    def _stem(word: str) -> str:
        return _STEMMER.stemWord(word)

except Exception:  # pragma: no cover - fallback without snowballstemmer
    def _stem(word: str) -> str:
        return word[:5]


def norm(s: str) -> str:
    s = s.lower().replace("ё", "е")
    s = re.sub(r"\([^)]*\)", " ", s)
    s = re.sub(r"\[[^\]]*\]", " ", s)
    return s.strip()


def tokens(s: str) -> list[str]:
    return [t for t in re.findall(r"[а-яa-z0-9]+(?:-[а-яa-z0-9]+)?", norm(s)) if len(t) > 1 or t.isdigit()]


def stems(s: str) -> list[str]:
    return [_stem(t) for t in tokens(s)]


def common_prefix(a: str, b: str) -> int:
    n = 0
    for x, y in zip(a, b):
        if x != y:
            break
        n += 1
    return n


RANK = ["exact", "token", "stem", "prefix", "none"]


def match_kind(answer: str, y: str) -> str:
    """Compare one answer string with the Yarxi gloss string."""
    na, ny = norm(answer), norm(y)
    if na == ny:
        return "exact"
    ta, ty = tokens(na), tokens(ny)
    if set(ta) & set(ty):
        return "token"
    if set(stems(na)) & set(stems(ny)):
        return "stem"
    for a in set(ta):
        for b in set(ty):
            cp = common_prefix(a, b)
            mn = min(len(a), len(b))
            if cp >= 4 and cp >= 0.65 * mn:
                return "prefix"
    return "none"


def yarxi_gloss(text: str) -> str | None:
    m = re.search(r"\{\\n ([^{}]*)\}", text)
    return m.group(1).strip() if m else None


def load_yarxi(path: Path) -> dict[str, str | None]:
    out: dict[str, str | None] = {}
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            a = json.loads(line)
            m = re.search(r"\{\\j ([^}]+)\}", a.get("text", ""))
            if m:
                out[m.group(1).strip()] = yarxi_gloss(a["text"])
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--snapshot", type=Path, default=ROOT / "snapshots/2026-12-30/subjects.normalized.jsonl")
    ap.add_argument("--dataset", type=Path, default=ROOT / "dataset.json")
    ap.add_argument("--yarxi", type=Path, default=ROOT / "raw/jardic/yarxi_articles.jsonl")
    ap.add_argument("--out", type=Path, default=ROOT / "raw/jardic/kanji_match_rows.jsonl")
    ap.add_argument("--samples", type=int, default=0, help="print N random 'none' rows for manual review")
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args(argv)

    subs = [json.loads(l) for l in args.snapshot.open(encoding="utf-8")]
    kanji = [s for s in subs if s.get("object") == "kanji" and not s.get("hidden_at")]
    ds = {r["subject_id"]: r["meaning_synonyms"] for r in json.loads(args.dataset.read_text(encoding="utf-8"))}
    yarxi = load_yarxi(args.yarxi)

    rows = []
    for s in kanji:
        ch = s["characters"]
        y = yarxi.get(ch)
        ours = ds.get(s["id"]) or []
        wk = [m["meaning"] for m in s.get("meanings") or [] if m.get("accepted_answer")]
        if y is None:
            kind = "no_yarxi"
        else:
            kinds = [match_kind(a, y) for a in ours]
            kind = min(kinds, key=RANK.index) if kinds else "none"
        rows.append(
            dict(id=s["id"], ch=ch, level=s.get("level"), wk=wk, ours=ours, y=y, kind=kind)
        )

    tot = len(rows)
    c = Counter(r["kind"] for r in rows)
    print(f"total kanji: {tot}")
    for k in RANK + ["no_yarxi"]:
        print(f"  {k:9s} {c[k]:5d} {c[k] / tot:6.2%}")
    match_any = sum(c[k] for k in RANK[:-1])
    print(f"match_any: {match_any} ({match_any / tot:.2%})")

    # how many kanji have a first answer that matches Yarxi (WK literal proxy)
    with_y = [r for r in rows if r["y"]]
    first = Counter(
        min((match_kind(a, r["y"]) for a in r["ours"][:1]), key=RANK.index) if r["ours"] else "none"
        for r in with_y
    )
    print("Yarxi vs first answer:", {k: first.get(k, 0) for k in RANK})
    print("answers per kanji:", sorted(Counter(len(r["ours"]) for r in rows).items()))

    if args.samples:
        import random

        none_rows = [r for r in rows if r["kind"] == "none"]
        random.seed(args.seed)
        for r in random.sample(none_rows, min(args.samples, len(none_rows))):
            print(f"{r['ch']} L{r['level']} WK={r['wk']} ours={r['ours']} Y={r['y']}")

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    print("written:", args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
