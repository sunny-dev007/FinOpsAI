"""Tests for category-scoped AI Insights helpers."""

from __future__ import annotations

from exporters.ai_insights import (
    CATEGORIES,
    build_category_context,
    build_rule_findings,
)


def test_build_rule_findings_cost_category():
    signals = {
        "top_cost_drivers": [
            {
                "resource_name": "vm-prod-1",
                "resource_group": "rg1",
                "resource_type": "microsoft.compute/virtualmachines",
                "total_inr": 5000.0,
                "months": ["2026-05"],
            }
        ],
        "idle_web_apps": [],
    }
    findings = build_rule_findings("cost", signals, [])
    assert len(findings) == 1
    assert findings[0]["resource_name"] == "vm-prod-1"
    assert findings[0]["severity"] == "high"


def test_build_category_context_scoped_signals():
    payload = {
        "scan_id": "scan-1",
        "generated_at": "2026-06-25",
        "subscription_ids": ["sub-a"],
        "signals_summary": {},
        "signals": {
            "top_cost_drivers": [{"resource_name": "x", "total_inr": 1}],
            "underutilised_compute": [{"resource_name": "y"}],
            "degraded_state": [],
        },
    }
    ctx = build_category_context("cost", payload, [])
    assert ctx["category"] == "cost"
    assert "top_cost_drivers" in ctx["signals"]
    assert "underutilised_compute" not in ctx["signals"]


def test_build_search_query_includes_history():
    from exporters.ai_insights import build_search_query

    q = build_search_query(
        "how do i optimize this cost?",
        [
            {"role": "user", "content": "what about my feappdb?"},
            {"role": "assistant", "content": "feappdb is a top cost driver at 382 INR"},
        ],
    )
    assert "feappdb" in q.lower()
    assert "optimize" in q.lower()


def test_format_chat_reply_json_to_prose():
    from exporters.ai_insights import format_chat_reply

    raw = '{"recommendation": "Downsize feappdb SQL tier.", "steps": ["Review DTU usage", "Enable auto-pause"]}'
    out = format_chat_reply(raw)
    assert "feappdb" in out
    assert "Downsize" in out
    assert "{" not in out


def test_format_chat_reply_resource_json():
    from exporters.ai_insights import format_chat_reply

    raw = """{
  "resource_name": "feappdb",
  "resource_type": "Microsoft.Sql/servers/databases",
  "resource_group": "finOps",
  "total_cost_inr": 14790.52,
  "total_cost_usd": 177.13,
  "billing_months": ["2025-05", "2025-06"],
  "notes": "The total cost for feappdb is INR 14,790.52 (~USD 177.13)."
}"""
    out = format_chat_reply(raw)
    assert "feappdb" in out
    assert "14,790.52" in out or "14790.52" in out
    assert "The total cost for feappdb" in out
    assert "{" not in out


def test_all_categories_defined():
    assert set(CATEGORIES) == {"cost", "compliance_security", "utilization"}
