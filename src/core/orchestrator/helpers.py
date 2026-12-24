"""Deterministic helpers for routing, CRAG coverage, hard audit, and citations."""

from __future__ import annotations

import difflib
import re
import unicodedata
from typing import Any, Optional

from src.core.orchestrator.schemas import ReferencedQuote
from src.core.retrieval.store import tokenize_zh

_CHITCHAT_RE = re.compile(
    r"^(你好|您好|嗨|哈喽|早上好|下午好|晚上好|谢谢|感谢|多谢|再见|拜拜|在吗|你是谁|你能做什么|hi|hello|hey|thanks|bye)[！!。,.，~～？?\s]*$",
    re.IGNORECASE,
)
_ALIAS_REF_RE = re.compile(r"\[E(\d+)\]")
_NUM_RE = re.compile(r"\d+(?:\.\d+)?")
_STOP_TOKENS = {"的", "了", "是", "在", "和", "与", "或", "吗", "呢", "什么", "如何", "是否", "多少", "哪些"}


def rule_route_intent(user_input: str) -> Optional[str]:
    """Fast-path rule router for pure greetings/thanks/meta chitchat."""
    text = user_input.strip()
    if len(text) <= 24 and _CHITCHAT_RE.match(text):
        return "CHITCHAT"
    return None


def aggregate_overall_verdict(verdicts: list[str]) -> str:
    """Deterministic priority rule from design-01 §6.3."""
    if not verdicts:
        return "INSUFFICIENT"
    s = set(verdicts)
    if "CONFLICTING" in s:
        return "CONFLICTING"
    if "REFUTED" in s:
        return "REFUTED"
    if s == {"SUPPORTED"}:
        return "SUPPORTED"
    if s == {"INSUFFICIENT"}:
        return "INSUFFICIENT"
    return "PARTIALLY_SUPPORTED"


def normalize_for_match(text: str) -> str:
    """NFKC full/half-width normalize and strip all whitespace."""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text or "")).lower()


def quote_overlap_score(quoted_span: str, source_text: str) -> float:
    """Return 1.0 for normalized substring match, else best contiguous window ratio."""
    q = normalize_for_match(quoted_span)
    s = normalize_for_match(source_text)
    if not q or not s:
        return 0.0
    if q in s:
        return 1.0
    q_len = len(q)
    if len(s) <= q_len:
        return difflib.SequenceMatcher(None, q, s).ratio()
    best = 0.0
    # Slide window of length q_len across source to reject scattered-char false positives.
    limit = len(s) - q_len + 1
    for i in range(limit):
        window = s[i : i + q_len]
        ratio = difflib.SequenceMatcher(None, q, window).ratio()
        if ratio > best:
            best = ratio
            if best >= 0.999:
                break
    return best


def _numbers_consistent(quoted_span: str, source_text: str) -> bool:
    """Ensure every numeric token in quoted_span actually occurs in source_text."""
    q_nums = _NUM_RE.findall(normalize_for_match(quoted_span))
    if not q_nums:
        return True
    s_nums = set(_NUM_RE.findall(normalize_for_match(source_text)))
    return all(num in s_nums for num in q_nums)


def entity_coverage_ratio(query: str, contents: list[str]) -> float:
    """Compute fraction of query key tokens present in the top-3 candidate texts."""
    q_toks = [t for t in tokenize_zh(query) if t not in _STOP_TOKENS and len(t) >= 2]
    if not q_toks:
        return 1.0
    unique_q = list(dict.fromkeys(q_toks))
    joined = " ".join(c.lower() for c in contents)
    hit = sum(1 for t in unique_q if t in joined)
    return hit / len(unique_q)


def normalize_alias(alias: str) -> str:
    cleaned = alias.strip().strip("[]").upper()
    return cleaned if cleaned.startswith("E") else f"E{cleaned}"


def hard_audit_quotes(
    answer_markdown: str,
    referenced_quotes: list[ReferencedQuote],
    alias_map: dict[str, dict[str, Any]],
    *,
    min_overlap: float = 0.85,
    min_quote_len: int = 2,
) -> tuple[bool, list[str], dict[str, bool]]:
    """Verify inline aliases exist and referenced quotes match PG ground truth."""
    issues: list[str] = []
    alias_ok: dict[str, bool] = {}

    inline_aliases = [f"E{m.group(1)}" for m in _ALIAS_REF_RE.finditer(answer_markdown or "")]
    quoted_aliases: set[str] = set()
    for a in dict.fromkeys(inline_aliases):
        if a not in alias_map:
            issues.append(f"引用了不存在的证据别名 [{a}]")
            alias_ok[a] = False
        else:
            alias_ok.setdefault(a, True)

    for rq in referenced_quotes:
        a = normalize_alias(rq.alias)
        quoted_aliases.add(a)
        if a not in alias_map:
            issues.append(f"referenced_quotes 含不存在的别名 [{a}]")
            alias_ok[a] = False
            continue
        source = alias_map[a]["content"]
        norm_quote = normalize_for_match(rq.quoted_span)
        if len(norm_quote) < min_quote_len:
            issues.append(f"别名 [{a}] 的摘录过短（有效字符数 < {min_quote_len}），不足以支撑引用核验")
            alias_ok[a] = False
            continue
        score = quote_overlap_score(rq.quoted_span, source)
        if score < min_overlap:
            issues.append(f"别名 [{a}] 的摘录与原文重合度仅 {score:.2f} (< {min_overlap:.2f})")
            alias_ok[a] = False
        elif not _numbers_consistent(rq.quoted_span, source):
            issues.append(f"别名 [{a}] 的摘录包含原文中不存在的数字，疑似篡改")
            alias_ok[a] = False
        else:
            alias_ok[a] = alias_ok.get(a, True)

    for a in dict.fromkeys(inline_aliases):
        if a in alias_map and a not in quoted_aliases:
            issues.append(f"正文引用了 [{a}] 但 referenced_quotes 未提供对应原文摘录")
            alias_ok[a] = False

    return len(issues) == 0, issues, alias_ok


def canonicalize_citations(
    answer_markdown: str,
    alias_map: dict[str, dict[str, Any]],
    alias_ok: dict[str, bool],
) -> tuple[str, list[dict[str, Any]], dict[str, int]]:
    """Replace [E\\d+] with [[cite:n]] by first appearance and build snapshot list."""
    assigned: dict[str, int] = {}
    citations: list[dict[str, Any]] = []
    ev_to_cite: dict[str, int] = {}

    def _replace(match: re.Match[str]) -> str:
        alias = f"E{match.group(1)}"
        if alias not in alias_map:
            return f"[[cite:invalid:{alias}]]"
        if alias not in assigned:
            idx = len(citations) + 1
            assigned[alias] = idx
            meta = alias_map[alias]
            ev_to_cite[meta["ev_id"]] = idx
            citations.append(
                {
                    "cite_index": idx,
                    "ev_id": meta["ev_id"],
                    "doc_id": meta["doc_id"],
                    "doc_name": meta["doc_name"],
                    "doc_version": meta.get("doc_version"),
                    "effective_date": meta.get("effective_date"),
                    "section_title": meta.get("section_title"),
                    "page_no": meta.get("page_no"),
                    "excerpt": meta["content"],
                    "hard_audit_passed": bool(alias_ok.get(alias, True)),
                    "doc_deleted": False,
                }
            )
        return f"[[cite:{assigned[alias]}]]"

    final_answer = _ALIAS_REF_RE.sub(_replace, answer_markdown or "")
    return final_answer, citations, ev_to_cite
