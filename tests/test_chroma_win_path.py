"""Tests for Windows Chroma path resolver and dash/ellipsis quote normalization."""

from __future__ import annotations

from pathlib import Path

from src.core.orchestrator.helpers import normalize_for_match, quote_overlap_score
from src.core.retrieval.store import _resolve_chroma_path


def test_resolve_chroma_path_returns_ascii_relative_when_possible(tmp_path: Path, monkeypatch) -> None:
    sub = tmp_path / "data" / "chroma"
    sub.mkdir(parents=True)
    monkeypatch.chdir(tmp_path)
    resolved = _resolve_chroma_path(sub)
    assert resolved.isascii() or Path(resolved).resolve() == sub.resolve()


def test_normalize_for_match_unifies_unicode_dashes() -> None:
    assert normalize_for_match("76–81 GHz") == "76-81ghz"
    assert normalize_for_match("60—64GHz") == "60-64ghz"
    assert normalize_for_match("10－20℃") == "10-20°c" or "10-20" in normalize_for_match("10－20℃")


def test_quote_overlap_accepts_ordered_ellipsis_and_rejects_fabricated() -> None:
    src = (
        "IWR6843AOP 适配用于测量距离、速度和角度的工业传感器、楼宇自动化、手势识别、"
        "机器人、交通监控以及占位检测等场景。"
    )
    assert quote_overlap_score("用于测量距离、速度和角度的工业传感器...占位检测", src) == 1.0
    assert quote_overlap_score("占位检测...用于测量距离、速度和角度的工业传感器", src) < 0.85
    assert quote_overlap_score("支持120GHz雷达...占位检测", src) < 0.85
