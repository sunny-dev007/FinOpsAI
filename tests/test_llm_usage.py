"""Tests for LLM usage cost estimation."""

from web.llm_usage import estimate_llm_cost, merge_usage_totals


def test_estimate_llm_cost_gpt4o_mini():
    u = estimate_llm_cost(
        provider="azure_openai",
        model="gpt-4o-mini",
        input_tokens=1000,
        output_tokens=500,
    )
    assert u["total_tokens"] == 1500
    assert u["cost_usd"] > 0
    assert u["cost_inr"] > u["cost_usd"]


def test_merge_usage_totals():
    merged = merge_usage_totals([
        {"input_tokens": 100, "output_tokens": 50, "cost_usd": 0.001, "cost_inr": 0.08},
        {"input_tokens": 200, "output_tokens": 100, "cost_usd": 0.002, "cost_inr": 0.16},
    ])
    assert merged["total_tokens"] == 450
    assert merged["turns"] == 2
