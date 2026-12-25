"""Tests for parser, normalizer, and 3-level sentence-boundary chunker."""

from __future__ import annotations

import io
import re

import pytest
from pypdf import PdfWriter

from src.core.retrieval.chunker import chunk_document
from src.core.retrieval.parser import (
    FileTooLargeError,
    ScannedPDFError,
    UnsupportedFileTypeError,
    normalize_text,
    parse_document,
)


def _make_blank_pdf_bytes(num_pages: int = 2) -> bytes:
    writer = PdfWriter()
    for _ in range(num_pages):
        writer.add_blank_page(width=612, height=792)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def test_normalize_text_collapses_hard_breaks_and_spaces() -> None:
    raw = "这是第一行\r\n这是第二行。\u3000\u3000多余   空格\n\n\n第二段第一句\n继续第二段。"
    norm = normalize_text(raw)
    assert norm == "这是第一行这是第二行。 多余 空格\n\n第二段第一句继续第二段。"


def test_scanned_pdf_raises_error() -> None:
    pdf_bytes = _make_blank_pdf_bytes(num_pages=2)
    with pytest.raises(ScannedPDFError) as exc_info:
        parse_document(pdf_bytes, "pdf")
    assert exc_info.value.avg_chars_per_page < 50
    assert exc_info.value.page_count == 2


def test_unsupported_type_and_size_limit() -> None:
    with pytest.raises(UnsupportedFileTypeError):
        parse_document(b"hello", "docx")
    with pytest.raises(FileTooLargeError):
        parse_document(b"a" * 100, "txt", max_bytes=50)


def _make_text_pdf_bytes(text: str) -> bytes:
    """Create a minimal single-page PDF containing extractable ASCII text."""
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode("latin-1")
    objs = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >> endobj\n",
        b"4 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
        b"5 0 obj << /Length " + str(len(stream)).encode() + b" >> stream\n"
        + stream + b"\nendstream endobj\n",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objs:
        offsets.append(len(out))
        out.extend(obj)
    xref = len(out)
    out.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode())
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode())
    out.extend(
        f"trailer << /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    )
    return bytes(out)


def test_text_pdf_parse_and_chunk_offsets() -> None:
    sentence = "Graduation requires 160 total credits including 32 practice credits. " * 3
    parsed = parse_document(_make_text_pdf_bytes(sentence.strip()), "pdf")
    assert parsed.page_count == 1
    assert parsed.avg_chars_per_page is not None and parsed.avg_chars_per_page >= 50
    parents, evs = chunk_document(doc_seq=7, parsed=parsed)
    assert len(parents) >= 1 and len(evs) >= 1
    pmap = {p.parent_id: p for p in parents}
    for ev in evs:
        assert pmap[ev.parent_id].content[ev.rel_start : ev.rel_end] == ev.content
        assert re.match(r"^D7_P\d{3}_S\d{3}$", ev.ev_id)


def test_markdown_3level_chunker_offset_and_id_invariants() -> None:
    para = (
        "2024版培养方案规定本科生毕业要求总学分为160学分，其中实践教学环节不少于32学分。"
        "必修课程占总学分的60%，选修课程占40%。"
        "所有学生在第六学期结束前必须完成专业实习考核，并提交实习总结报告。"
    )
    body = (para + "\n\n") * 12
    md = f"# 第3章 毕业要求\n\n{body}"
    parsed = parse_document(md.encode("utf-8"), "md")
    parents, evs = chunk_document(doc_seq=12, parsed=parsed)
    assert len(parents) >= 2
    assert all(p.section_title == "第3章 毕业要求" for p in parents)
    assert all(len(p.content) <= 850 for p in parents)
    pmap = {p.parent_id: p for p in parents}
    for ev in evs:
        assert re.match(r"^D12_P\d{3}_S\d{3}$", ev.ev_id)
        assert pmap[ev.parent_id].content[ev.rel_start : ev.rel_end] == ev.content
        assert len(ev.content) <= 280


def test_clause_body_not_dropped_and_decimal_boundary_preserved() -> None:
    text = (
        "第3章 毕业要求\n\n"
        "第3条 学生须在四年内修满160.5学分，绩点达到3.5以上。\n\n"
        "2024.09.01生效的新版规定保持不变。"
    )
    parsed = parse_document(text.encode("utf-8"), "txt")
    parents, evs = chunk_document(doc_seq=5, parsed=parsed)
    combined = " ".join(e.content for e in evs)
    assert "第3条 学生须在四年内修满160.5学分" in combined
    assert "3.5以上" in combined
    assert "2024.09.01生效" in combined
    assert all(p.section_title == "第3章 毕业要求" for p in parents)


def test_corrupt_pdf_raises_document_parse_error() -> None:
    from src.core.retrieval.parser import DocumentParseError

    with pytest.raises(DocumentParseError):
        parse_document(b"%PDF-1.4\nnot a valid pdf body", "pdf")


def test_normalize_text_strips_pdf_private_use_chars() -> None:
    raw = "\uf0b7 总学分\uf06c要求\uf020160\uf8ff学分。\n\uf0d8 实践\uf000环节32学分。"
    norm = normalize_text(raw)
    assert norm == "总学分要求160学分。实践环节32学分。"
    assert not any(0xF000 <= ord(ch) <= 0xF8FF for ch in norm)


def test_normalize_text_strips_nul_control_and_surrogates() -> None:
    raw = "A\x00B\x07C\x0cD\ud800E\uf06eF\tG\nH\r\nI"
    norm = normalize_text(raw)
    assert "\x00" not in norm
    assert "\x07" not in norm
    assert "\x0c" not in norm
    assert "\ud800" not in norm
    assert "\uf06e" not in norm
    assert "ABCDEF G H I" == norm
