"""
SQLAlchemy ORM models for all five output tables.

Tables
------
resource_groups          — Every Azure resource group with location + tags
resource_inventory       — Every Azure resource with full metadata
resource_metrics         — Azure Monitor utilization data per resource
resource_costs           — Azure Cost Management billing data
resource_recommendations — Azure Advisor recommendations
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import (
    DateTime,
    Float,
    Index,
    Integer,
    JSON,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.mssql import UNIQUEIDENTIFIER
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.sql import func


class Base(DeclarativeBase):
    pass


# ── resource_groups ────────────────────────────────────────────────────────────

class ResourceGroup(Base):
    """One row per Azure resource group across all subscriptions."""

    __tablename__ = "resource_groups"

    id: Mapped[uuid.UUID] = mapped_column(
        UNIQUEIDENTIFIER, primary_key=True, default=uuid.uuid4
    )

    # Identity
    resource_group_id: Mapped[str] = mapped_column(String(1024), nullable=False)
    name: Mapped[str] = mapped_column(String(256), nullable=False)

    # Placement
    subscription_id: Mapped[str] = mapped_column(String(64), nullable=False)
    subscription_name: Mapped[Optional[str]] = mapped_column(String(256))
    location: Mapped[str] = mapped_column(String(64), nullable=False)

    # State
    provisioning_state: Mapped[Optional[str]] = mapped_column(String(64))

    # Managed-by (set when RG is owned by another Azure service, e.g. AKS)
    managed_by: Mapped[Optional[str]] = mapped_column(String(1024))

    # Tags
    tags: Mapped[Optional[dict]] = mapped_column(JSON)

    # Resource count (populated after inventory scan)
    resource_count: Mapped[Optional[int]] = mapped_column(Integer)

    # Audit
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    last_scanned_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (
        UniqueConstraint("resource_group_id", name="uq_resource_groups_id"),
        Index("ix_rg_subscription", "subscription_id"),
        Index("ix_rg_location", "location"),
        Index("ix_rg_name", "name"),
        Index("ix_rg_scanned", "last_scanned_at"),
    )

    def __repr__(self) -> str:
        return f"<ResourceGroup {self.name} ({self.subscription_id})>"


# ── resource_inventory ─────────────────────────────────────────────────────────

class ResourceInventory(Base):
    """One row per Azure resource, refreshed on every scan."""

    __tablename__ = "resource_inventory"

    id: Mapped[uuid.UUID] = mapped_column(
        UNIQUEIDENTIFIER, primary_key=True, default=uuid.uuid4
    )

    # Identity
    resource_id: Mapped[str] = mapped_column(String(1024), nullable=False)
    name: Mapped[str] = mapped_column(String(256), nullable=False)
    resource_type: Mapped[str] = mapped_column(String(256), nullable=False)
    kind: Mapped[Optional[str]] = mapped_column(String(128))

    # Placement
    subscription_id: Mapped[str] = mapped_column(String(64), nullable=False)
    subscription_name: Mapped[Optional[str]] = mapped_column(String(256))
    resource_group: Mapped[str] = mapped_column(String(256), nullable=False)
    location: Mapped[str] = mapped_column(String(64), nullable=False)

    # SKU / tier
    sku_name: Mapped[Optional[str]] = mapped_column(String(128))
    sku_tier: Mapped[Optional[str]] = mapped_column(String(128))
    sku_size: Mapped[Optional[str]] = mapped_column(String(128))
    sku_family: Mapped[Optional[str]] = mapped_column(String(64))
    sku_capacity: Mapped[Optional[int]] = mapped_column(Integer)

    # State
    provisioning_state: Mapped[Optional[str]] = mapped_column(String(64))
    power_state: Mapped[Optional[str]] = mapped_column(String(64))

    # Tags (arbitrary key-value)
    tags: Mapped[Optional[dict]] = mapped_column(JSON)

    # Full raw payload from Resource Graph
    raw_properties: Mapped[Optional[dict]] = mapped_column(JSON)

    # Audit
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    last_scanned_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (
        UniqueConstraint("resource_id", name="uq_resource_inventory_resource_id"),
        Index("ix_inventory_subscription", "subscription_id"),
        Index("ix_inventory_resource_group", "subscription_id", "resource_group"),
        Index("ix_inventory_type", "resource_type"),
        Index("ix_inventory_location", "location"),
        Index("ix_inventory_scanned", "last_scanned_at"),
    )

    def __repr__(self) -> str:
        return f"<ResourceInventory {self.name} ({self.resource_type})>"


# ── resource_metrics ───────────────────────────────────────────────────────────

class ResourceMetrics(Base):
    """
    Azure Monitor utilization metrics per resource per collection window.

    Multiple rows per resource are expected — one per (metric_name, window_days).
    """

    __tablename__ = "resource_metrics"

    id: Mapped[uuid.UUID] = mapped_column(
        UNIQUEIDENTIFIER, primary_key=True, default=uuid.uuid4
    )

    resource_id: Mapped[str] = mapped_column(String(1024), nullable=False)
    subscription_id: Mapped[str] = mapped_column(String(64), nullable=False)
    resource_group: Mapped[str] = mapped_column(String(256), nullable=False)
    resource_type: Mapped[str] = mapped_column(String(256), nullable=False)
    resource_name: Mapped[str] = mapped_column(String(256), nullable=False)

    # Metric identity
    metric_name: Mapped[str] = mapped_column(String(128), nullable=False)
    metric_namespace: Mapped[Optional[str]] = mapped_column(String(256))
    unit: Mapped[Optional[str]] = mapped_column(String(64))

    # Observation window
    window_days: Mapped[int] = mapped_column(Integer, nullable=False)
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    window_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    aggregation_interval: Mapped[Optional[str]] = mapped_column(String(16))  # PT1H, PT6H …

    # Statistics
    avg_value: Mapped[Optional[float]] = mapped_column(Float)
    min_value: Mapped[Optional[float]] = mapped_column(Float)
    max_value: Mapped[Optional[float]] = mapped_column(Float)
    p95_value: Mapped[Optional[float]] = mapped_column(Float)
    total_value: Mapped[Optional[float]] = mapped_column(Float)
    data_points: Mapped[Optional[int]] = mapped_column(Integer)

    # Raw time-series (compact)
    timeseries_json: Mapped[Optional[dict]] = mapped_column(JSON)

    collected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    __table_args__ = (
        Index("ix_metrics_resource_id", "resource_id"),
        Index("ix_metrics_subscription", "subscription_id"),
        Index("ix_metrics_name_window", "metric_name", "window_days"),
        Index("ix_metrics_collected", "collected_at"),
        UniqueConstraint(
            "resource_id", "metric_name", "window_days", "window_start",
            name="uq_metrics_resource_metric_window",
        ),
    )


# ── resource_costs ─────────────────────────────────────────────────────────────

class ResourceCosts(Base):
    """
    Azure Cost Management actual billed costs per resource per billing month.
    """

    __tablename__ = "resource_costs"

    id: Mapped[uuid.UUID] = mapped_column(
        UNIQUEIDENTIFIER, primary_key=True, default=uuid.uuid4
    )

    resource_id: Mapped[str] = mapped_column(String(1024), nullable=False)
    resource_name: Mapped[str] = mapped_column(String(256), nullable=False)
    resource_type: Mapped[str] = mapped_column(String(256), nullable=False)
    subscription_id: Mapped[str] = mapped_column(String(64), nullable=False)
    resource_group: Mapped[str] = mapped_column(String(256), nullable=False)

    # Billing period
    billing_month: Mapped[str] = mapped_column(String(7), nullable=False)  # YYYY-MM
    billing_period_start: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    billing_period_end: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))

    # Service breakdown
    service_name: Mapped[Optional[str]] = mapped_column(String(256))
    meter_name: Mapped[Optional[str]] = mapped_column(String(256))
    meter_category: Mapped[Optional[str]] = mapped_column(String(128))
    meter_subcategory: Mapped[Optional[str]] = mapped_column(String(128))

    # Cost figures
    cost_inr: Mapped[Optional[float]] = mapped_column(Numeric(18, 6))
    cost_usd: Mapped[Optional[float]] = mapped_column(Numeric(18, 6))
    currency: Mapped[Optional[str]] = mapped_column(String(8))

    # Quantity
    usage_quantity: Mapped[Optional[float]] = mapped_column(Float)
    usage_unit: Mapped[Optional[str]] = mapped_column(String(64))

    collected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint(
            "resource_id", "billing_month", "meter_name",
            name="uq_costs_resource_month_meter",
        ),
        Index("ix_costs_subscription", "subscription_id"),
        Index("ix_costs_resource_group", "subscription_id", "resource_group"),
        Index("ix_costs_billing_month", "billing_month"),
        Index("ix_costs_service", "service_name"),
        Index("ix_costs_collected", "collected_at"),
    )


# ── resource_recommendations ───────────────────────────────────────────────────

class ResourceRecommendations(Base):
    """
    Azure Advisor recommendations — one row per recommendation.
    """

    __tablename__ = "resource_recommendations"

    id: Mapped[uuid.UUID] = mapped_column(
        UNIQUEIDENTIFIER, primary_key=True, default=uuid.uuid4
    )

    # Advisor identity
    recommendation_id: Mapped[str] = mapped_column(String(1024), nullable=False)
    name: Mapped[Optional[str]] = mapped_column(String(512))

    subscription_id: Mapped[str] = mapped_column(String(64), nullable=False)
    resource_group: Mapped[Optional[str]] = mapped_column(String(256))
    resource_id: Mapped[Optional[str]] = mapped_column(String(1024))
    resource_name: Mapped[Optional[str]] = mapped_column(String(256))
    resource_type: Mapped[Optional[str]] = mapped_column(String(256))

    # Recommendation detail
    category: Mapped[Optional[str]] = mapped_column(String(64))    # Cost, Security, etc.
    impact: Mapped[Optional[str]] = mapped_column(String(32))      # High, Medium, Low
    short_description: Mapped[Optional[str]] = mapped_column(Text)
    problem: Mapped[Optional[str]] = mapped_column(Text)
    solution: Mapped[Optional[str]] = mapped_column(Text)

    # Potential savings (Advisor sometimes provides these)
    savings_amount: Mapped[Optional[float]] = mapped_column(Numeric(18, 4))
    savings_currency: Mapped[Optional[str]] = mapped_column(String(8))
    savings_frequency: Mapped[Optional[str]] = mapped_column(String(32))  # Monthly, Annual

    # Status
    risk: Mapped[Optional[str]] = mapped_column(String(64))
    action_link: Mapped[Optional[str]] = mapped_column(Text)
    recommendation_type_id: Mapped[Optional[str]] = mapped_column(String(256))

    # Timestamps from Advisor
    last_updated: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    generated_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    suppressed_until: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))

    # Raw payload
    extended_properties: Mapped[Optional[dict]] = mapped_column(JSON)

    collected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint("recommendation_id", name="uq_recommendations_id"),
        Index("ix_rec_subscription", "subscription_id"),
        Index("ix_rec_resource_id", "resource_id"),
        Index("ix_rec_category", "category"),
        Index("ix_rec_impact", "impact"),
        Index("ix_rec_collected", "collected_at"),
    )


# ── scan_report_index (lightweight blob references) ────────────────────────────

class ScanReportIndex(Base):
    """
    Index of AI scan reports stored in Blob Storage.

    SQL holds metadata + pointers only; full payloads live in blob.
    """

    __tablename__ = "scan_report_index"

    scan_id: Mapped[str] = mapped_column(String(64), primary_key=True)

    subscription_ids: Mapped[dict] = mapped_column(JSON, nullable=False)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    signals_summary: Mapped[Optional[dict]] = mapped_column(JSON)
    blob_container: Mapped[str] = mapped_column(String(128), nullable=False)
    blob_prefix: Mapped[str] = mapped_column(String(512), nullable=False)
    manifest_path: Mapped[str] = mapped_column(String(512), nullable=False)
    artifact_paths: Mapped[Optional[dict]] = mapped_column(JSON)
    elapsed_seconds: Mapped[Optional[float]] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="complete")

    __table_args__ = (
        Index("ix_scan_report_generated", "generated_at"),
    )
