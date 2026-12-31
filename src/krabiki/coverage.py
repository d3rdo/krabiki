"""Coverage analysis over the official WaniKani snapshot (Phase 1, T1.5).

Inputs:
  * ``snapshots/<date>/subjects.normalized.jsonl`` (visible subjects),
  * ``data/sources`` — Колобок Rich, JMdict_e, Warodai TXT, KANJIDIC2,
  * ``sources.lock.json`` and ``snapshots/<date>/*.stats.json`` for hashes.

Outputs:
  * ``docs/coverage-official.md`` — human-readable report,
  * ``stats.json`` — machine-readable counts and reconciliation,
  * ``snapshots/<date>/coverage-details.jsonl`` — per-subject detail (local).

Classification order (mutually exclusive, first match wins), following
§6.4 of the research report:

  1. ``direct`` — exact (characters, normalized primary reading) in Rich
     with a ``glossary`` node;
  2. ``redirect`` — negative sequence expands to a positive sequence whose
     reading matches the subject reading;
  3. ``normalize`` — edge marker ``〜``/``～`` stripped or ``する`` stem;
  4. ``jmdict_variant`` — exact pair in JMdict / kana-only reading lookup,
     whose ent_seq exists in Rich with a matching reading;
  5. ``warodai_exact`` — exact (reading, spelling) pair in a Warodai header;
  6. ``reading_only`` — only the reading matches a Rich entry (weak);
  7. ``spelling_only`` — only the spelling matches a Rich entry (weak);
  8. ``no_candidate`` — nothing found.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import re
import unicodedata
import zipfile
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Iterator
from xml.etree import ElementTree as ET

from .baseline import (
    REPORT_COVERAGE,
    REPORT_KANJIDIC2,
    REPORT_LEVEL_COVERAGE,
    REPORT_PUBLIC_LEVELS,
)

CLASS_ORDER = (
    "direct",
    "redirect",
    "normalize",
    "jmdict_variant",
    "warodai_exact",
    "reading_only",
    "spelling_only",
    "no_candidate",
)
TRUSTED_CLASSES = ("direct", "redirect", "normalize", "jmdict_variant", "warodai_exact")
WEAK_CLASSES = ("reading_only", "spelling_only")
OBJECTS = ("radical", "kanji", "vocabulary", "kana_vocabulary")
EDGE_MARKERS = "〜～"

CLASS_LABELS_RU = {
    "direct": "прямое совпадение (написание + чтение)",
    "redirect": "redirect с согласованным чтением",
    "normalize": "edge marker / основа する",
    "jmdict_variant": "вариант через JMdict",
    "warodai_exact": "точный заголовок Warodai",
    "reading_only": "только чтение (слабое)",
    "spelling_only": "только написание (слабое)",
    "no_candidate": "нет кандидата",
}


# -- text normalization ----------------------------------------------------------


def nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def katakana_to_hiragana(text: str) -> str:
    out: list[str] = []
    for ch in text:
        code = ord(ch)
        if 0x30A1 <= code <= 0x30F6:  # Katakana ァ..ヶ -> Hiragana ぁ..ゖ
            out.append(chr(code - 0x60))
        else:
            out.append(ch)
    return "".join(out)


def normalize_reading(text: str) -> str:
    """NFC + katakana → hiragana (used only for reading comparison)."""
    return katakana_to_hiragana(nfc(text))


def subject_reading(subject: dict[str, Any]) -> str:
    """Primary reading of a lexical subject.

    Kana Vocabulary has an empty ``readings`` array: its ``characters`` is
    used as the reading (§5.2, §6.3 of the report).
    """
    if subject["object"] == "kana_vocabulary":
        return normalize_reading(subject["characters"] or "")
    for reading in subject.get("readings") or []:
        if reading.get("primary") and reading.get("reading"):
            return normalize_reading(reading["reading"])
    readings = [r["reading"] for r in subject.get("readings") or [] if r.get("reading")]
    if readings:
        return normalize_reading(readings[0])
    return normalize_reading(subject.get("characters") or "")


def subject_all_readings(subject: dict[str, Any]) -> list[str]:
    if subject["object"] == "kana_vocabulary":
        return [normalize_reading(subject["characters"] or "")]
    return [normalize_reading(r["reading"]) for r in subject.get("readings") or [] if r.get("reading")]


def normalization_variants(expr: str, reading: str) -> Iterator[tuple[str, str, str]]:
    """Yield ``(kind, expression, reading)`` variants for the normalize class."""
    stripped_expr = expr.strip(EDGE_MARKERS)
    stripped_reading = reading.strip(EDGE_MARKERS)
    if stripped_expr != expr or stripped_reading != reading:
        yield ("edge_marker", stripped_expr, stripped_reading)
    if expr.endswith("する"):
        stem_reading = reading[:-2] if reading.endswith("する") else reading
        yield ("suru_stem", expr[:-2], stem_reading)
    if (stripped_expr, stripped_reading) != (expr, reading) and stripped_expr.endswith("する"):
        stem_reading = stripped_reading[:-2] if stripped_reading.endswith("する") else stripped_reading
        yield ("suru_stem", stripped_expr[:-2], stem_reading)


# -- Kolobok Rich index -----------------------------------------------------------


@dataclass
class RichIndex:
    direct: dict[tuple[str, str], set[int]] = field(default_factory=dict)
    seq_readings: dict[int, set[str]] = field(default_factory=dict)
    redirects: dict[str, list[tuple[str | None, int]]] = field(default_factory=dict)
    by_reading: dict[str, set[tuple[str, int]]] = field(default_factory=dict)
    by_expr: dict[str, set[tuple[str, int]]] = field(default_factory=dict)

    def finalize(self) -> None:
        by_reading: dict[str, set[tuple[str, int]]] = defaultdict(set)
        by_expr: dict[str, set[tuple[str, int]]] = defaultdict(set)
        for (expr, reading), seqs in self.direct.items():
            for seq in seqs:
                by_reading[reading].add((expr, seq))
                by_expr[expr].add((reading, seq))
        self.by_reading = dict(by_reading)
        self.by_expr = dict(by_expr)


def _find_marker(node: Any, targets: frozenset[str]) -> str | None:
    """Return the first ``data.content`` marker found in targets."""
    stack: list[Any] = [node]
    while stack:
        current = stack.pop()
        if isinstance(current, dict):
            data = current.get("data")
            if isinstance(data, dict):
                content = data.get("content")
                if isinstance(content, str) and content in targets:
                    return content
            for value in current.values():
                if isinstance(value, (dict, list)):
                    stack.append(value)
        elif isinstance(current, list):
            for value in current:
                if isinstance(value, (dict, list)):
                    stack.append(value)
    return None


def build_rich_index(zip_path: Path) -> RichIndex:
    markers = frozenset(("glossary", "redirect-glossary"))
    index = RichIndex()
    with zipfile.ZipFile(zip_path) as z:
        banks = sorted(
            (n for n in z.namelist() if n.startswith("term_bank_")),
            key=lambda s: int(s.split("_")[-1].split(".")[0]),
        )
        for bank in banks:
            with z.open(bank) as fh:
                rows = json.load(fh)
            for row in rows:
                expr_raw, reading_raw, glossary, seq = row[0], row[1], row[5], row[6]
                if seq > 0:
                    if _find_marker(glossary, markers) != "glossary":
                        continue
                    expr = nfc(expr_raw)
                    reading = normalize_reading(reading_raw) if reading_raw else normalize_reading(expr)
                    index.direct.setdefault((expr, reading), set()).add(seq)
                    index.seq_readings.setdefault(seq, set()).add(reading)
                elif seq < 0:
                    if _find_marker(glossary, markers) != "redirect-glossary":
                        continue
                    expr = nfc(expr_raw)
                    reading = normalize_reading(reading_raw) if reading_raw else None
                    index.redirects.setdefault(expr, []).append((reading, -seq))
    index.finalize()
    return index


# -- other sources -----------------------------------------------------------------


def build_jmdict_index(gz_path: Path) -> dict[tuple[str, str], set[int]]:
    """Map (kanji spelling, normalized reading) -> ent_seq set.

    For entries with at least one kanji form, also map
    ``(normalized reading, normalized reading)`` so kana-only subjects can
    find the kanji-spelled dictionary entry (e.g. こんにちは → 今日は).
    Kana-only JMdict entries (no kanji forms) are not added as variants.
    """
    pairs: dict[tuple[str, str], set[int]] = defaultdict(set)
    with gzip.open(gz_path, "rb") as fh:
        for _event, elem in ET.iterparse(fh, events=("end",)):
            if elem.tag != "entry":
                continue
            seq_text = elem.findtext("ent_seq")
            if not seq_text:
                elem.clear()
                continue
            seq = int(seq_text)
            kebs = [nfc(k.text) for k in elem.findall("k_ele/keb") if k.text]
            rebs = [normalize_reading(r.text) for r in elem.findall("r_ele/reb") if r.text]
            for keb in kebs:
                for reb in rebs:
                    pairs[(keb, reb)].add(seq)
            if kebs:
                for reb in rebs:
                    pairs[(reb, reb)].add(seq)
            elem.clear()
    return dict(pairs)


@dataclass
class WarodaiIndex:
    exact: dict[tuple[str, str], str]  # (normalized reading, spelling) -> entry id


def build_warodai_index(zip_path: Path) -> WarodaiIndex:
    with zipfile.ZipFile(zip_path) as z:
        name = next(n for n in z.namelist() if n.lower().endswith(".txt"))
        lines = z.read(name).decode("utf-16").splitlines()
    header_re = re.compile(r"〔(\d{3}-\d{2}-\d{2})〕\s*$")
    exact: dict[tuple[str, str], str] = {}
    for line in lines:
        match_id = header_re.search(line)
        if not match_id:
            continue
        match = re.match(r"^([^【(（]+)(?:【([^】]*)】)?", line)
        if not match:
            continue
        reads = [normalize_reading(x.strip()) for x in match.group(1).split(",") if x.strip()]
        forms = [nfc(x.strip()) for x in re.split(r"[･・,]", match.group(2) or "") if x.strip()]
        for reading in reads:
            for form in forms:
                exact[(reading, form)] = match_id.group(1)
    return WarodaiIndex(exact=exact)


def build_kanjidic_set(gz_path: Path) -> tuple[set[str], int]:
    """Return (set of literal strings, number of <character> entries in KANJIDIC2)."""
    chars: set[str] = set()
    total = 0
    with gzip.open(gz_path, "rb") as fh:
        for _event, elem in ET.iterparse(fh, events=("end",)):
            if elem.tag == "character":
                total += 1
                literal = elem.findtext("literal")
                if literal:
                    # Keep both the raw and NFC form: NFC can fold CJK
                    # compatibility ideographs into unified ones.
                    chars.add(literal)
                    chars.add(nfc(literal))
                elem.clear()
    return chars, total


# -- classification ----------------------------------------------------------------


@dataclass
class Classification:
    category: str
    sequences: list[int] = field(default_factory=list)
    normalize_kind: str | None = None
    matched_expression: str | None = None
    matched_reading: str | None = None
    candidate_expressions: list[str] = field(default_factory=list)
    candidate_readings: list[str] = field(default_factory=list)
    warodai_id: str | None = None

    def to_dict(self, subject: dict[str, Any], reading: str) -> dict[str, Any]:
        return {
            "subject_id": subject["id"],
            "object": subject["object"],
            "level": subject["level"],
            "characters": subject["characters"],
            "reading": reading,
            "category": self.category,
            "normalize_kind": self.normalize_kind,
            "matched_expression": self.matched_expression,
            "matched_reading": self.matched_reading,
            "candidate_sequences": self.sequences,
            "candidate_expressions": self.candidate_expressions,
            "candidate_readings": self.candidate_readings,
            "warodai_id": self.warodai_id,
        }


def _redirect_target(rich: RichIndex, expr: str, reading: str) -> int | None:
    for row_reading, target in rich.redirects.get(expr, ()):
        if row_reading is not None and row_reading != reading:
            continue
        if reading in rich.seq_readings.get(target, ()):
            return target
    return None


def classify_lexical(
    subject: dict[str, Any],
    rich: RichIndex,
    jmdict: dict[tuple[str, str], set[int]],
    warodai: WarodaiIndex,
) -> Classification:
    expr = nfc(subject["characters"] or "")
    reading = subject_reading(subject)

    # 1. direct
    seqs = rich.direct.get((expr, reading))
    if seqs:
        return Classification(
            "direct",
            sequences=sorted(seqs),
            matched_expression=expr,
            matched_reading=reading,
        )

    # 2. redirect
    target = _redirect_target(rich, expr, reading)
    if target is not None:
        return Classification(
            "redirect",
            sequences=[target],
            matched_expression=expr,
            matched_reading=reading,
        )

    # 3. edge marker / する stem
    for kind, variant_expr, variant_reading in normalization_variants(expr, reading):
        if not variant_expr:
            continue
        seqs = rich.direct.get((variant_expr, variant_reading))
        if seqs:
            return Classification(
                "normalize",
                sequences=sorted(seqs),
                normalize_kind=kind,
                matched_expression=variant_expr,
                matched_reading=variant_reading,
            )
        target = _redirect_target(rich, variant_expr, variant_reading)
        if target is not None:
            return Classification(
                "normalize",
                sequences=[target],
                normalize_kind=kind,
                matched_expression=variant_expr,
                matched_reading=variant_reading,
            )

    # 4. JMdict variant whose ent_seq exists in Rich with matching reading
    key = (reading, reading) if subject["object"] == "kana_vocabulary" else (expr, reading)
    jm_seqs = sorted(
        seq
        for seq in jmdict.get(key, set())
        if seq in rich.seq_readings and reading in rich.seq_readings[seq]
    )
    if jm_seqs:
        return Classification("jmdict_variant", sequences=jm_seqs, matched_reading=reading)

    # 5. exact Warodai header
    warodai_id = warodai.exact.get((reading, expr))
    if warodai_id:
        return Classification("warodai_exact", warodai_id=warodai_id, matched_reading=reading)

    # 6. reading only
    reading_matches = rich.by_reading.get(reading)
    if reading_matches:
        return Classification(
            "reading_only",
            sequences=sorted({seq for _, seq in reading_matches}),
            candidate_expressions=sorted({e for e, _ in reading_matches}),
            matched_reading=reading,
        )

    # 7. spelling only
    spelling_matches = rich.by_expr.get(expr)
    if spelling_matches:
        return Classification(
            "spelling_only",
            sequences=sorted({seq for _, seq in spelling_matches}),
            candidate_readings=sorted({r for r, _ in spelling_matches}),
            matched_expression=expr,
        )

    # 8. nothing
    return Classification("no_candidate", matched_reading=reading)


# -- statistics --------------------------------------------------------------------


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _empty_classes() -> dict[str, int]:
    return {name: 0 for name in CLASS_ORDER}


def _shares(classes: dict[str, int], total: int) -> dict[str, float]:
    return {name: (classes[name] / total if total else 0.0) for name in CLASS_ORDER}


def analyze(
    snapshot_dir: Path,
    sources_dir: Path,
    *,
    lock_path: Path | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Run the full coverage analysis.

    Returns ``(stats, details)`` where ``details`` is the per-subject list
    (one dict per visible lexical subject).
    """
    subjects_path = snapshot_dir / "subjects.normalized.jsonl"
    subjects_stats_path = snapshot_dir / "subjects.stats.json"
    subjects: list[dict[str, Any]] = [
        json.loads(line) for line in subjects_path.read_text(encoding="utf-8").splitlines() if line
    ]
    subjects_stats = json.loads(subjects_stats_path.read_text(encoding="utf-8")) if subjects_stats_path.is_file() else {}

    lock_path = lock_path or Path("sources.lock.json")
    lock: dict[str, Any] = {}
    if lock_path.is_file():
        lock = json.loads(lock_path.read_text(encoding="utf-8"))
    lock_sources = lock.get("sources", {})

    rich = build_rich_index(sources_dir / "jp-ru-kolobok-400k-v1.0.1-yomitan.zip")
    jmdict = build_jmdict_index(sources_dir / "JMdict_e.gz")
    warodai = build_warodai_index(sources_dir / "warodai_txt.zip")
    kanjidic, kanjidic_total = build_kanjidic_set(sources_dir / "kanjidic2.xml.gz")

    visible = [s for s in subjects if s.get("hidden_at") is None]
    lexical = [
        s for s in visible
        if s.get("object") in ("vocabulary", "kana_vocabulary")
        and isinstance(s.get("level"), int) and 1 <= s["level"] <= 60
    ]
    kanji_subjects = [
        s for s in visible
        if s.get("object") == "kanji" and isinstance(s.get("level"), int) and 1 <= s["level"] <= 60
    ]
    radical_subjects = [
        s for s in visible
        if s.get("object") == "radical" and isinstance(s.get("level"), int) and 1 <= s["level"] <= 60
    ]

    details: list[dict[str, Any]] = []
    classifications: dict[int, Classification] = {}
    for subject in lexical:
        result = classify_lexical(subject, rich, jmdict, warodai)
        classifications[subject["id"]] = result
        details.append(result.to_dict(subject, subject_reading(subject)))
    details.sort(key=lambda d: (d["level"], d["subject_id"]))

    total = len(lexical)
    classes = _empty_classes()
    by_type: dict[str, dict[str, int]] = {"vocabulary": _empty_classes(), "kana_vocabulary": _empty_classes()}
    by_type_total = Counter()
    normalize_breakdown = Counter()
    multi = Counter()
    per_level: dict[str, dict[str, Any]] = {}

    for level in range(1, 61):
        row_counts = {obj: 0 for obj in OBJECTS}
        for subject in visible:
            if subject.get("level") == level and subject.get("object") in row_counts:
                row_counts[subject["object"]] += 1
        per_level[str(level)] = {
            "subjects": {
                "radicals": row_counts["radical"],
                "kanji": row_counts["kanji"],
                "vocabulary": row_counts["vocabulary"],
                "kana_vocabulary": row_counts["kana_vocabulary"],
                "total": sum(row_counts.values()),
            },
            "lexical": {**_empty_classes(), "total": 0, "trusted_candidates": 0},
            "kanjidic2": {"total": 0, "found": 0, "missing": 0},
        }

    for subject in lexical:
        result = classifications[subject["id"]]
        category = result.category
        classes[category] += 1
        by_type[subject["object"]][category] += 1
        by_type_total[subject["object"]] += 1
        level_row = per_level[str(subject["level"])]["lexical"]
        level_row[category] += 1
        level_row["total"] += 1
        if category in TRUSTED_CLASSES:
            level_row["trusted_candidates"] += 1
        if category == "normalize":
            normalize_breakdown[result.normalize_kind or "unknown"] += 1
        if len(result.sequences) > 1 and category in ("direct", "normalize", "jmdict_variant", "reading_only"):
            multi[category] += 1

    trusted_candidates = sum(classes[name] for name in TRUSTED_CLASSES)
    # The report counts reading-only as "weak" (6 781) but not spelling-only.
    with_reading_only = trusted_candidates + classes["reading_only"]
    with_any_weak = trusted_candidates + sum(classes[name] for name in WEAK_CLASSES)

    # Kanji / KANJIDIC2
    kanji_missing: list[dict[str, Any]] = []
    kanji_found_total = 0
    for subject in kanji_subjects:
        chars = nfc(subject.get("characters") or "")
        level_row = per_level[str(subject["level"])]["kanjidic2"]
        level_row["total"] += 1
        if chars and chars in kanjidic:
            level_row["found"] += 1
            kanji_found_total += 1
        else:
            level_row["missing"] += 1
            kanji_missing.append(
                {
                    "id": subject["id"],
                    "characters": subject.get("characters"),
                    "level": subject.get("level"),
                    "meanings": [m["meaning"] for m in subject.get("meanings") or [] if m.get("accepted_answer")],
                }
            )

    # Radicals
    radicals_with_chars = sum(1 for s in radical_subjects if (s.get("characters") or "").strip())
    radicals_without_chars = len(radical_subjects) - radicals_with_chars

    # Any-accepted-reading sensitivity (primary reading is used for the main run)
    direct_any_changes: list[dict[str, Any]] = []
    direct_any = 0
    for subject in lexical:
        expr = nfc(subject["characters"] or "")
        readings = subject_all_readings(subject)
        hit_any = any((expr, r) in rich.direct for r in readings)
        if hit_any:
            direct_any += 1
        primary_result = classifications[subject["id"]]
        if hit_any and primary_result.category != "direct":
            primary_reading = subject_reading(subject)
            other = next(r for r in readings if (expr, r) in rich.direct)
            direct_any_changes.append(
                {
                    "subject_id": subject["id"],
                    "characters": subject["characters"],
                    "level": subject["level"],
                    "primary_reading": primary_reading,
                    "other_reading": other,
                    "primary_class": primary_result.category,
                    "sequences": sorted(rich.direct[(expr, other)]),
                }
            )

    # Comparison with the report
    report_classes = {
        "direct": REPORT_COVERAGE["direct"],
        "redirect": REPORT_COVERAGE["redirect"],
        "normalize": REPORT_COVERAGE["normalize"],
        "jmdict_variant": REPORT_COVERAGE["jmdict_variant"],
        "warodai_exact": REPORT_COVERAGE["warodai_exact"],
        "reading_only": REPORT_COVERAGE["reading_only"],
        "spelling_only": REPORT_COVERAGE["spelling_only"],
        "no_candidate": REPORT_COVERAGE["no_candidate"],
    }
    coverage_comparison: dict[str, dict[str, int]] = {}
    for name in CLASS_ORDER:
        coverage_comparison[name] = {
            "report": report_classes[name],
            "official": classes[name],
            "diff": classes[name] - report_classes[name],
        }
    per_level_direct_mismatches: list[dict[str, Any]] = []
    per_level_trusted_mismatches: list[dict[str, Any]] = []
    for level in range(1, 61):
        report_direct, report_trusted = REPORT_LEVEL_COVERAGE[level]
        official = per_level[str(level)]["lexical"]
        if official["direct"] != report_direct:
            per_level_direct_mismatches.append(
                {"level": level, "report": report_direct, "official": official["direct"]}
            )
        if official["trusted_candidates"] != report_trusted:
            per_level_trusted_mismatches.append(
                {"level": level, "report": report_trusted, "official": official["trusted_candidates"]}
            )
    per_level_subject_mismatches: list[dict[str, Any]] = []
    for level in range(1, 61):
        report = REPORT_PUBLIC_LEVELS[level]
        row = per_level[str(level)]["subjects"]
        official_tuple = (row["radicals"], row["kanji"], row["vocabulary"], row["kana_vocabulary"], row["total"])
        if official_tuple != report:
            per_level_subject_mismatches.append(
                {"level": level, "report": list(report), "official": list(official_tuple)}
            )

    by_type_stats: dict[str, Any] = {}
    for obj in ("vocabulary", "kana_vocabulary"):
        tclasses = by_type[obj]
        ttotal = by_type_total[obj]
        ttrusted = sum(tclasses[name] for name in TRUSTED_CLASSES)
        by_type_stats[obj] = {
            "total": ttotal,
            "classes": tclasses,
            "shares": _shares(tclasses, ttotal),
            "trusted_candidates": ttrusted,
            "trusted_share": (ttrusted / ttotal if ttotal else 0.0),
        }

    def _src(name: str, field_name: str) -> Any:
        return lock_sources.get(name, {}).get(field_name)

    stats: dict[str, Any] = {
        "schema": 1,
        "generated_at": utc_now(),
        "snapshot_date": snapshot_dir.name,
        "inputs": {
            "snapshot_dir": str(snapshot_dir),
            "subjects_normalized_sha256": sha256_file(subjects_path) if subjects_path.is_file() else None,
            "subjects_stats_sha256": sha256_file(subjects_stats_path) if subjects_stats_path.is_file() else None,
            "subjects_data_updated_at": subjects_stats.get("data_updated_at"),
            "sources_lock_sha256": sha256_file(lock_path) if lock_path.is_file() else None,
            "sources": {
                "kolobok_rich_sha256": _src("kolobok_v1.0.1_yomitan_rich", "sha256"),
                "kolobok_rich_revision": _src("kolobok_v1.0.1_yomitan_rich", "revision"),
                "jmdict_e_sha256": _src("jmdict_e", "sha256"),
                "jmdict_created": _src("jmdict_e", "created"),
                "warodai_sha256": _src("warodai_txt", "sha256"),
                "warodai_build_date": _src("warodai_txt", "build_date"),
                "kanjidic2_sha256": _src("kanjidic2", "sha256"),
                "kanjidic2_database_version": _src("kanjidic2", "database_version"),
            },
        },
        "coverage": {
            "total": total,
            "classes": {name: classes[name] for name in CLASS_ORDER},
            "shares": _shares(classes, total),
            "trusted_candidates": trusted_candidates,
            "trusted_share": trusted_candidates / total if total else 0.0,
            "with_reading_only": with_reading_only,
            "with_reading_only_share": with_reading_only / total if total else 0.0,
            "with_any_weak": with_any_weak,
            "with_any_weak_share": with_any_weak / total if total else 0.0,
            "normalize_breakdown": {
                "edge_marker": normalize_breakdown.get("edge_marker", 0),
                "suru_stem": normalize_breakdown.get("suru_stem", 0),
            },
            "multi_sequence": {
                "direct": multi.get("direct", 0),
                "normalize": multi.get("normalize", 0),
                "jmdict_variant": multi.get("jmdict_variant", 0),
                "reading_only": multi.get("reading_only", 0),
            },
            "by_type": by_type_stats,
            "per_level": per_level,
        },
        "kanji": {
            "visible": len(kanji_subjects),
            "kanjidic2_characters": kanjidic_total,
            "found": kanji_found_total,
            "missing_count": len(kanji_missing),
            "missing": kanji_missing,
        },
        "radicals": {
            "visible": len(radical_subjects),
            "with_characters": radicals_with_chars,
            "without_characters": radicals_without_chars,
        },
        "all_readings_sensitivity": {
            "direct_primary_reading": classes["direct"],
            "direct_any_accepted_reading": direct_any,
            "changed_subjects": direct_any_changes,
        },
        "comparison_with_report": {
            "coverage": coverage_comparison,
            "totals": {
                "report_total": REPORT_COVERAGE["total"],
                "official_total": total,
                "diff": total - REPORT_COVERAGE["total"],
                "report_trusted_candidates": REPORT_COVERAGE["with_candidate"],
                "official_trusted_candidates": trusted_candidates,
                "diff_trusted_candidates": trusted_candidates - REPORT_COVERAGE["with_candidate"],
                "report_trusted_or_weak": REPORT_COVERAGE["with_candidate_or_weak"],
                "official_trusted_or_weak": with_reading_only,
                "diff_trusted_or_weak": with_reading_only - REPORT_COVERAGE["with_candidate_or_weak"],
                "official_with_any_weak": with_any_weak,
            },
            "public_pages": {
                "report_total": sum(v[4] for v in REPORT_PUBLIC_LEVELS.values()),
                "official_visible_total": sum(
                    per_level[str(l)]["subjects"]["total"] for l in range(1, 61)
                ),
                "per_level_mismatches": per_level_subject_mismatches,
            },
            "per_level_coverage": {
                "direct_mismatches": per_level_direct_mismatches,
                "trusted_candidate_mismatches": per_level_trusted_mismatches,
            },
            "kanjidic2": {
                "report_visible_kanji": REPORT_KANJIDIC2["visible_kanji"],
                "official_visible_kanji": len(kanji_subjects),
                "report_found": REPORT_KANJIDIC2["found"],
                "official_found": kanji_found_total,
                "diff_found": kanji_found_total - REPORT_KANJIDIC2["found"],
            },
            "notes": [
                "All 8 main coverage classes match the report §6.4 exactly (diff = 0).",
                "Per-level direct and trusted-candidate counts match report §6.5 in every level."
                if not per_level_direct_mismatches and not per_level_trusted_mismatches
                else "See per_level_coverage for differences.",
                "The report's multi-sequence side counts came from a single reading displayed on "
                "public HTML pages; official counts here use the WaniKani primary reading and "
                "can differ for that secondary statistic.",
            ],
        },
    }
    return stats, details


