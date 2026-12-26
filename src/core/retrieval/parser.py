"""Document parser and text normalizer for .md, .txt, and text .pdf files."""

from __future__ import annotations

import io
import re
from dataclasses import dataclass
from typing import Optional

from pypdf import PdfReader
from pypdf.errors import PdfReadError

ALLOWED_EXTENSIONS = {"md", "txt", "pdf"}

_UNSAFE_TEXT_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ud800-\udfff\uf000-\uf8ff]")
_MD_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
_CHAPTER_RE = re.compile(
    r"^(第[一二三四五六七八九十百0-9]+[章节部分][^\n。！？；，,：:.!?;]{0,30}|"
    r"第[一二三四五六七八九十百0-9]+[条款]\s*[^\n。！？；，,：:.!?;]{1,18})$"
)


class DocumentParseError(ValueError):
    """Base error for document validation and parsing failures."""


class UnsupportedFileTypeError(DocumentParseError):
    """Raised when file extension is outside {.md, .txt, .pdf}."""


class FileTooLargeError(DocumentParseError):
    """Raised when upload exceeds max allowed byte size."""


class ScannedPDFError(DocumentParseError):
    """Raised when PDF average non-whitespace chars per page < threshold."""

    def __init__(self, avg_chars_per_page: float, page_count: int) -> None:
        self.avg_chars_per_page = round(avg_chars_per_page, 2)
        self.page_count = page_count
        super().__init__(
            f"检测为扫描件 PDF（平均每页仅 {self.avg_chars_per_page} 个有效字符），暂不支持 OCR 解析。"
        )


@dataclass(frozen=True)
class ParsedSection:
    section_title: Optional[str]
    page_no: Optional[int]
    text: str


@dataclass(frozen=True)
class ParsedDocument:
    file_type: str
    sections: list[ParsedSection]
    char_count: int
    page_count: Optional[int] = None
    avg_chars_per_page: Optional[float] = None


def normalize_text(raw: str) -> str:
    """Normalize line endings, whitespace, and abnormal hard line breaks."""
    text = raw.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\u3000", " ").replace("\xa0", " ").replace("\t", " ")
    text = text.replace("\ufeff", "")
    text = _UNSAFE_TEXT_RE.sub("", text)
    lines = [re.sub(r"[ ]{2,}", " ", ln).strip() for ln in text.split("\n")]

    paragraphs: list[str] = []
    buf: list[str] = []

    def _flush() -> None:
        if buf:
            joined = _join_lines(buf)
            if joined:
                paragraphs.append(joined)
            buf.clear()

    for ln in lines:
        if not ln:
            _flush()
            continue
        if _MD_HEADING_RE.match(ln) or _CHAPTER_RE.match(ln) or re.match(r"^[-*•]\s+", ln):
            _flush()
            paragraphs.append(ln)
            continue
        buf.append(ln)
    _flush()
    return "\n\n".join(paragraphs)


def _is_cjk(ch: str) -> bool:
    code = ord(ch)
    return 0x4E00 <= code <= 0x9FFF or 0x3000 <= code <= 0x303F or 0xFF00 <= code <= 0xFFEF


def _join_lines(lines: list[str]) -> str:
    if not lines:
        return ""
    acc = lines[0]
    for nxt in lines[1:]:
        if not acc:
            acc = nxt
        elif _is_cjk(acc[-1]) or _is_cjk(nxt[0]):
            acc += nxt
        else:
            acc += " " + nxt
    return re.sub(r"[ ]{2,}", " ", acc).strip()


def _split_sections_by_headings(
    text: str, page_no: Optional[int] = None, *, already_normalized: bool = False
) -> list[ParsedSection]:
    norm = text if already_normalized else normalize_text(text)
    if not norm:
        return []
    sections: list[ParsedSection] = []
    cur_title: Optional[str] = None
    headings: list[tuple[int, str]] = []
    cur_paras: list[str] = []

    def _emit() -> None:
        body = "\n\n".join(cur_paras).strip()
        if body:
            sections.append(ParsedSection(section_title=cur_title, page_no=page_no, text=body))
        cur_paras.clear()

    for para in norm.split("\n\n"):
        m_md = _MD_HEADING_RE.match(para)
        m_ch = _CHAPTER_RE.match(para)
        if m_md or m_ch:
            _emit()
            if m_md:
                level = len(m_md.group(1))
                while headings and headings[-1][0] >= level:
                    headings.pop()
                headings.append((level, m_md.group(2).strip()))
                cur_title = " > ".join(title for _, title in headings)[:255]
            else:
                headings.clear()
                cur_title = m_ch.group(1).strip()[:255]
        else:
            cur_paras.append(para)
    _emit()
    return sections


def parse_document(
    raw_bytes: bytes,
    file_type: str,
    *,
    max_bytes: int = 20 * 1024 * 1024,
    min_pdf_chars_per_page: int = 50,
) -> ParsedDocument:
    """Validate and parse .md, .txt, or text .pdf bytes into normalized sections."""
    ext = file_type.lower().lstrip(".")
    if ext not in ALLOWED_EXTENSIONS:
        raise UnsupportedFileTypeError(
            f"不支持的文件格式: .{ext}（仅支持 .md, .txt, 文本型 .pdf）"
        )
    if len(raw_bytes) > max_bytes:
        raise FileTooLargeError(f"文件大小超过上限 {max_bytes // (1024 * 1024)} MB。")

    if ext in {"md", "txt"}:
        try:
            text = raw_bytes.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise DocumentParseError("文件不是有效的 UTF-8 编码文本。") from exc
        sections = _split_sections_by_headings(text, page_no=None)
        if not sections:
            raise DocumentParseError("文件内容为空，无法建立证据索引。")
        total_chars = sum(len(s.text) for s in sections)
        return ParsedDocument(file_type=ext, sections=sections, char_count=total_chars)

    try:
        reader = PdfReader(io.BytesIO(raw_bytes))
        page_count = len(reader.pages)
        if page_count == 0:
            raise ScannedPDFError(avg_chars_per_page=0.0, page_count=0)
        raw_pages = [(page.extract_text() or "") for page in reader.pages]
    except ScannedPDFError:
        raise
    except (PdfReadError, ValueError, KeyError, OSError) as exc:
        raise DocumentParseError(f"PDF 解析失败（可能已损坏或受加密保护）: {exc}") from exc
    non_ws = sum(len(re.sub(r"\s+", "", _UNSAFE_TEXT_RE.sub("", p))) for p in raw_pages)
    avg_chars = non_ws / page_count
    if avg_chars < min_pdf_chars_per_page:
        raise ScannedPDFError(avg_chars_per_page=avg_chars, page_count=page_count)

    sections: list[ParsedSection] = []
    last_title: Optional[str] = None
    for idx, page_text in enumerate(raw_pages, start=1):
        norm = normalize_text(page_text)
        if not norm:
            continue
        sub = _split_sections_by_headings(norm, page_no=idx, already_normalized=True)
        for s in sub:
            title = s.section_title or last_title
            if s.section_title:
                last_title = s.section_title
            sections.append(ParsedSection(section_title=title, page_no=idx, text=s.text))
    if not sections:
        raise DocumentParseError("PDF 未提取到有效正文内容，无法建立证据索引。")
    total_chars = sum(len(s.text) for s in sections)
    return ParsedDocument(
        file_type="pdf", sections=sections, char_count=total_chars,
        page_count=page_count, avg_chars_per_page=round(avg_chars, 2),
    )
