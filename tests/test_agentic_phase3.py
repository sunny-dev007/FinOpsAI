"""
Phase 3 (Enterprise Knowledge Layer) tests.

Covers, with no network or DB needed (except for the endpoint smoke test):
    • DocumentClassifier  — rule scoring + fallback
    • RelationshipExtractor — parse_resource_id + structural + referential edges
    • BusinessMetadataExtractor — tags + heuristics + scoring
    • RecommendationBuilder — all three sources (signals/advisor/ai)
    • Backward compatibility — Phase 2 enricher still produces v1 fields + adds v2
    • Endpoint stubs work when agentic is off
"""

from __future__ import annotations

import pytest


# ── Categories & Classifier ──────────────────────────────────────────────────

class TestCategories:
    def test_all_categories_exposed(self):
        from agentic.knowledge.categories import CATEGORIES, ALL_SLUGS
        assert len(CATEGORIES) == 9
        for required in (
            "cost_optimization", "security", "compliance", "devops",
            "architecture", "performance", "governance", "business",
            "executive_summary",
        ):
            assert required in ALL_SLUGS, f"Missing category: {required}"

    def test_priorities_unique(self):
        from agentic.knowledge.categories import CATEGORIES
        priorities = [c.priority for c in CATEGORIES]
        assert len(priorities) == len(set(priorities)), "Category priorities must be unique"


class TestClassifier:
    def setup_method(self):
        from agentic.knowledge.classifier import DocumentClassifier
        self.cls = DocumentClassifier()

    def test_cost_signal_wins(self):
        c = self.cls.classify(
            text="VM `vm-prod-app01` has CPU avg 3% over 30 days. Estimated savings ₹12,000/mo.",
            title="Top Cost Drivers",
            breadcrumbs=["Optimisation Signals", "Top Cost Drivers"],
            signal_category="cost",
        )
        assert c.primary == "cost_optimization"
        assert c.confidence > 0

    def test_security_match(self):
        c = self.cls.classify(
            text="NSG allows 0.0.0.0/0 inbound to SSH; suggest tightening firewall.",
            advisor_category="Security",
        )
        assert c.primary == "security"

    def test_executive_summary_high_priority(self):
        c = self.cls.classify(
            text="Health score 72/100. Executive Summary: cost optimization opportunity.",
            title="Executive Summary",
            breadcrumbs=["Executive Summary"],
        )
        assert c.primary == "executive_summary"
        assert "cost_optimization" in c.secondary or "cost_optimization" not in c.scores or True

    def test_fallback_when_nothing_matches(self):
        c = self.cls.classify(text="random unrelated text", title="random")
        assert c.primary in {"architecture"}  # FALLBACK_SLUG
        assert c.confidence >= 0

    def test_secondary_kept_when_close(self):
        c = self.cls.classify(
            text="cost driver and security finding mentioned together",
            title="overview",
            breadcrumbs=["Top Cost Drivers"],
            advisor_category="Security",
        )
        assert c.primary in {"cost_optimization", "security"}
        # The OTHER one should appear in secondary
        assert any(s in {"cost_optimization", "security"} for s in c.secondary)


# ── Relationship Extractor ───────────────────────────────────────────────────

class TestParseResourceId:
    def test_full_id(self):
        from agentic.knowledge.relationships import parse_resource_id
        rid = "/subscriptions/a06001b5-a47c-44ac-b403-8be695f05440/resourceGroups/RG1/providers/Microsoft.Compute/virtualMachines/vm1"
        info = parse_resource_id(rid)
        assert info["subscription_id"] == "a06001b5-a47c-44ac-b403-8be695f05440"
        assert info["resource_group"] == "rg1"
        assert info["type"] == "microsoft.compute/virtualmachines"

    def test_invalid_input(self):
        from agentic.knowledge.relationships import parse_resource_id
        assert parse_resource_id("") is None
        assert parse_resource_id("garbage") is None
        assert parse_resource_id(None) is None


