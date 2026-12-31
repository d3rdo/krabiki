"""Kolobok index (T2.2) and WaniKani subject shortlist matching (T2.3).

Normalization rules follow the research report (§5.2):

* Unicode NFC for forms, katakana→hiragana for readings;
* empty dictionary reading is indexed under the expression itself;
* exact pair ``(characters, reading)`` is the primary lookup;
* redirects (negative sequence) are resolved with a depth limit and cycle
  protection;
* controlled form transformations: edge ``〜``/``～`` markers and ``する`` base
  for verified suru/verbal-noun subjects;
* weak fallbacks (reading-only / spelling-only) are explicitly marked review.

The SQLite index is a local derived artefact (``raw/derived/...``), not part of
git.
"""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from typing import Any, Iterable

from .kolobok import (
    nfc,
    normalize_reading,
    strip_edge_markers,
    strip_redirect_parenthetical,
)

SCHEMA_VERSION = 1
MAX_REDIRECT_DEPTH = 4

# ---------------------------------------------------------------------------
# WaniKani ↔ JMdict part-of-speech mapping
# ---------------------------------------------------------------------------

# Values observed in the official 2026-12-30 snapshot (plus a few documented
# variants for future-proofing).  A trailing ``*`` is a prefix match.
WANIKANI_POS_TO_JMDICT: dict[str, tuple[str, ...]] = {
    "noun": ("n", "n-suf", "n-pref", "pn"),
    "independent noun": ("n",),
    "proper noun": ("pn", "n"),
    "verbal noun": ("vs", "vs-s", "vs-i", "vs-c", "n"),
    "する verb": ("vs", "vs-s", "vs-i", "vs-c"),
    "suru verb": ("vs", "vs-s", "vs-i", "vs-c"),
    "の adjective": ("adj-no", "n"),
    "godan verb": ("v5*", "v4*", "v-unspec"),
    "ichidan verb": ("v1", "v1-s", "v2*"),
    "transitive verb": ("vt",),
    "intransitive verb": ("vi",),
    "な adjective": ("adj-na", "adj-nari"),
    "い adjective": ("adj-i", "adj-ix", "adj-ku", "adj-shiku"),
    "adjective": (
        "adj-na",
        "adj-i",
        "adj-no",
        "adj-f",
        "adj-t",
        "adj-pn",
        "adj-nari",
        "adj-ku",
        "adj-shiku",
    ),
    "adverb": ("adv", "adv-to"),
    "suffix": ("suf", "n-suf"),
    "prefix": ("pref", "n-pref"),
    "expression": ("exp",),
    "numeral": ("num",),
    "pronoun": ("pron", "pn"),
    "counter": ("ctr",),
    "conjunction": ("conj",),
    "interjection": ("int",),
    "こそあど word": ("pn", "adj-pn", "adv"),
    "オノマトペ": ("adv", "adv-to", "exp"),
    "auxiliary verb": ("aux-v", "aux", "aux-adj"),
    "particle": ("prt",),
}

_SURU_POS = {"する verb", "verbal noun", "suru verb"}
_SURU_JMdict = {"vs", "vs-s", "vs-i", "vs-c"}

REASON_TEXT_RU: dict[str, str] = {
    "direct_pair": "прямое совпадение написания и чтения",
    "direct_unique": "однозначная прямая словарная статья",
    "multiple_sequences": "несколько словарных статей (омонимия sequence)",
    "pos_mismatch": "часть речи не совпадает с частью речи WaniKani",
    "redirect_resolved": "найдено через redirect с проверенным целью/чтением",
    "redirect_unresolved": "redirect не удалось раскрыть или цель не совпала",
    "edge_marker_stripped": "совпадение после удаления 〜/～ по краям",
    "suru_base": "совпадение по основе без する (нужна проверка формы)",
    "suru_pos_not_confirmed": "у словарной статьи нет vs-кода suru-глагола",
    "reading_only": "слабое совпадение только по чтению",
    "spelling_only": "слабое совпадение только по написанию (чтение иное)",
    "no_candidate": "словарный кандидат не найден",
    "radical_manual_name": "радикал: словарный поиск неприменим, нужно учебное название",
    "kanji_manual_formulation": "кандзи: словарный поиск неприменим, нужна самостоятельная формулировка",
    "kana_reading_fallback": "kana vocabulary: поиск по чтению как по написанию",
    "kana_alternate_form": "kana vocabulary: каноническая форма отличается от characters",
    "form_variant": "найдено по альтернативной форме/написанию",
}


def _expand_pos_codes(patterns: Iterable[str], available: set[str]) -> set[str]:
    out: set[str] = set()
    for pattern in patterns:
        if pattern.endswith("*"):
            prefix = pattern[:-1]
            out.update(code for code in available if code.startswith(prefix))
        else:
            out.add(pattern)
    return out


