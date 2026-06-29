"""
Pytest configuration — shared fixtures and environment mocking.
"""

from __future__ import annotations

import os
import pytest

# ── Inject minimal env vars so Settings can be instantiated in tests ───────────
os.environ.setdefault("AZURE_TENANT_ID",       "test-tenant-id")
os.environ.setdefault("AZURE_CLIENT_ID",       "test-client-id")
os.environ.setdefault("AZURE_CLIENT_SECRET",   "test-client-secret")
os.environ.setdefault("SQL_SERVER",            "localhost")
os.environ.setdefault("SQL_PASSWORD",          "test-password")
os.environ.setdefault("SQL_DATABASE",          "azure_scanner_test")
os.environ.setdefault("SQL_SCHEMA",            "azscan")