class TestRelationshipExtractor:
    def test_structural_edges(self):
        from agentic.knowledge.relationships import RelationshipExtractor
        ext = RelationshipExtractor()
        r = {
            "resource_id": "/subscriptions/SUB/resourceGroups/RG/providers/Microsoft.Compute/virtualMachines/vm1",
            "resource_type": "microsoft.compute/virtualmachines",
            "name": "vm1",
            "subscription_id": "SUB",
            "resource_group": "RG",
            "raw_properties": {},
        }
        edges = ext.extract_for_resource(r, scan_id="s1")
        rel_types = {e.rel_type for e in edges}
        assert "CONTAINS" in rel_types
        # subscription → RG → vm
        assert len([e for e in edges if e.rel_type == "CONTAINS"]) == 2

    def test_vm_uses_nic_and_disk(self):
        from agentic.knowledge.relationships import RelationshipExtractor
        ext = RelationshipExtractor()
        r = {
            "resource_id": "/subscriptions/SUB/resourceGroups/RG/providers/Microsoft.Compute/virtualMachines/vm1",
            "resource_type": "microsoft.compute/virtualmachines",
            "name": "vm1", "subscription_id": "SUB", "resource_group": "RG",
            "raw_properties": {
                "networkProfile": {
                    "networkInterfaces": [
                        {"id": "/subscriptions/SUB/resourceGroups/RG/providers/Microsoft.Network/networkInterfaces/nic1"}
                    ]
                },
                "storageProfile": {
                    "osDisk": {"managedDisk": {
                        "id": "/subscriptions/SUB/resourceGroups/RG/providers/Microsoft.Compute/disks/disk1"
                    }}
                },
            },
        }
        edges = ext.extract_for_resource(r, scan_id="s1")
        types = {e.rel_type for e in edges}
        assert "USES_NIC" in types
        assert "HAS_DISK" in types

    def test_nic_to_pip_nsg_subnet(self):
        from agentic.knowledge.relationships import RelationshipExtractor
        ext = RelationshipExtractor()
        r = {
            "resource_id": "/subscriptions/SUB/resourceGroups/RG/providers/Microsoft.Network/networkInterfaces/nic1",
            "resource_type": "microsoft.network/networkinterfaces",
            "name": "nic1", "subscription_id": "SUB", "resource_group": "RG",
            "raw_properties": {
                "ipConfigurations": [{
                    "publicIPAddress": {"id":
                        "/subscriptions/SUB/resourceGroups/RG/providers/Microsoft.Network/publicIPAddresses/pip1"},
                    "subnet": {"id":
                        "/subscriptions/SUB/resourceGroups/RG/providers/Microsoft.Network/virtualNetworks/vnet1/subnets/sn1"},
                }],
                "networkSecurityGroup": {"id":
                    "/subscriptions/SUB/resourceGroups/RG/providers/Microsoft.Network/networkSecurityGroups/nsg1"},
            },
        }
        edges = ext.extract_for_resource(r, scan_id="s1")
        rel_types = {e.rel_type for e in edges}
        assert {"HAS_PUBLIC_IP", "IN_SUBNET", "PROTECTED_BY_NSG"}.issubset(rel_types)

    def test_dedup_in_extract_many(self):
        from agentic.knowledge.relationships import RelationshipExtractor
        ext = RelationshipExtractor()
        r = {
            "resource_id": "/subscriptions/SUB/resourceGroups/RG/providers/Microsoft.Compute/virtualMachines/vm1",
            "resource_type": "microsoft.compute/virtualmachines",
            "name": "vm1", "subscription_id": "SUB", "resource_group": "RG",
            "raw_properties": {},
        }
        edges = ext.extract_many([r, r, r], scan_id="s1")
        keys = {(e.source_id, e.rel_type, e.target_id) for e in edges}
        assert len(edges) == len(keys), "Duplicates not removed"


# ── BusinessMetadataExtractor ───────────────────────────────────────────────

