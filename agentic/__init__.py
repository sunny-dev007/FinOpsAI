"""
Enterprise Agentic AI Layer
============================
New capabilities (default DISABLED via feature flags):
  - Qdrant vector ingestion of scan reports
  - Hybrid retrieval (vector + Azure AI Search + reranking + compression)
  - MCP Gateway with pluggable adapters (Filesystem, Azure SQL, GitHub, Azure CLI)
  - Planner Agent for tool selection

All modules in this package import lazily so importing `agentic` itself does NOT
load qdrant-client, sentence-transformers, or any new dependency. The existing
scanner / dashboard / chat pipelines are untouched unless feature flags are on.

Feature flags (config/settings.py):
  AGENTIC_ENABLED                   master switch
  QDRANT_ENABLED                    vector store
  MCP_GATEWAY_ENABLED               tool layer
  PLANNER_ENABLED                   reasoning loop
  AGENTIC_AUTO_INGEST_AFTER_SCAN    auto-feed Qdrant after each scan
"""

__all__ = ["VERSION"]
VERSION = "0.1.0"