def pos_match(
    subject_pos: list[str], candidate_pos: list[str]
) -> tuple[bool | None, dict[str, Any]]:
    """Compare WaniKani parts of speech with JMdict POS codes.

    Returns ``(True|False|None, evidence)``; ``None`` means there is not enough
    information to judge (empty POS, unclassified ``unc`` only, or unknown
    WaniKani label).
    """
    candidate_set = set(candidate_pos)
    evidence = {
        "subject_pos": list(subject_pos),
        "candidate_pos": list(candidate_pos),
        "mapped_codes": [],
        "matched_codes": [],
        "unknown_labels": [],
    }
    if not subject_pos or not candidate_set:
        return None, evidence
    if candidate_set <= {"unc"}:
        return None, evidence

    mapped: set[str] = set()
    unknown: list[str] = []
    for label in subject_pos:
        patterns = WANIKANI_POS_TO_JMDICT.get(label)
        if not patterns:
            unknown.append(label)
            continue
        mapped |= _expand_pos_codes(patterns, candidate_set)
    evidence["mapped_codes"] = sorted(mapped)
    evidence["unknown_labels"] = unknown
    matched = sorted(mapped & candidate_set)
    evidence["matched_codes"] = matched
    if matched:
        return True, evidence
    if not mapped:
        return None, evidence
    return False, evidence


# ---------------------------------------------------------------------------
# SQLite store
# ---------------------------------------------------------------------------


def build_sqlite_store(
    derived_dir: str | Path, sqlite_path: str | Path | None = None
) -> Path:
    """Build ``kolobok.sqlite`` from terms/rows/redirects JSONL."""
    derived_dir = Path(derived_dir)
    sqlite_path = Path(sqlite_path) if sqlite_path else derived_dir / "kolobok.sqlite"
    if sqlite_path.exists():
        sqlite_path.unlink()

    conn = sqlite3.connect(sqlite_path)
    try:
        conn.executescript(
            """
            PRAGMA journal_mode=OFF;
            PRAGMA synchronous=OFF;
            CREATE TABLE meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            CREATE TABLE rows (
                row_id INTEGER PRIMARY KEY,
                expression TEXT NOT NULL,
                reading TEXT NOT NULL,
                reading_norm TEXT NOT NULL,
                sequence INTEGER NOT NULL,
                kind TEXT NOT NULL,
                score INTEGER NOT NULL,
                rules TEXT NOT NULL,
                tags TEXT NOT NULL,
                term_tags TEXT NOT NULL
            );
            CREATE TABLE terms (
                row_id INTEGER NOT NULL,
                sense_idx INTEGER NOT NULL,
                group_idx INTEGER NOT NULL,
                sequence INTEGER NOT NULL,
                expression TEXT NOT NULL,
                reading TEXT NOT NULL,
                pos TEXT NOT NULL,
                glosses TEXT NOT NULL,
                constraints TEXT NOT NULL,
                PRIMARY KEY (row_id, sense_idx)
            );
            CREATE TABLE redirects (
                row_id INTEGER PRIMARY KEY,
                sequence INTEGER NOT NULL,
                expression TEXT NOT NULL,
                reading TEXT NOT NULL,
                reading_norm TEXT NOT NULL,
                target TEXT NOT NULL,
                target_query TEXT NOT NULL,
                target_reading TEXT NOT NULL,
                summary_target TEXT NOT NULL,
                notes TEXT NOT NULL
            );
            """
        )

        with open(derived_dir / "rows.jsonl", encoding="utf-8") as handle:
            for line in handle:
                obj = json.loads(line)
                # Index key: empty dictionary reading is replaced by expression.
                reading_key = obj["reading_norm"] or normalize_reading(
                    obj["expression"]
                )
                conn.execute(
                    "INSERT INTO rows VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (
                        obj["row_id"],
                        obj["expression"],
                        obj["reading"],
                        reading_key,
                        obj["sequence"],
                        obj["kind"],
                        obj["score"],
                        obj["rules"],
                        obj["tags"],
                        obj["term_tags"],
                    ),
                )

        term_batch: list[tuple[Any, ...]] = []
        with open(derived_dir / "terms.jsonl", encoding="utf-8") as handle:
            for line in handle:
                obj = json.loads(line)
                term_batch.append(
                    (
                        obj["row_id"],
                        obj["sense_idx"],
                        obj["group_idx"],
                        obj["sequence"],
                        obj["expression"],
                        obj["reading"],
                        json.dumps(obj["pos"], ensure_ascii=False),
                        json.dumps(obj["glosses"], ensure_ascii=False),
                        json.dumps(obj["constraints"], ensure_ascii=False),
                    )
                )
                if len(term_batch) >= 20000:
                    conn.executemany(
                        "INSERT INTO terms VALUES (?,?,?,?,?,?,?,?,?)", term_batch
                    )
                    term_batch.clear()
        if term_batch:
            conn.executemany(
                "INSERT INTO terms VALUES (?,?,?,?,?,?,?,?,?)", term_batch
            )

        redirects_count = 0
        with open(derived_dir / "redirects.jsonl", encoding="utf-8") as handle:
            for line in handle:
                obj = json.loads(line)
                conn.execute(
                    "INSERT INTO redirects VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (
                        obj["row_id"],
                        obj["sequence"],
                        obj["expression"],
                        obj["reading"],
                        obj["reading_norm"] or normalize_reading(obj["expression"]),
                        obj["target"],
                        obj["target_query"],
                        obj["target_reading"],
                        obj["summary_target"],
                        json.dumps(obj["notes"], ensure_ascii=False),
                    ),
                )
                redirects_count += 1

        conn.executescript(
            """
            CREATE INDEX idx_rows_key ON rows(expression, reading_norm);
            CREATE INDEX idx_rows_expr ON rows(expression);
            CREATE INDEX idx_rows_reading ON rows(reading_norm);
            CREATE INDEX idx_rows_seq ON rows(sequence);
            CREATE INDEX idx_redirects_seq ON redirects(sequence);
            """
        )
        meta = {
            "schema": str(SCHEMA_VERSION),
            "rows": str(conn.execute("SELECT COUNT(*) FROM rows").fetchone()[0]),
            "glossary_rows": str(
                conn.execute(
                    "SELECT COUNT(*) FROM rows WHERE kind='glossary'"
                ).fetchone()[0]
            ),
            "redirects": str(redirects_count),
        }
        manifest_path = derived_dir / "manifest.json"
        if manifest_path.exists():
            meta["source_sha256"] = json.loads(
                manifest_path.read_text(encoding="utf-8")
            )["source"]["sha256"]
        conn.executemany("INSERT INTO meta VALUES (?,?)", meta.items())
        conn.commit()
    finally:
        conn.close()
    return sqlite_path