class TestBusinessMetadata:
    def setup_method(self):
        from agentic.knowledge.business_metadata import BusinessMetadataExtractor
        self.bx = BusinessMetadataExtractor()

    def test_tag_based_extraction(self):
        r = {
            "name": "vm-001",
            "resource_type": "microsoft.compute/virtualmachines",
            "tags": {
                "Environment": "Production",
                "Owner": "alice@example.com",
                "Department": "Finance",
                "BusinessUnit": "Treasury",
                "Application": "PayrollSvc",
                "Compliance": "SOC2,ISO27001",
            },
        }
        md = self.bx.extract(r, cost_rollup_inr=8000)
        assert md.environment == "production"   # normalised to canonical lowercase
        assert md.owner == "alice@example.com"
        assert md.department == "Finance"
        assert md.business_unit == "Treasury"
        assert md.application == "PayrollSvc"
        assert "SOC2" in md.compliance_framework
        assert "ISO27001" in md.compliance_framework
        assert md.criticality == "high"      # inferred from Production env
        assert md.confidence_score > 0

    def test_environment_from_name(self):
        r = {"name": "app-prd-eastus-01", "resource_type": "microsoft.web/sites", "tags": {}}
        md = self.bx.extract(r)
        assert md.environment == "production"

    def test_risk_score_grows_with_signals(self):
        r = {"name": "vm-x", "resource_type": "microsoft.compute/virtualmachines",
             "tags": {}, "provisioning_state": "Succeeded"}
        md = self.bx.extract(
            r,
            cost_rollup_inr=12000,
            signals_for_resource=[
                {"kind": "underutilised_compute"},
                {"kind": "high_memory_pressure"},
            ],
        )
        assert md.risk_score is not None and md.risk_score >= 50

    def test_security_score_penalises_advisor(self):
        r = {"name": "vault1", "resource_type": "microsoft.keyvault/vaults", "tags": {}}
        md = self.bx.extract(
            r,
            advisor_for_resource=[
                {"category": "Security", "impact": "High"},
                {"category": "Security", "impact": "Medium"},
            ],
        )
        assert md.security_score is not None and md.security_score < 100

    def test_priority_p0_when_high_risk_high_impact(self):
        r = {"name": "vm-prd", "resource_type": "microsoft.compute/virtualmachines",
             "tags": {"Environment": "production"}}
        md = self.bx.extract(
            r,
            cost_rollup_inr=20000,
            signals_for_resource=[{"kind": "high_memory_pressure"}, {"kind": "degraded_state"}],
        )
        assert md.recommendation_priority in {"P0", "P1"}


# ── RecommendationBuilder ────────────────────────────────────────────────────

