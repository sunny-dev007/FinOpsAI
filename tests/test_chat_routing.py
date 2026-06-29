"""Tests for FinOps chat MCP routing (zero LLM)."""

from agentic.planner.chat_routing import (
    PATTERN_COST,
    PATTERN_INVENTORY,
    PATTERN_UTIL,
    extract_retrieval_keywords,
    is_analytical_chat_query,
    is_recommendation_query,
    route_chat_query,
)
from agentic.planner.models import RequestClassification


def _cls(domain: str = "finops", slug: str = "cost_optimization") -> RequestClassification:
    return RequestClassification(
        domain=domain,
        category_slug=slug,
        title="Test",
        confidence=0.9,
    )


def test_cost_query_routes_vector_and_sql_only():
    route = route_chat_query("What are my top cost drivers?", _cls())
    assert route.query_pattern == PATTERN_COST
    assert route.legs["vector"] is True
    assert route.legs["sql"] is True
    assert route.legs["keyword"] is False
    assert route.legs["graph"] is False
    assert route.rerank is False


def test_utilization_routes_vector_only():
    route = route_chat_query("Which app services are idle?", _cls())
    assert route.query_pattern == PATTERN_UTIL
    assert route.legs == {"vector": True, "keyword": False, "sql": False, "graph": False}


def test_inventory_routes_sql_only():
    route = route_chat_query("How many resources do we have?", _cls())
    assert route.query_pattern == PATTERN_INVENTORY
    assert route.legs["sql"] is True
    assert route.legs["vector"] is False


def test_analytical_vs_concise_query_detection():
    assert is_analytical_chat_query("What are my top cost drivers?") is True
    assert is_analytical_chat_query("How many resources do we have?", PATTERN_INVENTORY) is False
    assert is_analytical_chat_query("Is the scanner app running?") is False


def test_recommendation_query_detection():
    assert is_recommendation_query("What are the top cost drivers in this subscription?") is False
    assert is_recommendation_query("How can I optimize spend on feappdb?") is True
    assert is_recommendation_query("What are my top cost optimisation actions?") is True
    assert is_recommendation_query("Break down my spend by service type") is False


def test_extract_retrieval_keywords():
    assert extract_retrieval_keywords("What are the top cost drivers in this subscription?") == "cost"
    assert extract_retrieval_keywords("Which app services are idle?") == "idle"
    assert "feappdb" in extract_retrieval_keywords("Show metrics for feappdb server")
