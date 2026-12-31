"""Conservative synonym merge rules (report §9.2).

Pure functions, no network and no storage.

* ``before`` — the user's current synonyms, kept verbatim and in order;
* ``desired`` — the project's answers in preference order;
* ``added`` — desired strings missing from ``before`` under the comparison
  key (NFC, trimmed, collapsed whitespace, casefold);
* ``target`` — ``before`` followed by ``added``, capped by ``limit`` when
  given (user values always win).

``ё``/``е`` are **not** folded by default: the Answer Checker semantics
(Q05) must be confirmed by the live PoC first.  Switch ``fold_yo=True``
only after that confirmation.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass, field
from typing import Iterable, Sequence


def normalize_key(value: str, *, casefold: bool = True, fold_yo: bool = False) -> str:
    """Comparison key: NFC, trim, collapse whitespace, optional casefold/ё→е."""
    text = unicodedata.normalize("NFC", value or "")
    text = " ".join(text.split())
    if fold_yo:
        text = text.replace("ё", "е").replace("Ё", "Е")
    return text.casefold() if casefold else text


@dataclass
class MergePlan:
    before: list[str]
    desired: list[str]
    added: list[str] = field(default_factory=list)
    target: list[str] = field(default_factory=list)
    skipped_existing: list[str] = field(default_factory=list)
    skipped_duplicate: list[str] = field(default_factory=list)
    skipped_invalid: list[str] = field(default_factory=list)
    overflow: list[str] = field(default_factory=list)
    limit: int | None = None

    @property
    def changed(self) -> bool:
        return bool(self.added)

    def as_dict(self) -> dict:
        return {
            "before": list(self.before),
            "desired": list(self.desired),
            "added": list(self.added),
            "target": list(self.target),
            "skipped_existing": list(self.skipped_existing),
            "skipped_duplicate": list(self.skipped_duplicate),
            "skipped_invalid": list(self.skipped_invalid),
            "overflow": list(self.overflow),
            "limit": self.limit,
        }


def merge_synonyms(
    before: Sequence[str],
    desired: Sequence[str],
    *,
    limit: int | None = None,
    casefold: bool = True,
    fold_yo: bool = False,
) -> MergePlan:
    """Compute ``target = before + added`` without touching existing values."""
    before_list = list(before or [])
    desired_list = list(desired or [])
    before_keys = {normalize_key(x, casefold=casefold, fold_yo=fold_yo) for x in before_list}

    plan = MergePlan(before=before_list, desired=desired_list, limit=limit)
    added_keys: set[str] = set()
    for value in desired_list:
        key = normalize_key(value, casefold=casefold, fold_yo=fold_yo)
        if not key:
            plan.skipped_invalid.append(value)
            continue
        if key in before_keys:
            plan.skipped_existing.append(value)
            continue
        if key in added_keys:
            plan.skipped_duplicate.append(value)
            continue
        if limit is not None and len(before_list) + len(plan.added) >= limit:
            plan.overflow.append(value)
            continue
        plan.added.append(value)
        added_keys.add(key)

    plan.target = before_list + plan.added
    return plan


def unique_synonyms(
    values: Iterable[str], *, casefold: bool = True, fold_yo: bool = False
) -> list[str]:
    """Deduplicate a desired list (for POST/replace targets), keeping first spelling."""
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        key = normalize_key(value, casefold=casefold, fold_yo=fold_yo)
        if not key or key in seen:
            continue
        seen.add(key)
        result.append(value)
    return result
