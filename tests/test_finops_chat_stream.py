"""Tests for FinOps chat streaming helpers."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from web.routes import chat as finops_chat


def test_stream_openai_skips_empty_choice_chunks():
    chunks = [
        SimpleNamespace(choices=[]),
        SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content="Hello"))]),
        SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=" world"))]),
    ]

    mock_client = MagicMock()
    mock_client.chat.completions.create.return_value = iter(chunks)

    with patch("exporters.ai_analyst._make_client", return_value=(mock_client, "gpt-4o-mini", None)):
        with patch.object(finops_chat, "is_azure_openai_configured", return_value=True):
            text = "".join(
                finops_chat._stream_openai(
                    messages=[{"role": "user", "content": "Hi"}],
                    system="sys",
                    model="gpt-4o-mini",
                    max_tokens=100,
                    provider="azure_openai",
                )
            )

    assert text == "Hello world"
