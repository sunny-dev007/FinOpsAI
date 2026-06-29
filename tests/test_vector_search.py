"""Tests for Qdrant vector search filter relaxation."""

from agentic.retrieval.models import RetrievalFilters
from agentic.retrieval.vector_search import _filter_relaxation_chain, _hits_from_raw


def test_filter_relaxation_drops_intent_categories_before_unscoped():
    filt = RetrievalFilters(
        subscription_ids=["sub-a"],
        signal_category="cost",
        enterprise_category="cost_optimization",
    )
    chain = _filter_relaxation_chain(filt)
    assert chain[0].signal_category == "cost"
    assert any(
        c is not None and not c.signal_category and c.subscription_ids == ["sub-a"]
        for c in chain
    )
    assert chain[-1] is None


def test_hits_from_raw_skips_empty_payload_points():
    raw = [
        {"id": "bad", "score": 0.9, "payload": {}},
        {"id": "good", "score": 0.8, "payload": {"text": "Cost row", "title": "costs[1]"}},
    ]
    hits = _hits_from_raw(raw)
    assert len(hits) == 1
    assert hits[0].title == "costs[1]"