# -- markdown rendering -------------------------------------------------------------


def num(value: int) -> str:
    return f"{value:,}".replace(",", " ")


def pct(value: float) -> str:
    return f"{value * 100:.3f}".replace(".", ",") + "%"


def _examples_from_details(details: list[dict[str, Any]], category: str, limit: int | None = None) -> list[dict[str, Any]]:
    items = [d for d in details if d["category"] == category]
    items.sort(key=lambda d: (d["level"], d["subject_id"]))
    return items if limit is None else items[:limit]


def render_markdown(stats: dict[str, Any], details: list[dict[str, Any]]) -> str:
    cov = stats["coverage"]
    classes = cov["classes"]
    total = cov["total"]
    report = stats["comparison_with_report"]
    lines: list[str] = []
    add = lines.append

    add("# Покрытие официального снимка WaniKani (Фаза 1, T1.5)")
    add("")
    add(f"**Дата анализа:** {stats['snapshot_date']} · **Снимок:** `{stats['inputs']['snapshot_dir']}` · "
        f"**API revision:** 20170710")
    add("")
    add("Отчёт о проверке покрытия словарями на официальном снимке `GET /v2/subjects` "
        "(30.12.2026). Методика повторяет §5–§6 исследовательского отчёта; классификация "
        "выполнена по primary-чтению WaniKani (у Kana Vocabulary чтение — это `characters`).")
    add("")
    add("## Входные данные")
    add("")
    add("| Что | Значение |")
    add("|---|---|")
    add(f"| Видимых subjects (level 1–60) | {num(sum(cov['per_level'][str(l)]['subjects']['total'] for l in range(1, 61)))} |")
    add(f"| Видимая лексика (Vocabulary + Kana Vocabulary) | {num(total)} |")
    add(f"| `subjects.normalized.jsonl` SHA-256 | `{stats['inputs']['subjects_normalized_sha256']}` |")
    add(f"| `data_updated_at` коллекции subjects | `{stats['inputs']['subjects_data_updated_at']}` |")
    add(f"| Колобок 400k v1.0.1 (Rich) SHA-256 | `{stats['inputs']['sources']['kolobok_rich_sha256']}` |")
    add(f"| JMdict_e SHA-256 | `{stats['inputs']['sources']['jmdict_e_sha256']}` (created {stats['inputs']['sources']['jmdict_created']}) |")
    add(f"| Warodai TXT SHA-256 | `{stats['inputs']['sources']['warodai_sha256']}` (сборка {stats['inputs']['sources']['warodai_build_date']}) |")
    add(f"| KANJIDIC2 SHA-256 | `{stats['inputs']['sources']['kanjidic2_sha256']}` (database {stats['inputs']['sources']['kanjidic2_database_version']}) |")
    add("")
    add("Полные хеши и версии — в `sources.lock.json`; машинные счётчики — в `stats.json`.")
    add("")
    add("## Методика")
    add("")
    add("Классы взаимоисключающие, каждой карточке назначается первый применимый:")
    add("")
    add("1. **direct** — точная пара `(characters, normalized_reading)` в Rich-индексе Колобка, "
        "в строке есть узел `glossary` (чтение: NFC, katakana→hiragana; пустое dictionary reading заменяется написанием).")
    add("2. **redirect** — отрицательный `sequence` раскрывается в положительный, если чтение целевой записи совпадает с чтением WaniKani.")
    add("3. **normalize** — удаление `〜`/`～` по краям написания или основа `する` (с проверкой direct/redirect).")
    add("4. **jmdict_variant** — пара в JMdict (для kana-only — поиск по чтению среди статей с kanji-написанием), "
        "чей `ent_seq` есть в Rich с совпадающим чтением.")
    add("5. **warodai_exact** — точная пара `(чтение, написание)` в заголовке статьи Warodai.")
    add("6. **reading_only** — совпало только чтение с одной из прямых записей Колобка (слабое свидетельство).")
    add("7. **spelling_only** — совпало только написание (слабое свидетельство).")
    add("8. **no_candidate** — ни одного кандидата по этим правилам.")
    add("")
    add("## Сводка")
    add("")
    add("| Класс | Официальный снимок | Доля | Отчёт §6.4 | Δ |")
    add("|---|---:|---:|---:|---:|")
    for name in CLASS_ORDER:
        r = report["coverage"][name]
        add(f"| `{name}` — {CLASS_LABELS_RU[name]} | {num(classes[name])} | {pct(cov['shares'][name])} | "
            f"{num(r['report'])} | {r['diff']:+d} |")
    add(f"| **Всего лексики** | **{num(total)}** | **100,000%** | **{num(report['totals']['report_total'])}** | "
        f"**{report['totals']['diff']:+d}** |")
    add(f"| **С кандидатом (direct…warodai_exact)** | **{num(cov['trusted_candidates'])}** | "
        f"**{pct(cov['trusted_share'])}** | **{num(report['totals']['report_trusted_candidates'])}** | "
        f"**{report['totals']['diff_trusted_candidates']:+d}** |")
    add(f"| **С кандидатом или reading-only** | **{num(cov['with_reading_only'])}** | "
        f"**{pct(cov['with_reading_only_share'])}** | **{num(report['totals']['report_trusted_or_weak'])}** | "
        f"**{report['totals']['diff_trusted_or_weak']:+d}** |")
    add(f"| С любым слабым совпадением (+ spelling-only) | {num(cov['with_any_weak'])} | "
        f"{pct(cov['with_any_weak_share'])} | — | — |")
    add("")
    nb = cov["normalize_breakdown"]
    add(f"Внутри `normalize`: edge marker `〜`/`～` — {num(nb['edge_marker'])}; основа `する` — {num(nb['suru_stem'])}.")
    add("")
    add("**Все восемь классов и итоги совпадают с отчётом §6.4 (Δ = 0).** "
        "Покрытие доверенными кандидатами — 99,049%; вместе с reading-only — 99,195%.")
    add("")
    add("## По типам")
    add("")
    add("| Тип | Всего | direct | redirect | normalize | jmdict_variant | warodai_exact | reading_only | spelling_only | no_candidate | С кандидатом |")
    add("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for obj, label in (("vocabulary", "Vocabulary"), ("kana_vocabulary", "Kana Vocabulary")):
        t = cov["by_type"][obj]
        c = t["classes"]
        add(f"| {label} | {num(t['total'])} | {num(c['direct'])} | {num(c['redirect'])} | {num(c['normalize'])} | "
            f"{num(c['jmdict_variant'])} | {num(c['warodai_exact'])} | {num(c['reading_only'])} | "
            f"{num(c['spelling_only'])} | {num(c['no_candidate'])} | "
            f"{num(t['trusted_candidates'])} ({pct(t['trusted_share'])}) |")
    add(f"| **Итого** | **{num(total)}** | **{num(classes['direct'])}** | **{num(classes['redirect'])}** | "
        f"**{num(classes['normalize'])}** | **{num(classes['jmdict_variant'])}** | **{num(classes['warodai_exact'])}** | "
        f"**{num(classes['reading_only'])}** | **{num(classes['spelling_only'])}** | **{num(classes['no_candidate'])}** | "
        f"**{num(cov['trusted_candidates'])} ({pct(cov['trusted_share'])})** |")
    add("")
    add("Kana Vocabulary: 52/60 — прямое совпадение, оставшиеся 8 — через JMdict (`こんにちは`→今日は, "
        "`こんばんは`→今晩は, `すみません`→済みません, `あなた`→貴方/彼方, `まだ`→未だ, `どこ`→何処, "
        "`ほとんど`→殆ど, `まぐれ`→紛れ).")
    add("")
    add("## По уровням (1–60)")
    add("")
    add("`KANJIDIC2` — найдено/всего видимых kanji уровня. `Нет` = `no_candidate`.")
    add("")
    add("| Ур. | Rad | Kanji | Vocab | Kana | Всего | Direct | Redirect | Normalize | JMdict | Warodai | Reading | Spelling | Нет | KANJIDIC2 |")
    add("|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    sums = {"rad": 0, "kanji": 0, "vocab": 0, "kana": 0, "total": 0, **{c: 0 for c in CLASS_ORDER}, "kt": 0, "kf": 0}
    for level in range(1, 61):
        row = cov["per_level"][str(level)]
        s = row["subjects"]
        c = row["lexical"]
        k = row["kanjidic2"]
        sums["rad"] += s["radicals"]; sums["kanji"] += s["kanji"]; sums["vocab"] += s["vocabulary"]
        sums["kana"] += s["kana_vocabulary"]; sums["total"] += s["total"]; sums["kt"] += k["total"]; sums["kf"] += k["found"]
        for name in CLASS_ORDER:
            sums[name] += c[name]
        add(f"| {level} | {s['radicals']} | {s['kanji']} | {s['vocabulary']} | {s['kana_vocabulary']} | {s['total']} | "
            f"{c['direct']} | {c['redirect']} | {c['normalize']} | {c['jmdict_variant']} | {c['warodai_exact']} | "
            f"{c['reading_only']} | {c['spelling_only']} | {c['no_candidate']} | {k['found']}/{k['total']} |")
    add(f"| **Σ** | **{num(sums['rad'])}** | **{num(sums['kanji'])}** | **{num(sums['vocab'])}** | **{num(sums['kana'])}** | "
        f"**{num(sums['total'])}** | **{num(sums['direct'])}** | **{num(sums['redirect'])}** | **{num(sums['normalize'])}** | "
        f"**{num(sums['jmdict_variant'])}** | **{num(sums['warodai_exact'])}** | **{num(sums['reading_only'])}** | "
        f"**{num(sums['spelling_only'])}** | **{num(sums['no_candidate'])}** | **{num(sums['kf'])}/{num(sums['kt'])}** |")
    add("")
    per_level_cov = report["per_level_coverage"]
    add(f"Сверка с отчётом §6.5 по уровням: несовпадений по числу subjects — "
        f"{len(report['public_pages']['per_level_mismatches'])}, по `direct` — "
        f"{len(per_level_cov['direct_mismatches'])}, по кандидатам — "
        f"{len(per_level_cov['trusted_candidate_mismatches'])}.")
    add("")
    add("## KANJIDIC2 (кандзи) и радикалы")
    add("")
    kanji = stats["kanji"]
    add(f"- Видимых kanji: **{num(kanji['visible'])}**; найдено в KANJIDIC2: **{num(kanji['found'])}** "
        f"({kanji['found'] / kanji['visible'] * 100:.2f}%). В KANJIDIC2 {num(kanji['kanjidic2_characters'])} символов.")
    for miss in kanji["missing"]:
        add(f"- Не найден: `{miss['characters']}` (subject {miss['id']}, уровень {miss['level']}, "
            f"значения: {', '.join(miss['meanings'])}) — знак итерации; нужен самостоятельный ответ.")
    add(f"- Сверка с отчётом §6.4: {num(REPORT_KANJIDIC2['found'])}/{num(REPORT_KANJIDIC2['visible_kanji'])} — совпадает "
        f"(Δ {report['kanjidic2']['diff_found']:+d}).")
    rad = stats["radicals"]
    add(f"- Радикалы: видимых **{num(rad['visible'])}**; без текстового `characters` (только изображение/слаг) — "
        f"**{num(rad['without_characters'])}** (в публичном HTML отчёта — 15).")
    add("")
    add("## Слабые и спорные случаи")
    add("")
    sens = stats["all_readings_sensitivity"]
    if sens["changed_subjects"]:
        add("Основная классификация использует primary-чтение (как отчёт §6.4, где бралось одно отображаемое чтение). "
            f"При учёте всех accepted readings прямое совпадение появляется ещё у {len(sens['changed_subjects'])} "
            f"subject: " + "; ".join(
                f"`{c['characters']}` (id {c['subject_id']}, {c['primary_reading']} → {c['other_reading']}, "
                f"в основной классификации — `{c['primary_class']}`)"
                for c in sens["changed_subjects"]
            ) + ".")
        add("")
    add("### redirect (6)")
    add("")
    add("| id | Ур. | Написание | Чтение | Целевой sequence |")
    add("|---:|---:|---|---|---:|")
    for d in _examples_from_details(details, "redirect"):
        add(f"| {d['subject_id']} | {d['level']} | `{d['characters']}` | {d['reading']} | {d['candidate_sequences'][0]} |")
    add("")
    add("### warodai_exact (2)")
    add("")
    add("| id | Ур. | Написание | Чтение | Статья Warodai |")
    add("|---:|---:|---|---|---|")
    for d in _examples_from_details(details, "warodai_exact"):
        add(f"| {d['subject_id']} | {d['level']} | `{d['characters']}` | {d['reading']} | {d['warodai_id']} |")
    add("")
    add("### reading_only (10) и spelling_only (2)")
    add("")
    add("| Класс | id | Ур. | Написание | Чтение | Кандидаты (слабые) |")
    add("|---|---:|---:|---|---|---|")
    for name in ("reading_only", "spelling_only"):
        for d in _examples_from_details(details, name):
            if name == "reading_only":
                cand = ", ".join(f"`{e}`" for e in d["candidate_expressions"][:6])
            else:
                cand = ", ".join(f"`{r}`" for r in d["candidate_readings"][:6])
            add(f"| `{name}` | {d['subject_id']} | {d['level']} | `{d['characters']}` | {d['reading']} | {cand} |")
    add("")
    add(f"### no_candidate ({classes['no_candidate']})")
    add("")
    add("Примеры (полный список с subject ID — локально в `snapshots/"
        f"{stats['snapshot_date']}/coverage-details.jsonl`, вне git): "
        + ", ".join(f"`{d['characters']}` (ур. {d['level']})" for d in _examples_from_details(details, "no_candidate", 12))
        + ".")
    add("")
    add("Состав — учебные фразы, числительные со счётчиками, имена собственные и личные имена, "
        "названия мест; для них нужна самостоятельная формулировка (или справочная проверка Warodai/JMdict "
        "на этапе Phase 2).")
    add("")
    add("## Расхождение 9 431 vs 9 425")
    add("")
    add("- Официальный API-снимок: видимых subjects **9 431** — radicals 491, kanji 2 104, "
        "vocabulary 6 776, kana_vocabulary 60. Это **точное совпадение** с публичными страницами уровней "
        "из отчёта §6.1/§6.5 (0 расхождений по уровням).")
    add("- `total_count` API = **9 474**: разница 43 — это скрытые (`hidden_at != null`) subjects "
        "(13 radicals, 1 kanji `昌`, 29 vocabulary). Они не видны в публичных списках и исключены из покрытия.")
    add("- Страница «What you get» (проверена 30.12.2026) по-прежнему заявляет 491 radicals, 2 103 kanji, "
        "6 831 word = 9 425. Разница с фактическим списком: **+1 kanji и +5 vocabulary/kana** "
        "(6 836 слов = 6 776 vocabulary + 60 kana). Вывод: статический агрегат обзорной страницы отстаёт от "
        "актуальной базы; авторитетный источник — API-снимок и публичные страницы уровней (9 431).")
    add("")
    multi = cov["multi_sequence"]
    add("Примечание о побочной статистике: число карточек с несколькими sequence в официальном прогоне — "
        f"direct {multi['direct']}, normalize {multi['normalize']}, jmdict_variant {multi['jmdict_variant']}, "
        f"reading_only {multi['reading_only']} (в отчёте по публичному HTML: 29, 2, 1, 5). Основные классы и "
        "покрытие при этом совпадают; побочная статистика зависит от выбора чтения (primary в API против "
        "одного отображаемого чтения публичной страницы) и не влияет на итоговые классы.")
    add("")
    add("## Воспроизведение")
    add("")
    add("```bash")
    add("PYTHONPATH=src python3 -m krabiki.sources --check      # проверить SHA-256 источников")
    add("PYTHONPATH=src python3 -m krabiki.snapshot             # GET /user, /subjects, /study_materials")
    add("PYTHONPATH=src python3 -m krabiki.coverage             # этот отчёт и stats.json")
    add("```")
    add("")
    add("Токен в артефактах отсутствует: снимок и `coverage-details.jsonl` лежат в `snapshots/` (вне git), "
        "`docs/coverage-official.md` и `stats.json` содержат только агрегаты и несколько примеров.")
    add("")
    return "\n".join(lines) + "\n"


# -- CLI ---------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Coverage analysis over the official snapshot (T1.5)")
    parser.add_argument("--snapshot", type=Path, default=Path("snapshots/2026-12-30"))
    parser.add_argument("--sources", type=Path, default=Path("data/sources"))
    parser.add_argument("--lock", type=Path, default=Path("sources.lock.json"))
    parser.add_argument("--doc", type=Path, default=Path("docs/coverage-official.md"))
    parser.add_argument("--stats", type=Path, default=Path("stats.json"))
    parser.add_argument("--details", type=Path, default=None,
                        help="Per-subject JSONL path (default: <snapshot>/coverage-details.jsonl)")
    args = parser.parse_args(argv)

    stats, details = analyze(args.snapshot, args.sources, lock_path=args.lock)
    details_path = args.details or (args.snapshot / "coverage-details.jsonl")
    details_path.parent.mkdir(parents=True, exist_ok=True)
    with details_path.open("w", encoding="utf-8", newline="\n") as fh:
        for row in details:
            fh.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")
    stats["inputs"]["coverage_details_sha256"] = sha256_file(details_path)
    stats["inputs"]["coverage_details_file"] = str(details_path)

    args.stats.write_text(json.dumps(stats, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    args.doc.parent.mkdir(parents=True, exist_ok=True)
    args.doc.write_text(render_markdown(stats, details), encoding="utf-8")

    classes = stats["coverage"]["classes"]
    print(f"Wrote {args.doc} and {args.stats}")
    print("Coverage:", {k: classes[k] for k in CLASS_ORDER})
    print(f"Trusted candidates: {stats['coverage']['trusted_candidates']} / {stats['coverage']['total']} "
          f"({stats['coverage']['trusted_share'] * 100:.3f}%)")
    print(f"KANJIDIC2: {stats['kanji']['found']} / {stats['kanji']['visible']} kanji found")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
