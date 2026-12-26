"""Structural safeguards for verifier decisions, separate from semantic judgment."""

from __future__ import annotations

from typing import Any

from src.core.orchestrator.helpers import normalize_alias
from src.core.orchestrator.schemas import VerifierOutput


def _sufficient_sources(verdict: str, item_type: str, rows: list[dict]) -> bool:
    evidence = [r for r in rows if r["applicability"] == "applicable" and r["stance"] != "NEUTRAL"]
    positions = {r["stance"] for r in evidence}
    if verdict == "CONFLICTING":
        return len({r["doc_id"] for r in evidence}) >= 2 and (
            item_type == "question" or positions == {"SUPPORTS", "REFUTES"}
        )
    if verdict == "INSUFFICIENT":
        return True
    return positions == ({"SUPPORTS"} if verdict == "SUPPORTED" else {"REFUTES"})


def decision_error(
    result: VerifierOutput, item_type: str, aliases: dict[str, dict[str, Any]],
) -> str | None:
    """Return a traceable failure reason. Never infer facts from source counts."""
    seen = set()
    rows = []
    for stance in result.doc_stances:
        alias = normalize_alias(stance.alias)
        if alias not in aliases:
            return "unknown_alias"
        if alias in seen:
            return "duplicate_alias"
        seen.add(alias)
        if stance.applicability != "applicable" and stance.stance != "NEUTRAL":
            return "inapplicable_stance"
        rows.append({**stance.model_dump(), "doc_id": aliases[alias]["doc_id"]})
    if result.verdict == "CONFLICTING":
        if not result.conflict_type or not (result.conflict_point or "").strip():
            return "missing_conflict_detail"
    elif result.conflict_type or result.conflict_point:
        return "unexpected_conflict_detail"
    if not _sufficient_sources(result.verdict, item_type, rows):
        return "missing_or_inconsistent_sources"
    return None


def citation_issues(verdicts: list[dict], cited_ids: set[str]) -> list[str]:
    """Check each decision against valid inline citations, not detached quote lists."""
    issues = []
    for v in verdicts:
        cited = [s for s in v["doc_stances"] if s["ev_id"] in cited_ids]
        if not _sufficient_sources(v["verdict"], v["item_type"], cited):
            issues.append(f"子项 {v['seq_no']} 缺少对应立场的有效正文引用，冲突需引双方。")
    return issues
