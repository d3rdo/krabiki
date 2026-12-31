"""Stratified audit sampling (50 cards) and acceptance rule (<= 7%)."""

from __future__ import annotations

import random
from collections import Counter, defaultdict
from typing import Any, Iterable, Mapping, Sequence

MAX_UNACCEPTABLE_RATE = 0.07
DEFAULT_AUDIT_SIZE = 50


def level_band(level: Any) -> str:
    try:
        n = int(level)
    except (TypeError, ValueError):
        return "unknown"
    if n < 1 or n > 60:
        return "unknown"
    lo = ((n - 1) // 10) * 10 + 1
    hi = min(lo + 9, 60)
    return f"{lo}-{hi}"


def _record_class(record: Mapping[str, Any]) -> str:
    cls = record.get("class") or record.get("shortlist_class")
    if cls:
        return str(cls)
    reasons = [str(x) for x in (record.get("review_reasons") or [])]
    for candidate in ("exact", "review", "fallback"):
        if candidate in reasons:
            return candidate
    return "other"


def _allocation(sizes: Mapping[str, int], quota: int) -> dict[str, int]:
    """Proportional integer allocation with largest remainder, capped by sizes."""
    if not sizes or quota <= 0:
        return {k: 0 for k in sizes}
    total = sum(sizes.values())
    if quota >= total:
        return dict(sizes)
    raw = {k: quota * sizes[k] / total for k in sizes}
    alloc = {k: min(sizes[k], int(raw[k])) for k in sizes}
    remaining = quota - sum(alloc.values())
    # largest remainder order, deterministic by key
    order = sorted(sizes, key=lambda k: (-(raw[k] - int(raw[k])), k))
    while remaining > 0:
        progressed = False
        for key in order:
            if remaining <= 0:
                break
            if alloc[key] < sizes[key]:
                alloc[key] += 1
                remaining -= 1
                progressed = True
        if not progressed:
            break
    return alloc


def stratified_audit_sample(
    records: Sequence[Mapping[str, Any]],
    *,
    n: int = DEFAULT_AUDIT_SIZE,
    seed: str = "1.0.0",
) -> list[dict[str, Any]]:
    """Deterministic stratified audit sample.

    Strategy: allocate proportionally by subject type (all non-empty types get
    at least one card), then within each type by shortlist class, then by
    level band (1-10 ... 51-60).  Sampling within a stratum is deterministic
    for the given seed and sorted subject_id order.
    """
    rows = sorted((dict(r) for r in records), key=lambda r: int(r["subject_id"]))
    if not rows:
        return []
    target = min(int(n), len(rows))
    rng = random.Random(str(seed))
    # Pre-shuffle per smallest stratum deterministically.
    buckets: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for rec in rows:
        key = (
            str(rec.get("subject_type") or rec.get("object") or "unknown"),
            _record_class(rec),
            level_band(rec.get("level")),
        )
        buckets[key].append(rec)
    for bucket in buckets.values():
        rng.shuffle(bucket)

    # Type-level allocation with at least 1 per non-empty type.
    type_sizes: Counter[str] = Counter()
    for rec in rows:
        type_sizes[str(rec.get("subject_type") or rec.get("object") or "unknown")] += 1
    types = sorted(type_sizes)
    type_alloc = _allocation(type_sizes, target)
    if target >= len(types):
        for t in types:
            if type_alloc.get(t, 0) == 0 and type_sizes[t] > 0:
                # take one from the largest type quota
                donor = max(types, key=lambda k: (type_alloc.get(k, 0), type_sizes[k]))
                if type_alloc.get(donor, 0) > 0:
                    type_alloc[donor] -= 1
                    type_alloc[t] = 1
    # Rebalance to exactly target.
    while sum(type_alloc.values()) < target:
        donor = max(
            (t for t in types if type_alloc.get(t, 0) < type_sizes[t]),
            key=lambda t: (type_sizes[t] - type_alloc.get(t, 0), t),
            default=None,
        )
        if donor is None:
            break
        type_alloc[donor] += 1
    while sum(type_alloc.values()) > target:
        donor = max(
            (t for t in types if type_alloc.get(t, 0) > 0),
            key=lambda t: (type_alloc[t], t),
            default=None,
        )
        if donor is None:
            break
        type_alloc[donor] -= 1

    chosen: list[dict[str, Any]] = []
    for t in types:
        q_type = type_alloc.get(t, 0)
        if q_type <= 0:
            continue
        type_rows = [r for r in rows if str(r.get("subject_type") or r.get("object") or "unknown") == t]
        class_sizes: Counter[str] = Counter(_record_class(r) for r in type_rows)
        class_alloc = _allocation(class_sizes, min(q_type, len(type_rows)))
        # ensure exact q_type if capacity allows
        remaining = min(q_type, len(type_rows)) - sum(class_alloc.values())
        classes_sorted = sorted(class_sizes)
        idx = 0
        while remaining > 0 and classes_sorted:
            c = classes_sorted[idx % len(classes_sorted)]
            if class_alloc.get(c, 0) < class_sizes[c]:
                class_alloc[c] += 1
                remaining -= 1
            idx += 1
            if idx > 1000:
                break
        for cls, q_cls in sorted(class_alloc.items()):
            if q_cls <= 0:
                continue
            cls_buckets: dict[str, list[dict[str, Any]]] = {}
            for band in sorted({level_band(r.get("level")) for r in type_rows if _record_class(r) == cls}):
                cls_buckets[band] = buckets[(t, cls, band)]
            band_sizes = {b: len(v) for b, v in cls_buckets.items() if v}
            band_alloc = _allocation(band_sizes, min(q_cls, sum(band_sizes.values())))
            rem = min(q_cls, sum(band_sizes.values())) - sum(band_alloc.values())
            bands_sorted = sorted(band_sizes)
            bi = 0
            while rem > 0 and bands_sorted:
                b = bands_sorted[bi % len(bands_sorted)]
                if band_alloc.get(b, 0) < band_sizes[b]:
                    band_alloc[b] += 1
                    rem -= 1
                bi += 1
                if bi > 1000:
                    break
            for band in sorted(band_alloc):
                count = band_alloc[band]
                if count <= 0:
                    continue
                chosen.extend(cls_buckets[band][:count])

    chosen_ids = {int(r["subject_id"]) for r in chosen}
    # Top up if any stratum ran short (deterministic shuffled remainder).
    if len(chosen) < target:
        remainder = [r for r in rows if int(r["subject_id"]) not in chosen_ids]
        rng.shuffle(remainder)
        for r in remainder:
            if len(chosen) >= target:
                break
            chosen.append(r)
            chosen_ids.add(int(r["subject_id"]))
    chosen.sort(key=lambda r: int(r["subject_id"]))
    return chosen[:target]


def evaluate_audit(
    verdicts: Sequence[Mapping[str, Any]],
    *,
    max_unacceptable_rate: float = MAX_UNACCEPTABLE_RATE,
) -> dict[str, Any]:
    """Compute the audit acceptance rule: unacceptable rate <= 7%."""
    total = len(verdicts)
    counts: Counter[str] = Counter()
    issue_counts: Counter[str] = Counter()
    unacceptable_subjects: list[int] = []
    for row in verdicts:
        verdict = str(row.get("verdict") or "")
        counts[verdict] += 1
        if verdict != "accept":
            sid = row.get("subject_id")
            if isinstance(sid, int):
                unacceptable_subjects.append(sid)
            code = row.get("issue_code") or row.get("reason") or "other"
            issue_counts[str(code)] += 1
    unacceptable = total - counts.get("accept", 0)
    rate = round(unacceptable / total, 4) if total else 0.0
    threshold_ok = bool(total > 0 and (unacceptable / total) <= max_unacceptable_rate + 1e-12)
    # A repeated code (>= 2) is flagged as a potential systematic issue.
    systematic = sorted(code for code, n in issue_counts.items() if n >= 2)
    return {
        "total": total,
        "accept": counts.get("accept", 0),
        "revise": counts.get("revise", 0),
        "reject": counts.get("reject", 0),
        "unacceptable": unacceptable,
        "unacceptable_rate": rate,
        "max_unacceptable_rate": max_unacceptable_rate,
        "threshold_ok": threshold_ok,
        "passed": threshold_ok and not systematic,
        "systematic_codes": systematic,
        "issues_by_code": dict(sorted(issue_counts.items())),
        "unacceptable_subject_ids": sorted(unacceptable_subjects),
    }


__all__ = [
    "DEFAULT_AUDIT_SIZE",
    "MAX_UNACCEPTABLE_RATE",
    "evaluate_audit",
    "level_band",
    "stratified_audit_sample",
]