class KolobokStore:
    """Read-only access to the SQLite Kolobok index."""

    def __init__(self, sqlite_path: str | Path):
        self.sqlite_path = Path(sqlite_path)
        self.conn = sqlite3.connect(f"file:{self.sqlite_path}?mode=ro", uri=True)
        self.conn.row_factory = sqlite3.Row
        self._senses_cache: dict[int, list[dict[str, Any]]] = {}
        self._rows_cache: dict[int, dict[str, Any]] = {}

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "KolobokStore":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    @staticmethod
    def _row_dict(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "row_id": row["row_id"],
            "expression": row["expression"],
            "reading": row["reading"],
            "reading_norm": row["reading_norm"],
            "sequence": row["sequence"],
            "kind": row["kind"],
            "score": row["score"],
            "rules": row["rules"],
            "tags": row["tags"],
            "term_tags": row["term_tags"],
        }

    def rows_by_key(self, expression: str, reading_norm: str) -> list[dict[str, Any]]:
        cur = self.conn.execute(
            "SELECT * FROM rows WHERE expression = ? AND reading_norm = ? "
            "ORDER BY score DESC, sequence, reading",
            (nfc(expression), normalize_reading(reading_norm)),
        )
        return [self._row_dict(r) for r in cur.fetchall()]

    def rows_by_expression(
        self, expression: str, *, limit: int | None = None
    ) -> list[dict[str, Any]]:
        sql = "SELECT * FROM rows WHERE expression = ? ORDER BY score DESC, sequence, reading"
        params: list[Any] = [nfc(expression)]
        if limit:
            sql += " LIMIT ?"
            params.append(limit)
        cur = self.conn.execute(sql, params)
        return [self._row_dict(r) for r in cur.fetchall()]

    def rows_by_reading(
        self, reading_norm: str, *, limit: int | None = None
    ) -> list[dict[str, Any]]:
        sql = "SELECT * FROM rows WHERE reading_norm = ? ORDER BY score DESC, sequence, reading"
        params: list[Any] = [normalize_reading(reading_norm)]
        if limit:
            sql += " LIMIT ?"
            params.append(limit)
        cur = self.conn.execute(sql, params)
        return [self._row_dict(r) for r in cur.fetchall()]

    def rows_by_sequence(self, sequence: int) -> list[dict[str, Any]]:
        cur = self.conn.execute(
            "SELECT * FROM rows WHERE sequence = ? ORDER BY score DESC, reading, expression",
            (sequence,),
        )
        return [self._row_dict(r) for r in cur.fetchall()]

    def redirect_by_row(self, row_id: int) -> dict[str, Any] | None:
        cur = self.conn.execute(
            "SELECT * FROM redirects WHERE row_id = ?", (row_id,)
        )
        row = cur.fetchone()
        return self._redirect_dict(row) if row is not None else None

    def redirect(self, sequence: int) -> dict[str, Any] | None:
        cur = self.conn.execute(
            "SELECT * FROM redirects WHERE sequence = ? ORDER BY row_id LIMIT 1",
            (sequence,),
        )
        row = cur.fetchone()
        return self._redirect_dict(row) if row is not None else None

    @staticmethod
    def _redirect_dict(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "row_id": row["row_id"],
            "sequence": row["sequence"],
            "expression": row["expression"],
            "reading": row["reading"],
            "reading_norm": row["reading_norm"],
            "target": row["target"],
            "target_query": row["target_query"],
            "target_reading": row["target_reading"],
            "summary_target": row["summary_target"],
            "notes": json.loads(row["notes"]),
        }

    def senses(self, row_id: int) -> list[dict[str, Any]]:
        if row_id in self._senses_cache:
            return self._senses_cache[row_id]
        cur = self.conn.execute(
            "SELECT sense_idx, group_idx, pos, glosses, constraints "
            "FROM terms WHERE row_id = ? ORDER BY sense_idx",
            (row_id,),
        )
        senses = [
            {
                "sense_idx": row["sense_idx"],
                "group_idx": row["group_idx"],
                "pos": json.loads(row["pos"]),
                "glosses": json.loads(row["glosses"]),
                "constraints": json.loads(row["constraints"]),
            }
            for row in cur.fetchall()
        ]
        self._senses_cache[row_id] = senses
        return senses

    def stats(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for name in ("rows", "terms", "redirects"):
            out[name] = self.conn.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0]
        return out


# ---------------------------------------------------------------------------
# Redirect resolution
# ---------------------------------------------------------------------------


