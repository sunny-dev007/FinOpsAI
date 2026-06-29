"""
Enterprise Knowledge Layer (Phase 3).

Sits on top of Phase 2's semantic chunks and adds:
  • Document classification (9 enterprise categories)
  • Relationship extraction (Subscription → RG → VM → NIC → IP → NSG → Disk → ...)
  • Business metadata enrichment (env, criticality, owner, department, scores)
  • Structured recommendations with 11 dimensions of impact
  • Versioned scan history (append-only — never overwrite)

Backward compatibility contract:
  • The Phase 2 ingestion pipeline still works unchanged.
  • New payload fields are OPTIONAL and tagged with payload_schema_version=2.
  • Old v1 chunks (no version field) still readable by all downstream code.
  • Three new SQL tables in `azscan` schema; existing 5 tables untouched.
"""

__all__ = ["VERSION", "PAYLOAD_SCHEMA_VERSION"]
VERSION = "0.3.0"
PAYLOAD_SCHEMA_VERSION = 2
