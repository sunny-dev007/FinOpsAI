"""
LLM token usage and estimated cost for FinOps chat (indicative pricing).
"""

from __future__ import annotations

from typing import Any

# USD per 1M tokens (input, output) — Azure OpenAI / Anthropic list prices (approx.)
_MODEL_PRICING_USD: dict[str, tuple[float, float]] = {
    "gpt-4.1": (2.0, 8.0),
    "gpt-4.1-mini": (0.4, 1.6),
    "gpt-4o": (2.5, 10.0),
    "gpt-4o-mini": (0.15, 0.6),
    "chat-main": (0.4, 1.6),
    "chat-executive": (2.0, 8.0),
    "claude-sonnet-4-6": (3.0, 15.0),
    "claude-sonnet-4-20250514": (3.0, 15.0),
}

_DEFAULT_PRICING = (1.0, 4.0)
_USD_TO_INR = 83.5


def _match_pricing(model: str) -> tuple[float, float]:
    m = (model or "").lower()
    for key, prices in _MODEL_PRICING_USD.items():
        if key in m:
            return prices
    if "mini" in m:
        return (0.2, 0.8)
    if "claude" in m:
        return _MODEL_PRICING_USD["claude-sonnet-4-6"]
    if "gpt-4" in m:
        return _MODEL_PRICING_USD["gpt-4o"]
    return _DEFAULT_PRICING


def estimate_llm_cost(
    *,
    provider: str,
    model: str,
    input_tokens: int,
    output_tokens: int,
) -> dict[str, Any]:
    """Return token counts and estimated USD/INR cost for a single LLM call."""
    inp = max(int(input_tokens or 0), 0)
    out = max(int(output_tokens or 0), 0)
    total = inp + out
    in_price, out_price = _match_pricing(model)
    cost_usd = (inp * in_price + out * out_price) / 1_000_000
    cost_inr = cost_usd * _USD_TO_INR
    return {
        "provider": provider,
        "model": model,
        "input_tokens": inp,
        "output_tokens": out,
        "total_tokens": total,
        "cost_usd": round(cost_usd, 6),
        "cost_inr": round(cost_inr, 4),
        "pricing_note": "Estimated from published list rates; actual Azure invoice may differ.",
    }


def merge_usage_totals(items: list[dict[str, Any]]) -> dict[str, Any]:
    """Sum usage across conversation turns."""
    inp = sum(int(x.get("input_tokens") or 0) for x in items)
    out = sum(int(x.get("output_tokens") or 0) for x in items)
    usd = sum(float(x.get("cost_usd") or 0) for x in items)
    inr = sum(float(x.get("cost_inr") or 0) for x in items)
    return {
        "input_tokens": inp,
        "output_tokens": out,
        "total_tokens": inp + out,
        "cost_usd": round(usd, 6),
        "cost_inr": round(inr, 4),
        "turns": len(items),
    }