def _target_variants(redirect: dict[str, Any]) -> list[str]:
    out: list[str] = []
    for raw in (
        redirect.get("target"),
        redirect.get("target_query"),
        redirect.get("summary_target"),
    ):
        if not raw:
            continue
        raw = nfc(raw)
        for variant in (raw, strip_redirect_parenthetical(raw)):
            if variant and variant not in out:
                out.append(variant)
    return out


def _row_matches_target_expression(row: dict[str, Any], variants: list[str]) -> bool:
    expr = nfc(row["expression"])
    return expr in variants or strip_redirect_parenthetical(expr) in variants


def _row_matches_target(
    row: dict[str, Any], variants: list[str], target_reading: str
) -> bool:
    if _row_matches_target_expression(row, variants):
        return True
    reading_norm = normalize_reading(row["reading"]) if row["reading"] else ""
    for variant in variants:
        if reading_norm and normalize_reading(variant) == reading_norm:
            return True
    if target_reading:
        norm_target = normalize_reading(target_reading)
        if reading_norm and norm_target == reading_norm:
            return True
    return False


def _row_reading_in_expected(
    row: dict[str, Any], expected_reading_norms: set[str] | None
) -> bool:
    if not expected_reading_norms:
        return True
    reading_norm = (
        normalize_reading(row["reading"])
        if row["reading"]
        else normalize_reading(row["expression"])
    )
    return reading_norm in expected_reading_norms


def _pick_target_rows(
    positive_rows: list[dict[str, Any]],
    variants: list[str],
    target_reading: str,
    expected_reading_norms: set[str] | None,
) -> tuple[list[dict[str, Any]], str]:
    """Prefer exact expression match, then reading match; check reading."""
    expr_matches = [
        row for row in positive_rows if _row_matches_target_expression(row, variants)
    ]
    reading_matches = [
        row
        for row in positive_rows
        if _row_matches_target(row, variants, target_reading)
        and not _row_matches_target_expression(row, variants)
    ]
    expr_filtered = [
        row for row in expr_matches if _row_reading_in_expected(row, expected_reading_norms)
    ]
    if expr_filtered:
        return expr_filtered, "expression"
    reading_filtered = [
        row
        for row in reading_matches
        if _row_reading_in_expected(row, expected_reading_norms)
    ]
    if reading_filtered:
        return reading_filtered, "reading"
    if expected_reading_norms and (expr_matches or reading_matches):
        return [], "reading_mismatch"
    return [], "not_found"


def resolve_redirect(
    store: KolobokStore,
    redirect_row: dict[str, Any],
    *,
    expected_reading_norms: set[str] | None = None,
    max_depth: int = MAX_REDIRECT_DEPTH,
) -> dict[str, Any]:
    """Resolve a negative-sequence redirect row to positive glossary rows.

    The redirect metadata is taken from the matched row itself (several rows
    can share one negative sequence).  A bounded depth and visited-set protect
    against chains/cycles.  If ``expected_reading_norms`` is provided, the
    resolved positive row must have that reading (verified redirect).
    """
    sequence = int(redirect_row["sequence"])
    if sequence >= 0:
        return {"ok": False, "reason": "not_a_redirect", "path": [sequence]}

    visited: set[int] = set()
    path: list[int] = []
    current_sequence = sequence
    current_row_id = redirect_row.get("row_id")
    chain_targets: list[dict[str, str]] = []

    for depth in range(1, max_depth + 1):
        if current_sequence in visited:
            return {
                "ok": False,
                "reason": "redirect_cycle",
                "path": path + [current_sequence],
            }
        visited.add(current_sequence)
        path.append(current_sequence)

        redirect = None
        if current_row_id is not None:
            redirect = store.redirect_by_row(int(current_row_id))
        if redirect is None:
            redirect = store.redirect(current_sequence)
        if redirect is None:
            return {"ok": False, "reason": "redirect_record_missing", "path": path}

        variants = _target_variants(redirect)
        target_reading = redirect.get("target_reading") or ""
        chain_targets.append(
            {
                "target": redirect["target"],
                "target_query": redirect["target_query"],
                "summary_target": redirect["summary_target"],
                "notes": " ".join(redirect["notes"]),
            }
        )

        # 1) Same |sequence| point in the positive space.
        positive_seq = abs(current_sequence)
        positive_rows = [
            row for row in store.rows_by_sequence(positive_seq) if row["sequence"] > 0
        ]
        matched, matched_by = _pick_target_rows(
            positive_rows, variants, target_reading, expected_reading_norms
        )
        if matched:
            return {
                "ok": True,
                "reason": "resolved_by_abs_sequence",
                "matched_by": matched_by,
                "path": path + [positive_seq],
                "depth": depth,
                "redirect": redirect,
                "rows": matched,
                "chain": chain_targets,
            }

        if matched_by == "reading_mismatch":
            return {
                "ok": False,
                "reason": "redirect_reading_mismatch",
                "path": path + [positive_seq],
                "depth": depth,
                "redirect": redirect,
                "rows": [],
                "chain": chain_targets,
            }

        # 2) Follow the target through the index (bounded).
        next_rows: list[dict[str, Any]] = []
        for variant in variants:
            norm_variant = normalize_reading(variant)
            next_rows.extend(store.rows_by_key(variant, norm_variant))
            next_rows.extend(
                store.rows_by_key(variant, normalize_reading(target_reading or variant))
            )
        for row in next_rows:
            if row["sequence"] == current_sequence:
                continue
            if _row_matches_target(row, variants, target_reading):
                if row["sequence"] > 0 and row["kind"] == "glossary":
                    if not _row_reading_in_expected(row, expected_reading_norms):
                        return {
                            "ok": False,
                            "reason": "redirect_reading_mismatch",
                            "path": path + [row["sequence"]],
                            "depth": depth,
                            "redirect": redirect,
                            "rows": [],
                            "chain": chain_targets,
                        }
                    return {
                        "ok": True,
                        "reason": "resolved_by_index",
                        "matched_by": "index",
                        "path": path + [row["sequence"]],
                        "depth": depth,
                        "redirect": redirect,
                        "rows": [row],
                        "chain": chain_targets,
                    }
                if row["sequence"] < 0 and row["sequence"] not in visited:
                    current_sequence = row["sequence"]
                    current_row_id = row.get("row_id")
                    break
        else:
            return {
                "ok": False,
                "reason": "redirect_target_not_found",
                "path": path,
                "redirect": redirect,
            }

    return {
        "ok": False,
        "reason": "redirect_depth_exceeded",
        "path": path,
        "chain": chain_targets,
    }


