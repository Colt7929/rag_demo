"""3-level sentence-boundary chunker guaranteeing exact parent->evidence offsets."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

from src.core.retrieval.parser import ParsedDocument

PARENT_TARGET_CHARS = 700
PARENT_MAX_CHARS = 850
EVIDENCE_TARGET_CHARS = 210
EVIDENCE_MAX_CHARS = 280

_SENT_BOUNDARY_RE = re.compile(
    r"(?:[^。！？；.!?\n]|(?<=\d)\.(?=\d))+[。！？；.!?\"'”’）)]*|\n+"
)
_CLAUSE_BOUNDARY_RE = re.compile(r"[^，,、；;]+[，,、；;]*")


@dataclass(frozen=True)
class ParentChunkData:
    parent_id: str
    section_title: Optional[str]
    page_no: Optional[int]
    chunk_order: int
    content: str
    char_start: int
    char_end: int


@dataclass(frozen=True)
class EvidenceChunkData:
    ev_id: str
    parent_id: str
    rel_start: int
    rel_end: int
    content: str


def _trimmed_span(text: str, start: int, end: int) -> tuple[int, int]:
    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    return start, end


def _split_long_span(text: str, start: int, end: int, max_len: int) -> list[tuple[int, int]]:
    """Split an oversized sentence along clause boundaries, then fixed windows."""
    spans: list[tuple[int, int]] = []
    sub = text[start:end]
    for m in _CLAUSE_BOUNDARY_RE.finditer(sub):
        cs, ce = _trimmed_span(text, start + m.start(), start + m.end())
        if cs >= ce:
            continue
        if ce - cs <= max_len:
            spans.append((cs, ce))
        else:
            pos = cs
            while pos < ce:
                nxt = min(pos + max_len, ce)
                ts, te = _trimmed_span(text, pos, nxt)
                if ts < te:
                    spans.append((ts, te))
                pos = nxt
    return spans


def _sentence_spans(text: str, max_len: int) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    for m in _SENT_BOUNDARY_RE.finditer(text):
        seg = m.group(0)
        if not seg.strip():
            continue
        s, e = _trimmed_span(text, m.start(), m.end())
        if s >= e:
            continue
        if e - s > max_len:
            spans.extend(_split_long_span(text, s, e, max_len))
        else:
            spans.append((s, e))
    return spans


def _group_spans(
    text: str, spans: list[tuple[int, int]], target: int, max_len: int
) -> list[tuple[int, int]]:
    """Greedily pack adjacent sentence spans into chunks of ~target..max_len chars."""
    if not spans:
        return []
    groups: list[tuple[int, int]] = []
    g_start, g_end = spans[0]
    for s, e in spans[1:]:
        combined_len = e - g_start
        if combined_len <= max_len and (g_end - g_start < target or combined_len <= target):
            g_end = e
        else:
            groups.append(_trimmed_span(text, g_start, g_end))
            g_start, g_end = s, e
    groups.append(_trimmed_span(text, g_start, g_end))
    return [(s, e) for s, e in groups if s < e]


def chunk_document(
    doc_seq: int,
    parsed: ParsedDocument,
    *,
    parent_target: int = PARENT_TARGET_CHARS,
    parent_max: int = PARENT_MAX_CHARS,
    evidence_target: int = EVIDENCE_TARGET_CHARS,
    evidence_max: int = EVIDENCE_MAX_CHARS,
) -> tuple[list[ParentChunkData], list[EvidenceChunkData]]:
    """Slice a ParsedDocument into level-2 parents and level-3 sentence-group evidence."""
    parents: list[ParentChunkData] = []
    evidences: list[EvidenceChunkData] = []
    global_cursor = 0
    parent_idx = 0

    for section in parsed.sections:
        sec_text = section.text
        if not sec_text.strip():
            continue
        p_sent_spans = _sentence_spans(sec_text, parent_max)
        p_groups = _group_spans(sec_text, p_sent_spans, parent_target, parent_max)

        for ps, pe in p_groups:
            parent_idx += 1
            p_content = sec_text[ps:pe]
            parent_id = f"D{doc_seq}_P{parent_idx:03d}"
            parents.append(
                ParentChunkData(
                    parent_id=parent_id,
                    section_title=section.section_title,
                    page_no=section.page_no,
                    chunk_order=parent_idx - 1,
                    content=p_content,
                    char_start=global_cursor + ps,
                    char_end=global_cursor + pe,
                )
            )
            e_sent_spans = _sentence_spans(p_content, evidence_max)
            e_groups = _group_spans(p_content, e_sent_spans, evidence_target, evidence_max)
            for s_idx, (rs, re_) in enumerate(e_groups, start=1):
                ev_id = f"D{doc_seq}_P{parent_idx:03d}_S{s_idx:03d}"
                evidences.append(
                    EvidenceChunkData(
                        ev_id=ev_id,
                        parent_id=parent_id,
                        rel_start=rs,
                        rel_end=re_,
                        content=p_content[rs:re_],
                    )
                )
        global_cursor += len(sec_text) + 2

    return parents, evidences