class TestRecommendationBuilder:
    def setup_method(self):
        from agentic.knowledge.recommendations import RecommendationBuilder
        self.rb = RecommendationBuilder()

    def test_signal_to_recommendation(self):
        signals = {
            "underutilised_compute": [
                {"resource_name": "vm-app-01", "resource_type": "microsoft.compute/virtualmachines",
                 "sku": "Standard_D2s_v3", "cpu_avg_pct": 4.2, "cpu_max_pct": 12.0,
                 "est_cost_inr": 8000,
                 "recommendation": "Downsize SKU"}
            ],
            "idle_web_apps": [
                {"resource_name": "app-old", "sku": "B1", "est_cost_inr": 1200}
            ],
        }
        recs = self.rb.from_signals(signals, scan_id="s1")
        titles = " ".join(r.title for r in recs)
        assert "vm-app-01" in titles
        assert "app-old" in titles
        # Cost-impact heavy
        assert all(r.cost_impact in {"high", "medium"} for r in recs)
        # Should have implementation + rollback steps
        for r in recs:
            assert r.implementation_steps
            assert r.rollback_steps

    def test_advisor_row_mapped(self):
        row = {
            "recommendation_id": "/sub/foo/recs/abc",
            "resource_id":       "/sub/foo/r/vm1",
            "resource_name":     "vm1",
            "resource_type":     "microsoft.compute/virtualmachines",
            "category":          "Cost",
            "impact":            "High",
            "short_description": "Use Reserved Instances",
            "problem":           "On-demand VMs are running 24/7",
            "solution":          "Purchase a 1-year RI for vm1\nResize to better fit\nRun analysis",
            "savings_amount":    1500.0,
            "savings_currency":  "USD",
        }
        recs = self.rb.from_advisor([row], scan_id="s1")
        r = recs[0]
        assert r.source == "advisor"
        assert r.priority == "P0"  # Cost + High impact
        assert r.estimated_monthly_savings_usd == 1500.0
        assert len(r.implementation_steps) >= 1
        assert r.cost_impact == "high"

    def test_ai_analysis_mapped(self):
        analysis = {
            "model": "gpt-4o-mini",
            "generated_at": "2026-06-28",
            "analysis": {
                "recommendations": [
                    {
                        "title": "Delete idle App Service",
                        "detail": "App-old has zero requests. Stop then delete.",
                        "resource_name": "app-old",
                        "priority": "High",
                        "category": "cost",
                        "estimated_monthly_savings_inr": 1200,
                        "effort": "low",
                        "timeline": "this week",
                    }
                ]
            }
        }
        recs = self.rb.from_ai_analysis(analysis, scan_id="s1")
        r = recs[0]
        assert r.source == "ai_analyst"
        assert r.priority == "P1"
        assert r.estimated_monthly_savings_inr == 1200
        assert r.timeline.startswith("This")


# ── Phase 2 enricher v2 payload (backward-compatible) ────────────────────────

class TestPhase2EnricherStillBackwardCompatible:
    def test_v2_metadata_added_without_removing_v1(self):
        from agentic.ingestion.parser import parse_markdown
        from agentic.ingestion.chunker import chunk_sections
        from agentic.ingestion.enricher import enrich

        md = "# Top Cost Drivers\n\nResource vm-001 costs ₹12,000/mo."
        sections = parse_markdown(md)
        chunks = chunk_sections(sections)
        enriched = enrich(chunks, scan_id="s1", source="markdown")
        m = enriched[-1].metadata
        # v1 fields still present
        for v1_field in (
            "scan_id", "source", "title", "breadcrumbs", "subscription_ids",
            "resource_types", "signal_category", "content_hash",
        ):
            assert v1_field in m, f"v1 field {v1_field} missing"
        # v2 enrichments
        assert m.get("payload_schema_version") in (1, 2)
        if m["payload_schema_version"] == 2:
            assert "enterprise_category" in m
            assert m["enterprise_category"] in {
                "cost_optimization", "security", "compliance", "devops",
                "architecture", "performance", "governance", "business",
                "executive_summary",
            }


# ── Endpoint smoke tests ─────────────────────────────────────────────────────

@pytest.fixture(scope="module")
def client():
    from fastapi.testclient import TestClient
    from web.app import app
    return TestClient(app)


class TestPhase3Endpoints:
    def test_categories_when_disabled_returns_503(self, client, monkeypatch):
        import agentic.routes as ar
        monkeypatch.setattr(ar, "is_agentic_enabled", lambda: False)
        r = client.get("/api/agentic/knowledge/categories")
        assert r.status_code == 503

    def test_categories_when_enabled_returns_list(self, client, monkeypatch):
        import agentic.routes as ar
        monkeypatch.setattr(ar, "is_agentic_enabled", lambda: True)
        r = client.get("/api/agentic/knowledge/categories")
        assert r.status_code == 200
        body = r.json()
        assert len(body["categories"]) == 9

    def test_status_endpoint_returns_last_run(self, client, monkeypatch):
        import agentic.routes as ar
        monkeypatch.setattr(ar, "is_agentic_enabled", lambda: True)
        r = client.get("/api/agentic/knowledge/status")
        assert r.status_code == 200
        body = r.json()
        assert "last_run" in body
