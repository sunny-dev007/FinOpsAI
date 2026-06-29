"""
Enterprise category taxonomy.

Maps every chunk to ONE of 9 enterprise lenses. The taxonomy is intentionally
broader than the Phase 2 `signal_category` (which only knew cost / utilization /
compliance_security) so that executive readers, security architects, and
governance officers each see their own slice without overlapping.

Each category carries:
  • slug          — kebab-case enum used in payloads + APIs (stable)
  • title         — Title-Case label for the UI
  • description   — one-liner shown in tooltips / dashboards
  • keywords      — content patterns; first match wins (rule-based classifier)
  • breadcrumb_hints — section paths that strongly imply this category
  • advisor_match — Azure Advisor categories that map here
  • signal_match  — Phase 2 signal_category values that map here
  • priority      — when multiple categories match, lowest-number wins (lower = more specific)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Final


@dataclass(frozen=True)
class CategoryDef:
    slug: str
    title: str
    description: str
    priority: int                       # 1 = most specific, 99 = fallback
    keywords: tuple[str, ...] = field(default_factory=tuple)
    breadcrumb_hints: tuple[str, ...] = field(default_factory=tuple)
    advisor_match: tuple[str, ...] = field(default_factory=tuple)
    signal_match: tuple[str, ...] = field(default_factory=tuple)


CATEGORIES: Final[tuple[CategoryDef, ...]] = (
    CategoryDef(
        slug="cost_optimization",
        title="Cost Optimization",
        description="Spend drivers, underutilized resources, savings opportunities.",
        priority=10,
        keywords=(
            "cost driver", "billing", "spend", "underutil", "idle", "right-size",
            "right size", "rightsizing", "savings", "reserved instance", "ri ",
            "reservation", "license", "monthly cost", "annual cost",
            "estimated savings", "cost_inr", "cost_usd",
        ),
        breadcrumb_hints=(
            "top cost drivers", "cost", "underutilised", "underutilized",
            "idle web apps", "billing", "estimated savings",
        ),
        advisor_match=("Cost",),
        signal_match=(
            "cost", "top_cost_drivers", "underutilised_compute",
            "idle_web_apps", "zero_transaction_storage",
        ),
    ),
    CategoryDef(
        slug="security",
        title="Security",
        description="Identity, secrets, network exposure, threat surface.",
        priority=15,
        keywords=(
            "security", "vulnerab", "cve-", "exposed", "public ip", "0.0.0.0",
            "nsg", "network security group", "firewall", "tls", "ssl",
            "encryption at rest", "encryption in transit", "private endpoint",
            "managed identity", "rbac", "key vault", "secret", "mfa",
        ),
        breadcrumb_hints=("security", "rbac", "key vault"),
        advisor_match=("Security",),
        signal_match=(),
    ),
    CategoryDef(
        slug="compliance",
        title="Compliance",
        description="Regulatory frameworks (ISO, SOC, PCI, HIPAA, GDPR) + audit gaps.",
        priority=20,
        keywords=(
            "compliance", "soc 2", "soc2", "iso 27001", "iso27001", "pci dss",
            "hipaa", "gdpr", "audit", "policy violation", "tag policy",
            "untagged", "missing tag", "data residency", "sovereignty",
        ),
        breadcrumb_hints=("compliance", "policy"),
        advisor_match=("OperationalExcellence",),
        signal_match=("compliance_security",),
    ),
    CategoryDef(
        slug="devops",
        title="DevOps",
        description="Pipelines, deployments, infrastructure-as-code, releases.",
        priority=25,
        keywords=(
            "ci/cd", "github actions", "azure pipelines", "deployment slot",
            "blue-green", "canary", "rollback", "terraform", "bicep", "arm template",
            "release", "container registry", "acr ", "aks ", "service connection",
        ),
        breadcrumb_hints=("devops", "pipeline"),
        advisor_match=(),
        signal_match=(),
    ),
    CategoryDef(
        slug="architecture",
        title="Architecture",
        description="Topology, design patterns, region/SKU decisions, scalability.",
        priority=30,
        keywords=(
            "topology", "architecture", "design pattern", "well-architected",
            "availability zone", "region pair", "vnet peering", "hub and spoke",
            "private link", "load balancer", "front door", "traffic manager",
            "microservice", "monolith", "event-driven",
        ),
        breadcrumb_hints=("architecture", "topology"),
        advisor_match=("HighAvailability",),
        signal_match=(),
    ),
    CategoryDef(
        slug="performance",
        title="Performance",
        description="Throughput, latency, CPU/memory pressure, scaling signals.",
        priority=35,
        keywords=(
            "performance", "latency", "throughput", "p95", "p99", "cpu percent",
            "memory pressure", "throttl", "queue length", "response time",
            "slow query", "dtu", "vcore", "iops",
        ),
        breadcrumb_hints=("performance", "latency", "high memory"),
        advisor_match=("Performance",),
        signal_match=("utilization", "high_memory_pressure"),
    ),
    CategoryDef(
        slug="governance",
        title="Governance",
        description="Resource sprawl, tagging discipline, naming, lifecycle, ownership.",
        priority=40,
        keywords=(
            "governance", "tagging", "tag policy", "naming convention", "sprawl",
            "orphan", "abandoned", "owner missing", "department missing",
            "no_metrics", "not reported", "degraded",
        ),
        breadcrumb_hints=("governance", "degraded", "no telemetry"),
        advisor_match=("OperationalExcellence", "Reliability"),
        signal_match=("degraded_state", "no_metrics"),
    ),
    CategoryDef(
        slug="business",
        title="Business",
        description="Business-domain mapping, application ownership, business unit impact.",
        priority=45,
        keywords=(
            "business unit", "business domain", "application owner", "department",
            "cost center", "revenue impact", "customer impact", "sla",
            "service level agreement",
        ),
        breadcrumb_hints=("business",),
        advisor_match=(),
        signal_match=(),
    ),
    CategoryDef(
        slug="executive_summary",
        title="Executive Summary",
        description="C-level narrative, health score, roadmap, board-ready talking points.",
        priority=5,                       # highest priority — wins over content-level matches
        keywords=(
            "executive summary", "health score", "infrastructure_health_score",
            "key findings", "optimization_roadmap", "this_week", "this_month",
            "this_quarter", "roadmap",
        ),
        breadcrumb_hints=("executive summary", "executive", "health"),
        advisor_match=(),
        signal_match=("executive",),
    ),
)

CATEGORY_BY_SLUG: Final[dict[str, CategoryDef]] = {c.slug: c for c in CATEGORIES}
ALL_SLUGS: Final[tuple[str, ...]] = tuple(c.slug for c in CATEGORIES)

# Fallback when no rule matches
FALLBACK_SLUG: Final[str] = "architecture"


def lookup(slug: str) -> CategoryDef | None:
    return CATEGORY_BY_SLUG.get(slug)
