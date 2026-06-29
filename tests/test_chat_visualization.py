"""Tests for dynamic FinOps chat visualization guidance."""

from web.routes.chat import (
    _kpi_block_guidance,
    _scan_data_profile,
    _visualization_guidance,
)


def test_scan_data_profile_counts_rows():
    prof = _scan_data_profile({
        "costs_by_resource": [{"resource_name": "a"}, {"resource_name": "b"}],
        "costs_by_service": [{"service_name": "SQL"}],
        "costs_by_resource_group": [],
    })
    assert prof["resources"] == 2
    assert prof["services"] == 1


def test_visualization_guidance_requires_two_charts_for_rich_cost_data():
    bundle = {
        "costs_by_resource": [{"resource_name": f"r{i}"} for i in range(4)],
        "costs_by_service": [{"service_name": "SQL"}, {"service_name": "Web"}],
        "costs_by_resource_group": [{"resource_group": "rg1"}, {"resource_group": "rg2"}],
    }
    text = _visualization_guidance(bundle, analytical=True)
    assert "Minimum 3" in text or "Minimum 2" in text
    assert "Chart 1" in text
    assert "Chart 2" in text
    assert "kpi" in text


def test_visualization_guidance_skipped_for_concise():
    assert _visualization_guidance({"costs_by_resource": [{}]}, analytical=False) == ""


def test_kpi_block_guidance_includes_precomputed_values():
    bundle = {
        "summary": {
            "total_cost_inr": 511.99,
            "total_cost_usd": 6.13,
            "total_resources": 41,
            "total_resource_groups": 17,
        },
        "costs_by_resource": [
            {
                "resource_name": "feappdb",
                "service_name": "microsoft.sql/servers",
                "cost_inr": 381.73,
            },
        ],
        "idle_web_apps": [{"name": "app1"}],
    }
    text = _kpi_block_guidance(bundle, analytical=True)
    assert "MANDATORY OPENING" in text
    assert "```kpi" in text
    assert "₹511.99" in text
    assert "feappdb" in text
    assert "381.73" in text
    assert "Idle Web Apps" in text


def test_visualization_guidance_data_only_skips_recommended_actions():
    bundle = {
        "costs_by_resource": [{"resource_name": f"r{i}"} for i in range(4)],
        "costs_by_service": [{"service_name": "SQL"}, {"service_name": "Web"}],
        "costs_by_resource_group": [{"resource_group": "rg1"}, {"resource_group": "rg2"}],
    }
    text = _visualization_guidance(bundle, analytical=True, wants_recommendations=False)
    assert "skip ## Recommended Actions" in text or "Do NOT append static follow-up" in text
    assert "Would you like optimization recommendations" not in text


def test_visualization_guidance_includes_recommendations_when_asked():
    bundle = {
        "costs_by_resource": [{"resource_name": f"r{i}"} for i in range(4)],
    }
    text = _visualization_guidance(bundle, analytical=True, wants_recommendations=True)
    assert "Recommended Actions" in text


def test_visualization_guidance_includes_narrative_sections():
    bundle = {
        "costs_by_resource": [{"resource_name": f"r{i}"} for i in range(4)],
        "costs_by_service": [{"service_name": "SQL"}, {"service_name": "Web"}],
        "costs_by_resource_group": [{"resource_group": "rg1"}, {"resource_group": "rg2"}],
    }
    text = _visualization_guidance(bundle, analytical=True)
    assert "Executive Summary" in text
    assert "Key Takeaway" in text
    assert "NEVER stack" in text


def test_visualization_guidance_starts_with_kpi_template():
    bundle = {
        "summary": {"total_cost_inr": 100.0, "total_cost_usd": 1.2, "total_resources": 5},
        "costs_by_resource": [
            {"resource_name": "a", "cost_inr": 60, "service_name": "sql"},
            {"resource_name": "b", "cost_inr": 40, "service_name": "web"},
        ],
        "costs_by_service": [{"service_name": "SQL"}, {"service_name": "Web"}],
    }
    text = _visualization_guidance(bundle, analytical=True)
    assert "MANDATORY OPENING" in text
    assert "```kpi" in text
    assert "VISUALIZATION PLAN" in text
    assert text.index("MANDATORY OPENING") < text.index("VISUALIZATION PLAN")