# ---------------------------------------------------------------------------
# Subject normalization and matching
# ---------------------------------------------------------------------------


def normalize_subject(record: dict[str, Any]) -> dict[str, Any]:
    """Accept a normalized snapshot row or a raw API subject record."""
    if "data" in record and isinstance(record["data"], dict) and "object" not in record:
        data = record["data"]
        base = {
            "id": record.get("id"),
            "object": record.get("object"),
            "data_updated_at": record.get("data_updated_at"),
        }
        merged = {**base, **data}
    else:
        merged = dict(record)

    meanings = []
    for m in merged.get("meanings") or []:
        if isinstance(m, dict):
            meanings.append(
                {
                    "meaning": m.get("meaning", ""),
                    "primary": bool(m.get("primary", False)),
                    "accepted_answer": bool(m.get("accepted_answer", True)),
                }
            )
        elif isinstance(m, str):
            meanings.append(
                {"meaning": m, "primary": False, "accepted_answer": True}
            )

    auxiliary = []
    for a in merged.get("auxiliary_meanings") or []:
        if isinstance(a, dict):
            auxiliary.append(
                {"meaning": a.get("meaning", ""), "type": a.get("type", "")}
            )

    readings = []
    for r in merged.get("readings") or []:
        if isinstance(r, dict):
            readings.append(
                {
                    "reading": r.get("reading", ""),
                    "primary": bool(r.get("primary", False)),
                    "accepted_answer": bool(r.get("accepted_answer", True)),
                    "type": r.get("type"),
                }
            )
        elif isinstance(r, str):
            readings.append(
                {"reading": r, "primary": False, "accepted_answer": True, "type": None}
            )

    accepted_meanings = [
        m["meaning"].strip()
        for m in meanings
        if m["accepted_answer"] and m["meaning"].strip()
    ]
    rejected_meanings = [
        m["meaning"].strip()
        for m in meanings
        if not m["accepted_answer"] and m["meaning"].strip()
    ]
    whitelist = [
        a["meaning"].strip()
        for a in auxiliary
        if a["type"] == "whitelist" and a["meaning"].strip()
    ]
    blacklist = [
        a["meaning"].strip()
        for a in auxiliary
        if a["type"] == "blacklist" and a["meaning"].strip()
    ]
    accepted_readings = [
        r["reading"] for r in readings if r["accepted_answer"] and r["reading"]
    ]
    if not accepted_readings:
        accepted_readings = [r["reading"] for r in readings if r["reading"]]

    return {
        "id": merged.get("id"),
        "object": merged.get("object"),
        "characters": nfc(merged.get("characters")) if merged.get("characters") else None,
        "slug": merged.get("slug"),
        "level": merged.get("level"),
        "hidden_at": merged.get("hidden_at"),
        "data_updated_at": merged.get("data_updated_at"),
        "meanings": meanings,
        "accepted_meanings": accepted_meanings,
        "rejected_meanings": rejected_meanings,
        "auxiliary_meanings": auxiliary,
        "whitelist": whitelist,
        "blacklist": blacklist,
        "readings": readings,
        "accepted_readings": accepted_readings,
        "primary_reading": next(
            (r["reading"] for r in readings if r["primary"] and r["reading"]),
            accepted_readings[0] if accepted_readings else None,
        ),
        "parts_of_speech": list(merged.get("parts_of_speech") or []),
    }


_MATCH_PRIORITY = {
    "direct": 0,
    "redirect": 1,
    "edge_marker": 2,
    "suru_base": 3,
    "spelling_only": 4,
    "reading_only": 5,
}


