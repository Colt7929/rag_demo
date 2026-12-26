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
    """NFKC normalize, unify Unicode dashes, and strip all whitespace."""
    norm = unicodedata.normalize("NFKC", text or "")
    norm = norm.translate({ord("–"): "-", ord("—"): "-", ord("−"): "-", ord("－"): "-"})
    return re.sub(r"\s+", "", norm).lower()


_ELLIPSIS_SPLIT_RE = re.compile(r"\.{3,}|…+")


def _match_single_span(q: str, s: str) -> float:
    if not q or not s:
        return 0.0
    if q in s:
        return 1.0
    q_len = len(q)
    if len(s) <= q_len:
        return difflib.SequenceMatcher(None, q, s).ratio()
    best = 0.0
    limit = len(s) - q_len + 1
    for i in range(limit):
        window = s[i : i + q_len]
        ratio = difflib.SequenceMatcher(None, q, window).ratio()
        if ratio > best:
            best = ratio
            if best >= 0.999:
                break
    return best


def quote_overlap_score(quoted_span: str, source_text: str) -> float:
    """Return 1.0 for normalized substring match, ordered ellipsis check, else window ratio."""
    s = normalize_for_match(source_text)
    if not s:
        return 0.0
    if _ELLIPSIS_SPLIT_RE.search(quoted_span or ""):
        parts = [normalize_for_match(p) for p in _ELLIPSIS_SPLIT_RE.split(quoted_span or "")]
        parts = [p for p in parts if len(p) >= 4]
        if len(parts) >= 2:
            cursor = 0
            scores: list[float] = []
            for p in parts:
                idx = s.find(p, cursor)
                if idx != -1:
                    scores.append(1.0)
                    cursor = idx + len(p)
                else:
                    scores.append(_match_single_span(p, s[cursor:]))
            return min(scores)
    return _match_single_span(normalize_for_match(quoted_span), s)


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
    min_quote_len: int = 2,
) -> tuple[bool, list[str], dict[str, bool]]:
    """Verify aliases and require a continuous normalized excerpt from the source."""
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
        if a not in inline_aliases:
            issues.append(f"别名 [{a}] 仅在摘录列表中，正文未引用")
            alias_ok[a] = False
        elif norm_quote not in normalize_for_match(source):
            issues.append(f"别名 [{a}] 的摘录不是原文连续片段")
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


VERDICT_ZH_LABELS: dict[str, str] = {
    "SUPPORTED": "证据支持",
    "REFUTED": "证据反驳",
    "CONFLICTING": "多文档冲突",
    "INSUFFICIENT": "证据不足",
}
CONFLICT_TYPE_ZH_LABELS: dict[str, str] = {
    "temporal_version": "版本时效差异",
    "numeric_scope": "数值/口径差异",
    "factual_opposite": "事实相反",
}
CHITCHAT_SUGGESTIONS: tuple[str, ...] = (
    "对比当前知识库中不同版本文档的核心规定差异",
    "总结当前知识库文档中最关键的数值与期限要求",
    "核查一段声明是否与知识库原文完全一致",
)
EMPTY_SCOPE_SUGGESTIONS: tuple[str, ...] = (
    "切换到「全部文档」范围重新核查该问题",
    "查看当前项目下已就绪的文档列表",
    "上传文本型 PDF/Markdown 文档到当前项目后重试",
)
_REVISED_PREFIX_RE = re.compile(r"^#*\s*核查结论（定向修订）[：:]\s*")


def _turn_field(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def build_conversation_history(
    turns: list[Any],
    *,
    max_turns: int = 3,
    max_input_chars: int = 150,
    max_total_chars: int = 800,
) -> Optional[str]:
    """Summarize last <=3 completed non-CHITCHAT turns as structured verified claims."""
    eligible = [
        t
        for t in (turns or [])
        if _turn_field(t, "status") == "COMPLETED"
        and _turn_field(t, "routed_intent") != "CHITCHAT"
    ]
    if max_turns <= 0 or max_total_chars <= 0:
        return None
    recent = eligible[-max_turns:]
    if not recent:
        return None
    blocks: list[str] = []
    for idx, t in enumerate(recent, start=1):
        t_idx = _turn_field(t, "turn_index") or idx
        q = re.sub(r"\s+", " ", str(_turn_field(t, "user_input", "") or "")).strip()
        q = q[:max_input_chars]
        lines = [f"第{t_idx}轮提问：{q}"]
        for v in _turn_field(t, "verdicts") or []:
            v_text = re.sub(r"\s+", " ", str(_turn_field(v, "item_text", "") or "")).strip()
            v_code = str(_turn_field(v, "verdict", "") or "")
            v_label = VERDICT_ZH_LABELS.get(v_code, "文档未提及")
            if v_text:
                lines.append(f"- {v_text}（{v_label}）")
        blocks.append("\n".join(lines))
    kept: list[str] = []
    used = 0
    for blk in reversed(blocks):
        sep = 2 if kept else 0
        if used + sep + len(blk) <= max_total_chars:
            kept.append(blk)
            used += sep + len(blk)
        else:
            break
    if kept:
        kept.reverse()
        return "\n\n".join(kept).strip() or None
    newest = blocks[-1]
    if max_total_chars == 1:
        return "…"
    return newest[: max_total_chars - 1].rstrip() + "…"


def format_verdicts_for_prompt(verdicts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Strip internal item_id and English enums before synthesizer/auditor rendering."""
    out: list[dict[str, Any]] = []
    for idx, v in enumerate(verdicts or [], start=1):
        v_code = str(v.get("verdict", "") or "")
        ct_code = str(v.get("conflict_type") or "")
        out.append(
            {
                "label": f"子项 {idx}",
                "item_text": str(v.get("item_text", "") or ""),
                "verdict_label": "核查未完成" if v.get("execution_error") else VERDICT_ZH_LABELS.get(v_code, "证据不足"),
                "conflict_type_label": CONFLICT_TYPE_ZH_LABELS.get(ct_code, ""),
                "conflict_point": str(v.get("conflict_point") or ""),
                "rationale": str(v.get("rationale") or ""),
            }
        )
    return out


def sanitize_answer_markdown(text: str) -> str:
    """Strip only the fixed revised-report leading header prefix."""
    if not text:
        return ""
    return _REVISED_PREFIX_RE.sub("", text.lstrip(), count=1).strip()


def sanitize_suggested_questions(raw: list[str], *, max_items: int = 3) -> list[str]:
    """Trim, drop blanks, deduplicate preserving order, and cap to max_items."""
    out: list[str] = []
    seen: set[str] = set()
    for item in raw or []:
        cleaned = re.sub(r"\s+", " ", str(item or "")).strip()
        if not cleaned or cleaned in seen:
            continue
        seen.add(cleaned)
        out.append(cleaned)
        if len(out) >= max_items:
            break
    return out
