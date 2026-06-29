"""
SQLAlchemy ORM models for the Enterprise Knowledge Layer.

All three tables live in the same `azscan` schema as the existing 5 operational
tables (configured via :func:`db.schema.get_schema`). They are PURELY ADDITIVE —
no existing model is touched.

Tables
------
resource_relationships         Directed edges between resources (versioned by scan_id)
resource_history               Append-only snapshot of every resource per scan
enterprise_recommendations     Structured 11-dimension recommendation records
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
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.mssql import UNIQUEIDENTIFIER
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from db.models import Base
from db.schema import get_schema


_SCHEMA = get_schema()


# ── resource_relationships ───────────────────────────────────────────────────

class ResourceRelationship(Base):
    """One directed edge between two Azure resources, captured at scan time."""
    __tablename__ = "resource_relationships"
    __table_args__ = (
        UniqueConstraint(
            "scan_id", "source_id", "rel_type", "target_id",
            name="uq_rel_scan_source_rel_target",
        ),
        Index("ix_rel_source", "source_id"),
        Index("ix_rel_target", "target_id"),
        Index("ix_rel_scan", "scan_id"),
        Index("ix_rel_type", "rel_type"),
        {"schema": _SCHEMA} if _SCHEMA else {},
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UNIQUEIDENTIFIER, primary_key=True, default=uuid.uuid4,
    )
    scan_id:      Mapped[str]              = mapped_column(String(64), nullable=False)
    source_id:    Mapped[str]              = mapped_column(String(1024), nullable=False)
    source_type:  Mapped[Optional[str]]    = mapped_column(String(256))
    target_id:    Mapped[str]              = mapped_column(String(1024), nullable=False)
    target_type:  Mapped[Optional[str]]    = mapped_column(String(256))
    rel_type:     Mapped[str]              = mapped_column(String(64), nullable=False)
    properties:   Mapped[Optional[str]]    = mapped_column(Text)        # JSON-encoded
    created_at:   Mapped[datetime]         = mapped_column(
        DateTime(timezone=True), server_default=func.now(),
    )


# ── resource_history ─────────────────────────────────────────────────────────

class ResourceHistory(Base):
    """Append-only snapshot of every resource per scan — never overwrites."""
    __tablename__ = "resource_history"
    __table_args__ = (
        UniqueConstraint("scan_id", "resource_id", name="uq_history_scan_resource"),
        Index("ix_history_resource", "resource_id"),
        Index("ix_history_scan", "scan_id"),
        Index("ix_history_scanned_at", "scanned_at"),
        {"schema": _SCHEMA} if _SCHEMA else {},
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UNIQUEIDENTIFIER, primary_key=True, default=uuid.uuid4,
    )
    scan_id:        Mapped[str]            = mapped_column(String(64), nullable=False)
    resource_id:    Mapped[str]            = mapped_column(String(1024), nullable=False)
    resource_type:  Mapped[Optional[str]]  = mapped_column(String(256))
    name:           Mapped[Optional[str]]  = mapped_column(String(256))
    subscription_id: Mapped[Optional[str]] = mapped_column(String(64))
    resource_group: Mapped[Optional[str]]  = mapped_column(String(256))
    snapshot_json:  Mapped[str]            = mapped_column(Text, nullable=False)  # full row JSON
    business_md_json: Mapped[Optional[str]] = mapped_column(Text)                  # BusinessMetadata
    classification_json: Mapped[Optional[str]] = mapped_column(Text)               # Classification
    scanned_at:     Mapped[datetime]       = mapped_column(
        DateTime(timezone=True), server_default=func.now(),
    )


# ── enterprise_recommendations ───────────────────────────────────────────────

class EnterpriseRecommendationRow(Base):
    """Structured recommendation with all 11 enterprise dimensions."""
    __tablename__ = "enterprise_recommendations"
    __table_args__ = (
        UniqueConstraint("scan_id", "rec_id", name="uq_rec_scan_recid"),
        Index("ix_rec_scan", "scan_id"),
        Index("ix_rec_resource", "resource_id"),
        Index("ix_rec_priority", "priority"),
        Index("ix_rec_category", "category"),
        Index("ix_rec_source", "source"),
        {"schema": _SCHEMA} if _SCHEMA else {},
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UNIQUEIDENTIFIER, primary_key=True, default=uuid.uuid4,
    )
    rec_id:               Mapped[str]               = mapped_column(String(64), nullable=False)
    scan_id:              Mapped[Optional[str]]     = mapped_column(String(64))
    source:               Mapped[str]               = mapped_column(String(32), nullable=False)
    title:                Mapped[str]               = mapped_column(String(512), nullable=False)
    problem:              Mapped[Optional[str]]     = mapped_column(Text)
    resource_id:          Mapped[Optional[str]]     = mapped_column(String(1024))
    resource_name:        Mapped[Optional[str]]     = mapped_column(String(256))
    resource_type:        Mapped[Optional[str]]     = mapped_column(String(256))

    business_impact:      Mapped[Optional[str]]     = mapped_column(String(16))
    technical_impact:     Mapped[Optional[str]]     = mapped_column(String(16))
    cost_impact:          Mapped[Optional[str]]     = mapped_column(String(16))
    security_impact:      Mapped[Optional[str]]     = mapped_column(String(16))
    compliance_impact:    Mapped[Optional[str]]     = mapped_column(String(16))

    implementation_steps_json: Mapped[Optional[str]] = mapped_column(Text)
    rollback_steps_json:       Mapped[Optional[str]] = mapped_column(Text)
    evidence_json:             Mapped[Optional[str]] = mapped_column(Text)

    estimated_monthly_savings_inr: Mapped[Optional[float]] = mapped_column(Float)
    estimated_monthly_savings_usd: Mapped[Optional[float]] = mapped_column(Float)

    priority:             Mapped[Optional[str]]     = mapped_column(String(8))
    category:             Mapped[Optional[str]]     = mapped_column(String(64))
    confidence:           Mapped[Optional[float]]   = mapped_column(Float)
    effort:               Mapped[Optional[str]]     = mapped_column(String(16))
    timeline:             Mapped[Optional[str]]     = mapped_column(String(32))
    tags_json:            Mapped[Optional[str]]     = mapped_column(Text)

    created_at:           Mapped[datetime]          = mapped_column(
        DateTime(timezone=True), server_default=func.now(),
    )


__all__ = [
    "ResourceRelationship",
    "ResourceHistory",
    "EnterpriseRecommendationRow",
]