def _candidate_from_row(
    store: KolobokStore,
    row: dict[str, Any],
    *,
    subject_pos: list[str],
    match_type: str,
    matched_subject_reading: str | None,
    reasons: list[str] | None = None,
    flags: list[str] | None = None,
    redirect_meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    senses_in = store.senses(row["row_id"])
    senses: list[dict[str, Any]] = []
    union_pos: list[str] = []
    any_true = False
    any_known = False
    for sense in senses_in:
        ok, evidence = pos_match(subject_pos, sense["pos"])
        if ok is True:
            any_true = True
            any_known = True
        elif ok is False:
            any_known = True
        for code in sense["pos"]:
            if code not in union_pos:
                union_pos.append(code)
        senses.append(
            {
                "sense_idx": sense["sense_idx"],
                "group_idx": sense["group_idx"],
                "pos": sense["pos"],
                "pos_match": ok,
                "glosses": sense["glosses"],
                "constraints": sense["constraints"],
            }
        )
    if any_true:
        overall_pos: bool | None = True
    elif any_known:
        overall_pos = False
    else:
        overall_pos = None

    candidate = {
        "sequence": row["sequence"],
        "expression": row["expression"],
        "reading": row["reading"],
        "match_type": match_type,
        "matched_subject_reading": matched_subject_reading,
        "score": row["score"],
        "rules": row["rules"],
        "tags": row["tags"],
        "pos": union_pos,
        "pos_match": overall_pos,
        "senses": senses,
        "reasons": list(reasons or []),
        "flags": list(flags or []),
    }
    if redirect_meta:
        candidate["redirect"] = redirect_meta
    return candidate


def _dedupe_candidates(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    best: dict[tuple[int, str, str], dict[str, Any]] = {}
    for cand in candidates:
        key = (cand["sequence"], cand["expression"], cand["reading"])
        existing = best.get(key)
        if existing is None:
            best[key] = cand
            continue
        # keep the stronger match type; merge reasons/flags
        if _MATCH_PRIORITY.get(cand["match_type"], 99) < _MATCH_PRIORITY.get(
            existing["match_type"], 99
        ):
            for field in ("reasons", "flags"):
                merged = list(dict.fromkeys(cand.get(field, []) + existing.get(field, [])))
                cand[field] = merged
            best[key] = cand
        else:
            for field in ("reasons", "flags"):
                existing[field] = list(
                    dict.fromkeys(existing.get(field, []) + cand.get(field, []))
                )
    return list(best.values())


def _sort_candidates(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(
        candidates,
        key=lambda c: (
            _MATCH_PRIORITY.get(c["match_type"], 99),
            0 if c["pos_match"] is True else (1 if c["pos_match"] is None else 2),
            -int(c.get("score", 0)),
            c["sequence"],
            c["expression"],
            c["reading"],
        ),
    )


def _lookup_positive(
    store: KolobokStore,
    rows: list[dict[str, Any]],
    *,
    additions: list[dict[str, Any]],
    redirect_failures: list[dict[str, Any]],
    subject_pos: list[str],
    reading: str,
    match_type: str,
    reasons: list[str],
    expected_reading_norms: set[str] | None = None,
    flags: list[str] | None = None,
) -> None:
    for row in rows:
        if row["kind"] == "glossary" and row["sequence"] > 0:
            additions.append(
                _candidate_from_row(
                    store,
                    row,
                    subject_pos=subject_pos,
                    match_type=match_type,
                    matched_subject_reading=reading,
                    reasons=reasons,
                    flags=flags,
                )
            )
        elif row["sequence"] < 0:
            resolved = resolve_redirect(
                store, row, expected_reading_norms=expected_reading_norms
            )
            if resolved["ok"]:
                redirect_meta = {
                    "from_sequence": row["sequence"],
                    "from_expression": row["expression"],
                    "from_reading": row["reading"],
                    "target": resolved["redirect"]["target"],
                    "notes": resolved["redirect"]["notes"],
                    "path": resolved["path"],
                    "depth": resolved["depth"],
                }
                for target_row in resolved["rows"]:
                    redirect_reasons = [
                        r for r in reasons if r not in ("direct_pair", "spelling_only")
                    ] + ["redirect_resolved"]
                    if "spelling_only" in reasons:
                        redirect_reasons.append("spelling_only")
                    additions.append(
                        _candidate_from_row(
                            store,
                            target_row,
                            subject_pos=subject_pos,
                            match_type="redirect",
                            matched_subject_reading=reading,
                            reasons=redirect_reasons,
                            flags=flags,
                            redirect_meta=redirect_meta,
                        )
                    )
            else:
                redirect_failures.append(
                    {
                        "sequence": row["sequence"],
                        "expression": row["expression"],
                        "reading": row["reading"],
                        "reason": resolved.get("reason"),
                        "path": resolved.get("path"),
                    }
                )


def subject_reading_candidates(subject: dict[str, Any]) -> list[str]:
    obj = subject["object"]
    characters = subject.get("characters") or ""
    if obj == "kana_vocabulary":
        readings: list[str] = []
        if characters:
            readings.append(characters)
        for reading in subject["accepted_readings"]:
            if reading not in readings:
                readings.append(reading)
        return readings
    return list(subject["accepted_readings"])


def match_subject(store: KolobokStore, record: dict[str, Any]) -> dict[str, Any]:
    """Build the candidate shortlist for one WaniKani subject (T2.3)."""
    subject = normalize_subject(record)
    obj = subject["object"]
    characters = subject.get("characters") or ""
    pos = subject["parts_of_speech"]

    base_result: dict[str, Any] = {
        "subject_id": subject["id"],
        "object": obj,
        "level": subject["level"],
        "characters": subject.get("characters"),
        "slug": subject.get("slug"),
        "readings": [r["reading"] for r in subject["readings"]],
        "accepted_readings": list(subject["accepted_readings"]),
        "primary_reading": subject.get("primary_reading"),
        "parts_of_speech": pos,
        "accepted_meanings": subject["accepted_meanings"],
        "rejected_meanings": subject["rejected_meanings"],
        "whitelist": subject["whitelist"],
        "blacklist": subject["blacklist"],
        "class": "fallback",
        "reasons": [],
        "candidates": [],
    }

    if obj == "radical":
        base_result["class"] = "fallback"
        base_result["reasons"] = ["radical_manual_name"]
        return base_result

    if obj == "kanji":
        base_result["class"] = "fallback"
        base_result["reasons"] = ["kanji_manual_formulation"]
        return base_result

    if obj not in ("vocabulary", "kana_vocabulary") or not characters:
        base_result["class"] = "fallback"
        base_result["reasons"] = ["no_candidate"]
        return base_result

    expression = nfc(characters)
    readings = subject_reading_candidates(subject)
    if not readings:
        readings = [expression]

    direct: list[dict[str, Any]] = []
    redirects_found: list[dict[str, Any]] = []
    redirect_failures: list[dict[str, Any]] = []
    for reading in readings:
        norm_reading = normalize_reading(reading)
        rows = store.rows_by_key(expression, norm_reading)
        _lookup_positive(
            store,
            rows,
            additions=direct,
            redirect_failures=redirect_failures,
            subject_pos=pos,
            reading=reading,
            match_type="direct",
            reasons=["direct_pair"],
            expected_reading_norms={normalize_reading(reading)},
        )
        # redirect candidates are stored separately in direct list with type redirect
    redirect_candidates = [c for c in direct if c["match_type"] == "redirect"]
    positive_direct = [c for c in direct if c["match_type"] == "direct"]

    if positive_direct:
        merged = _dedupe_candidates(positive_direct + redirect_candidates)
        merged = _sort_candidates(merged)
        base_result["candidates"] = merged
        reasons = ["direct_pair"]
        distinct_sequences = sorted({c["sequence"] for c in positive_direct})
        pos_rejected = any(c["pos_match"] is False for c in positive_direct)
        if len(distinct_sequences) > 1:
            reasons.append("multiple_sequences")
        if pos_rejected:
            reasons.append("pos_mismatch")
        if redirect_candidates:
            reasons.append("redirect_resolved")
        if len(distinct_sequences) == 1 and not pos_rejected and not redirect_candidates:
            base_result["class"] = "exact"
            reasons.append("direct_unique")
        else:
            base_result["class"] = "review"
        base_result["reasons"] = list(dict.fromkeys(reasons))
        if redirect_failures:
            base_result["redirect_failures"] = redirect_failures
        return base_result

    if redirect_candidates:
        merged = _sort_candidates(_dedupe_candidates(redirect_candidates))
        base_result["candidates"] = merged
        base_result["class"] = "review"
        reasons = ["redirect_resolved"]
        if len({c["sequence"] for c in merged}) > 1:
            reasons.append("multiple_sequences")
        if any(c["pos_match"] is False for c in merged):
            reasons.append("pos_mismatch")
        if redirect_failures:
            reasons.append("redirect_unresolved")
            base_result["redirect_failures"] = redirect_failures
        base_result["reasons"] = list(dict.fromkeys(reasons))
        return base_result

    # --- Controlled form transformations (T2.2 §5.2 step 4) ----------------
    transformed: list[dict[str, Any]] = []
    transform_reasons: list[str] = []

    edge_expr = strip_edge_markers(expression)
    edge_readings: list[tuple[str, bool]] = []
    for reading in readings:
        stripped = strip_edge_markers(reading)
        edge_readings.append((stripped, stripped != reading))
    edge_changed = edge_expr != expression or any(ch for _, ch in edge_readings)
    if edge_changed:
        exp_keys = [edge_expr]
        for reading, _changed in edge_readings:
            norm_r = normalize_reading(reading)
            _lookup_positive(
                store,
                store.rows_by_key(exp_keys[0], norm_r),
                additions=transformed,
                redirect_failures=redirect_failures,
                subject_pos=pos,
                reading=reading,
                match_type="edge_marker",
                reasons=["edge_marker_stripped"],
                expected_reading_norms={norm_r},
                flags=["form_variant"],
            )
        if transformed:
            transform_reasons.append("edge_marker_stripped")

    if not transformed and expression.endswith("する") and any(
        p in _SURU_POS for p in pos
    ):
        base_expr = expression[:-2]
        base_readings = []
        for reading in readings:
            norm = normalize_reading(reading)
            if norm.endswith("する"):
                base_readings.append(reading[:-2] if reading.endswith("する") else norm[:-2])
        if not base_readings:
            base_readings = [strip_edge_markers(base_expr)]
        for base_reading in base_readings:
            rows = store.rows_by_key(base_expr, normalize_reading(base_reading))
            before = len(transformed)
            _lookup_positive(
                store,
                rows,
                additions=transformed,
                redirect_failures=redirect_failures,
                subject_pos=pos,
                reading=base_reading,
                match_type="suru_base",
                reasons=["suru_base"],
                expected_reading_norms={normalize_reading(base_reading)},
                flags=[],
            )
            if len(transformed) > before:
                for cand in transformed[before:]:
                    if not any(code in _SURU_JMdict for code in cand["pos"]):
                        cand["flags"].append("suru_pos_not_confirmed")
                break
        if transformed:
            transform_reasons.append("suru_base")
            if any("suru_pos_not_confirmed" in c["flags"] for c in transformed):
                transform_reasons.append("suru_pos_not_confirmed")

    if transformed:
        merged = _dedupe_candidates(transformed)
        merged = _sort_candidates(merged)
        base_result["candidates"] = merged
        base_result["class"] = "review"
        reasons = list(dict.fromkeys(transform_reasons))
        if len({c["sequence"] for c in merged}) > 1:
            reasons.append("multiple_sequences")
        if any(c["pos_match"] is False for c in merged):
            reasons.append("pos_mismatch")
        if redirect_failures:
            reasons.append("redirect_unresolved")
            base_result["redirect_failures"] = redirect_failures
        base_result["reasons"] = list(dict.fromkeys(reasons))
        return base_result

    # --- Weak fallbacks: spelling-only / reading-only -----------------------
    weak: list[dict[str, Any]] = []
    weak_reasons: list[str] = []

    if obj == "kana_vocabulary":
        kana_readings: list[str] = []
        for reading in [expression] + list(subject["accepted_readings"]):
            norm = normalize_reading(reading)
            if norm and norm not in kana_readings:
                kana_readings.append(norm)
        for norm in kana_readings:
            rows = [
                r
                for r in store.rows_by_reading(norm, limit=15)
                if r["sequence"] > 0 and r["kind"] == "glossary"
            ]
            for row in rows:
                flags = []
                if row["expression"] != expression:
                    flags.append("kana_alternate_form")
                weak.append(
                    _candidate_from_row(
                        store,
                        row,
                        subject_pos=pos,
                        match_type="reading_only",
                        matched_subject_reading=expression,
                        reasons=["reading_only", "kana_reading_fallback"],
                        flags=flags,
                    )
                )
        if weak:
            weak_reasons.extend(["reading_only", "kana_reading_fallback"])
            if any("kana_alternate_form" in c["flags"] for c in weak):
                weak_reasons.append("kana_alternate_form")
    else:
        # Spelling-only lookup may land on a positive row or on a redirect row
        # (e.g. 成程 has an empty dictionary reading and a redirect).
        expected_subject_readings = {normalize_reading(r) for r in readings if r}
        spelling_rows = store.rows_by_expression(expression, limit=15)
        for row in spelling_rows:
            if row["sequence"] > 0 and row["kind"] == "glossary":
                weak.append(
                    _candidate_from_row(
                        store,
                        row,
                        subject_pos=pos,
                        match_type="spelling_only",
                        matched_subject_reading=None,
                        reasons=["spelling_only"],
                        flags=["reading_mismatch"],
                    )
                )
            elif row["sequence"] < 0:
                _lookup_positive(
                    store,
                    [row],
                    additions=weak,
                    redirect_failures=redirect_failures,
                    subject_pos=pos,
                    reading=expression,
                    match_type="spelling_only",
                    reasons=["spelling_only"],
                    expected_reading_norms=expected_subject_readings,
                    flags=["form_variant"],
                )
        if weak:
            weak_reasons.append("spelling_only")
            if any(c["match_type"] == "redirect" for c in weak):
                weak_reasons.append("redirect_resolved")
        else:
            # Reading-only hits for ordinary vocabulary are weak homophone
            # evidence only: keep them in ``weak_candidates`` and let the
            # subject go to fallback (independent formulation / manual lookup).
            weak_candidates: list[dict[str, Any]] = []
            seen_seqs: set[int] = set()
            for reading in readings:
                norm = normalize_reading(reading)
                rows = [
                    r
                    for r in store.rows_by_reading(norm, limit=15)
                    if r["sequence"] > 0 and r["kind"] == "glossary"
                ]
                for row in rows:
                    if row["sequence"] in seen_seqs:
                        continue
                    seen_seqs.add(row["sequence"])
                    weak_candidates.append(
                        _candidate_from_row(
                            store,
                            row,
                            subject_pos=pos,
                            match_type="reading_only",
                            matched_subject_reading=reading,
                            reasons=["reading_only"],
                            flags=["reading_mismatch"],
                        )
                    )
            base_result["class"] = "fallback"
            reasons = ["reading_only"] if weak_candidates else ["no_candidate"]
            if redirect_failures:
                reasons.append("redirect_unresolved")
                base_result["redirect_failures"] = redirect_failures
            base_result["reasons"] = list(dict.fromkeys(reasons))
            if weak_candidates:
                base_result["weak_candidates"] = _sort_candidates(
                    _dedupe_candidates(weak_candidates)
                )
            return base_result

    if weak:
        merged = _sort_candidates(_dedupe_candidates(weak))
        base_result["candidates"] = merged
        base_result["class"] = "review"
        reasons = list(dict.fromkeys(weak_reasons))
        if len({c["sequence"] for c in merged}) > 1:
            reasons.append("multiple_sequences")
        if any(c["pos_match"] is False for c in merged):
            reasons.append("pos_mismatch")
        if redirect_failures:
            reasons.append("redirect_unresolved")
            base_result["redirect_failures"] = redirect_failures
        base_result["reasons"] = list(dict.fromkeys(reasons))
        return base_result

    base_result["class"] = "fallback"
    reasons = ["no_candidate"]
    if redirect_failures:
        reasons.append("redirect_unresolved")
        base_result["redirect_failures"] = redirect_failures
    base_result["reasons"] = reasons
    return base_result


def iter_subjects(path: str | Path) -> Iterable[dict[str, Any]]:
    """Read normalized or raw JSONL subjects."""
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                yield json.loads(line)


def match_subjects_file(
    store: KolobokStore, subjects_path: str | Path
) -> list[dict[str, Any]]:
    return [match_subject(store, record) for record in iter_subjects(subjects_path)]
