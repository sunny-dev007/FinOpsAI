"""Tests for FinOps chat PDF/PPTX export helpers."""

from __future__ import annotations

import pytest

from exporters import chat_response_export as export_mod


SAMPLE_SEGMENTS = [
    {
        "type": "text",
        "content": "**Priority Summary**\n\n| Priority | Action | Saving |\n|---|---|---|\n| 1 | Stop idle apps | ₹4,000 |",
    },
    {
        "type": "chart",
        "chartType": "pie",
        "title": "Idle Web Apps by RG",
        "data": [
            {"label": "bots-rg", "value": 5},
            {"label": "rg-hanover", "value": 5},
        ],
        "config": {"valueKey": "value", "nameKey": "label"},
    },
    {
        "type": "kpi",
        "data": [{"label": "Monthly waste", "value": "₹411", "delta": "-12%"}],
    },
]


def test_slugify_prompt():
    assert export_mod.slugify_prompt("What are my top cost drivers?") == "what-are-my-top-cost-drivers"
    assert export_mod.slugify_prompt("   ") == "finops-report"


def test_parse_text_blocks_table():
    blocks = export_mod.parse_text_blocks(
        "| A | B |\n|---|---|\n| 1 | 2 |"
    )
    assert len(blocks) == 1
    assert blocks[0]["type"] == "table"
    assert blocks[0]["header"] == ["A", "B"]
    assert blocks[0]["rows"] == [["1", "2"]]


def test_parse_text_blocks_strips_hr_and_bold():
    blocks = export_mod.parse_text_blocks(
        "**Summary**\n\n---\n\n| RG | Cost |\n|---|---|\n| **FEAppDB** | ₹84,000 |"
    )
    types = [b["type"] for b in blocks]
    assert "paragraph" not in types or all("---" not in b.get("text", "") for b in blocks if b["type"] == "paragraph")
    table = next(b for b in blocks if b["type"] == "table")
    assert table["rows"][0][0] == "FEAppDB"
    assert "₹" in table["rows"][0][1]


def test_parse_text_blocks_skips_horizontal_rule():
    blocks = export_mod.parse_text_blocks("Line one\n---\nLine two")
    assert len(blocks) == 2
    assert blocks[0]["text"] == "Line one"
    assert blocks[1]["text"] == "Line two"


def test_export_pdf_and_pptx(tmp_path, monkeypatch):
    monkeypatch.setattr(export_mod, "RESPONSE_DIR", tmp_path)

    for fmt in ("pdf", "pptx"):
        result = export_mod.export_chat_response(
            user_prompt="Top cost optimisation actions",
            segments=SAMPLE_SEGMENTS,
            fmt=fmt,
            provider="azure_openai",
        )
        assert result["success"] is True
        path = tmp_path / result["filename"]
        assert path.is_file()
        assert path.stat().st_size > 500


def test_export_conversation_pdf_and_pptx(tmp_path, monkeypatch):
    monkeypatch.setattr(export_mod, "RESPONSE_DIR", tmp_path)

    turns = [
        {
            "user_prompt": "What are my top cost drivers?",
            "segments": SAMPLE_SEGMENTS,
            "provider": "azure_openai",
        },
        {
            "user_prompt": "Which apps are idle?",
            "raw_text": "**Idle apps:** app-a, app-b\n\n| App | RG |\n|---|---|\n| app-a | rg-1 |",
            "provider": "azure_openai",
        },
    ]

    for fmt in ("pdf", "pptx"):
        result = export_mod.export_chat_conversation(turns=turns, fmt=fmt, provider="azure_openai")
        assert result["success"] is True
        assert result["turn_count"] == 2
        path = tmp_path / result["filename"]
        assert path.is_file()
        assert "conversation" in result["filename"]
        assert path.stat().st_size > 500


def test_prepare_conversation_segments():
    turns = [
        {"user_prompt": "Q1", "raw_text": "Answer one."},
        {"user_prompt": "Q2", "raw_text": "Answer two."},
    ]
    cover, segments = export_mod.prepare_conversation_segments(turns)
    assert cover == "Q1"
    assert any(s.get("type") == "text" for s in segments)
    assert any(
        b.get("text") == "Q2"
        for s in segments
        if s.get("type") == "text"
        for b in s.get("blocks", [])
        if b.get("type") == "heading"
    )


def test_resolve_export_path_rejects_traversal(tmp_path, monkeypatch):
    monkeypatch.setattr(export_mod, "RESPONSE_DIR", tmp_path)
    with pytest.raises(ValueError):
        export_mod.resolve_export_path("../secrets.env")
