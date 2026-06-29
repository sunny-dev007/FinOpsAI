"""Tests for FinOps chat action formatters."""

from web.action_formatters import format_action_response


def test_format_sql_counts():
    text = format_action_response(
        kind="mcp",
        label="Refresh SQL counts",
        tool="azure_sql.table_counts",
        output={"resource_inventory": 41, "resource_costs": 120, "resource_recommendations": 5},
    )
    assert "```kpi" in text
    assert "resource_inventory" in text
    assert "41" in text
    assert "## Refresh SQL counts" in text


def test_format_file_list():
    text = format_action_response(
        kind="mcp",
        label="List scan exports",
        tool="filesystem.list",
        output=[
            {"name": "azure_context_2026.md", "is_dir": False, "size": 16206},
            {"name": "ai_insights", "is_dir": True, "size": None},
        ],
    )
    assert "azure_context_2026.md" in text
    assert "Markdown reports" in text or "Total entries" in text


def test_format_vector_search_with_table():
    text = format_action_response(
        kind="mcp",
        label="Vector search",
        tool="retrieval.vector",
        output=[
            {
                "hit_id": "v1",
                "source": "vector",
                "score": 0.92,
                "text": "## Top Cost Drivers\\n| Resource | INR |\\n| --- | ---: |\\n| feappdb | 381 |",
            }
        ],
    )
    assert "feappdb" in text
    assert "381" in text
    assert "```json" not in text


def test_format_scan_bundle_search():
    from web.action_formatters import format_scan_bundle_search

    text = format_scan_bundle_search(
        "Vector search",
        "top cost drivers",
        {
            "summary": {"total_cost_inr": 511.99},
            "costs_by_resource": [
                {
                    "resource_name": "feappdb",
                    "service_name": "microsoft.sql/servers",
                    "resource_group": "feappdb",
                    "cost_inr": 381.73,
                },
            ],
        },
    )
    assert "```kpi" in text
    assert "feappdb" in text
    assert "```chart" in text
    assert "Live SQL" in text


def test_format_recommendations_disabled_error():
    text = format_action_response(
        kind="api",
        label="Generate recommendations",
        tool="/api/agentic/recommendations/generate",
        error="RECOMMENDATIONS_ENABLED=false",
    )
    assert "Could not complete" in text
