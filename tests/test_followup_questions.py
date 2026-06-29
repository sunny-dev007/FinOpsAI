"""Tests for dynamic FinOps chat follow-up questions."""

from web.followup_questions import (
    strip_static_followup_boilerplate,
    suggest_followup_questions,
)


def test_strip_static_boilerplate():
    text = (
        "## Summary\n\nSpend is concentrated.\n\n"
        "*Would you like optimization recommendations for these resources?*"
    )
    assert "Would you like" not in strip_static_followup_boilerplate(text)
    assert "Spend is concentrated" in strip_static_followup_boilerplate(text)


def test_cost_drivers_followups_are_contextual():
    bundle = {
        "costs_by_resource": [
            {"resource_name": "feappdb", "resource_group": "feappdb", "cost_inr": 375},
            {"resource_name": "azure_scanner", "resource_group": "rg-azure-finops-scanner", "cost_inr": 61},
        ],
        "costs_by_resource_group": [{"resource_group": "feappdb", "cost_inr": 375}],
    }
    text = (
        "## Executive Summary\n\n**feappdb** accounts for 68% of spend.\n"
    )
    qs = suggest_followup_questions(
        "What are the top cost drivers in this subscription?",
        text,
        bundle,
        query_pattern="cost_analysis",
        wants_recommendations=False,
    )
    assert len(qs) >= 2
    assert any("feappdb" in q for q in qs)
    assert not any(q.lower().startswith("what are the top cost drivers") for q in qs)


def test_recommendation_query_skips_duplicate_optimize_prompt():
    qs = suggest_followup_questions(
        "How can I optimize spend on feappdb?",
        "Try rightsizing feappdb.",
        {"costs_by_resource": [{"resource_name": "feappdb"}]},
        wants_recommendations=True,
    )
    assert qs
    assert not any("how can i optimize spend on feappdb" in q.lower() for q in qs)
