"""Select from the existing rerank pool. A target hit is a retrieval hint only."""

from __future__ import annotations

import re
from dataclasses import replace

from src.core.retrieval.retriever import RetrievalResult, RetrievedCandidate, apply_per_doc_quota


def _literal(label: str) -> re.Pattern[str]:
    # Do not count V10 or V1.2 as V1. Chinese suffixes such as “版” are allowed.
    left = r"(?<![a-z0-9])" if label[0].isascii() and label[0].isalnum() else ""
    right = r"(?![a-z0-9]|\.\d)" if label[-1].isascii() and label[-1].isalnum() else ""
    return re.compile(left + re.escape(label) + right, re.IGNORECASE)


def comparison_targets(query: str, labels: list[str]) -> list[str]:
    """Enable targeted retrieval only for two distinct, explicit labels."""
    pair = [label.strip() for label in labels]
    if len(pair) != 2 or any(not t or len(t) > 32 for t in pair):
        return []
    if any(not _literal(t).search(query) for t in pair):
        return []
    if any(_literal(pair[i]).search(pair[1 - i]) for i in (0, 1)):
        return []
    return pair


def targeted_query(query: str, targets: list[str], missing: list[str]) -> str:
    """Prefer missing labels, retaining the common subject and predicate."""
    for t in targets:
        query = _literal(t).sub(" ", query)
    return " ".join([*missing, *query.split()])


def _matches(c: RetrievedCandidate, target: str) -> bool:
    return any(_literal(target).search(s) for s in (c.doc_version, c.section_title, c.content) if s)


def select_evidence(
    result: RetrievalResult, targets: list[str], *, top_k: int = 5, quota: int | None = 3,
    low_conf: float = 0.0, prior_hits: set[str] | None = None,
) -> tuple[RetrievalResult, dict]:
    """Reserve a hit for each target before filling by rank, without changing scores."""
    pool = [replace(c, filtered_reason=None) for c in (result.trace_candidates or result.candidates)]
    seen = set()
    unique = []
    for c in pool:
        key = (c.doc_id, c.section_title, " ".join(c.content.split()))
        if key in seen:
            c.filtered_reason = "duplicate"
        else:
            seen.add(key)
            unique.append(c)

    # A weak keyword mention cannot close a gap. Retain hits qualified under a
    # previous round's own query without comparing scores from different queries.
    def eligible(c: RetrievedCandidate, t: str) -> bool:
        return (c.rerank_score >= low_conf or c.ev_id in (prior_hits or ())) and _matches(c, t)

    reserved = []
    for t in targets:
        if not any(eligible(c, t) for c in reserved):
            hit = next((c for c in unique if eligible(c, t)), None)
            if hit:
                reserved.append(hit)
    priority = reserved + [c for c in unique if c not in reserved]
    # Within one document a hard cap of three discards two usable slots.
    limit = None if result.available_doc_count == 1 else quota
    chosen, _ = apply_per_doc_quota(priority, top_k=top_k, per_doc_quota=limit)
    selected = [c for c in unique if c in chosen]
    info = {
        "targets": targets,
        "missing_targets": [t for t in targets if not any(eligible(c, t) for c in selected)],
        "target_hit_ids": [c.ev_id for c in selected if any(eligible(c, t) for t in targets)],
        "duplicate_count": len(pool) - len(unique),
        "selected_ev_ids": [c.ev_id for c in selected],
    }
    return replace(
        result, candidates=selected, trace_candidates=pool,
        top_score=selected[0].rerank_score if selected else 0.0,
    ), info
