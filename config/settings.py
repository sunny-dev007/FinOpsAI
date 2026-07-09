"""
Central configuration — loaded from environment / .env file.
All scanner components import from here; nothing reads os.environ directly.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Optional
from urllib.parse import quote_plus

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ── Azure Auth ─────────────────────────────────────────────────────────────
    azure_tenant_id: str = Field(default="", description="Azure Active Directory tenant ID")
    azure_client_id: str = Field(default="", description="Service principal client ID")
    azure_client_secret: str = Field(default="", description="Service principal client secret")
    azure_subscription_id: Optional[str] = Field(
        default=None,
        description="Single subscription to scan; blank = scan all",
    )

    # ── Azure SQL Database ─────────────────────────────────────────────────────
    sql_server: str = Field(default="localhost", description="SQL Server host (no protocol)")
    sql_port: int = Field(default=1433)
    sql_database: str = Field(default="azure_scanner")
    sql_schema: str = Field(
        default="azscan",
        description="Schema for scan tables; isolates app data from dbo on shared databases",
    )
    sql_user: str = Field(default="scanneradmin")
    sql_password: str = Field(default="", description="SQL login password; omit when using managed identity")
    sql_use_managed_identity: bool = Field(
        default=False,
        description="Authenticate to Azure SQL with the App Service managed identity (AAD-only servers)",
    )
    sql_driver: str = Field(default="", description="ODBC driver name; auto-detected if blank")
    sql_pool_size: int = Field(default=10)
    sql_max_overflow: int = Field(default=20)
    sql_encrypt: bool = Field(
        default=True,
        description="Encrypt SQL Server connections (required for Azure SQL)",
    )
    sql_trust_server_certificate: bool = Field(
        default=False,
        description="Trust server certificate without validation",
    )

    @staticmethod
    def _pick_odbc_driver(preferred: str) -> str:
        """Use the first installed SQL Server ODBC driver on this machine."""
        try:
            import pyodbc

            available = pyodbc.drivers()
            if preferred and preferred in available:
                return preferred
            for candidate in (
                "ODBC Driver 18 for SQL Server",
                "ODBC Driver 17 for SQL Server",
                "FreeTDS",
            ):
                if candidate in available:
                    return candidate
        except ImportError:
            pass
        return preferred or "ODBC Driver 18 for SQL Server"

    @property
    def resolved_sql_driver(self) -> str:
        return self._pick_odbc_driver(self.sql_driver)

    @property
    def is_local_sql(self) -> bool:
        return self.sql_server.lower() in {"localhost", "127.0.0.1", "::1"}

    @property
    def _odbc_query(self) -> str:
        driver = quote_plus(self.resolved_sql_driver)
        encrypt = self.sql_encrypt and not self.is_local_sql
        trust_cert = self.sql_trust_server_certificate or self.is_local_sql
        parts = [f"driver={driver}"]
        if encrypt:
            parts.append("Encrypt=yes")
        else:
            parts.append("Encrypt=no")
        if trust_cert:
            parts.append("TrustServerCertificate=yes")
        else:
            parts.append("TrustServerCertificate=no")
        parts.append("Connection+Timeout=30")
        return "&".join(parts)

    @property
    def database_url(self) -> str:
        host = self.sql_server
        if self.sql_port and self.sql_port != 1433:
            host = f"{host}:{self.sql_port}"
        if self.sql_use_managed_identity:
            odbc = (
                f"DRIVER={{{self.resolved_sql_driver}}};"
                f"SERVER={host};"
                f"DATABASE={self.sql_database};"
                "Encrypt=yes;"
                "TrustServerCertificate=no;"
                "Authentication=ActiveDirectoryMsi;"
            )
            return f"mssql+aioodbc:///?odbc_connect={quote_plus(odbc)}"
        user = quote_plus(self.sql_user)
        password = quote_plus(self.sql_password)
        return (
            f"mssql+aioodbc://{user}:{password}@{host}/{self.sql_database}"
            f"?{self._odbc_query}"
        )

    @property
    def database_url_sync(self) -> str:
        host = self.sql_server
        if self.sql_port and self.sql_port != 1433:
            host = f"{host}:{self.sql_port}"
        if self.sql_use_managed_identity:
            odbc = (
                f"DRIVER={{{self.resolved_sql_driver}}};"
                f"SERVER={host};"
                f"DATABASE={self.sql_database};"
                "Encrypt=yes;"
                "TrustServerCertificate=no;"
                "Authentication=ActiveDirectoryMsi;"
            )
            return f"mssql+pyodbc:///?odbc_connect={quote_plus(odbc)}"
        user = quote_plus(self.sql_user)
        password = quote_plus(self.sql_password)
        return (
            f"mssql+pyodbc://{user}:{password}@{host}/{self.sql_database}"
            f"?{self._odbc_query}"
        )

    # ── Scanner Tuning ─────────────────────────────────────────────────────────
    metrics_lookback_days: int = Field(default=30)
    cost_lookback_days: int = Field(default=30)

    max_concurrent_subscriptions: int = Field(default=5)
    max_concurrent_resource_groups: int = Field(default=20)
    max_concurrent_resources: int = Field(default=50)

    page_size: int = Field(default=1000)

    max_retries: int = Field(default=3)
    retry_wait_seconds: float = Field(default=2.0)

    log_level: str = Field(default="INFO")
    output_format: str = Field(default="table")

    # ── AI Analysis ────────────────────────────────────────────────────────────
    openai_api_key: Optional[str] = Field(default=None, description="OpenAI API key")
    openai_api_model: str = Field(default="gpt-4o-mini", description="OpenAI model")
    azure_openai_endpoint: Optional[str] = Field(
        default=None,
        description="Azure OpenAI base URL or full deployment chat/completions URL",
    )
    azure_openai_deployments: Optional[str] = Field(
        default=None,
        description=(
            "Comma-separated Azure deployment list for FinOps chat dropdown. "
            "Format: chat-main:GPT-4.1 Mini,chat-executive:GPT-4.1 or deployment names only"
        ),
    )
    azure_openai_api_version: str = Field(
        default="2024-10-21",
        description="Azure OpenAI API version (GPT-4.1+ needs 2024-10-21 or newer)",
    )
    anthropic_api_key: Optional[str] = Field(
        default=None,
        description="Anthropic API key for FinOps dashboard chat panel",
    )

    # ── Blob Storage (AI report archive) ───────────────────────────────────────
    blob_storage_enabled: bool = Field(
        default=False,
        description="Upload AI scan reports to Azure Blob Storage after each scan",
    )
    blob_storage_account: str = Field(
        default="",
        description="Storage account name (e.g. docstorage7)",
    )
    blob_storage_container: str = Field(
        default="azurescannerreport",
        description="Container for scan report artifacts",
    )
    blob_storage_connection_string: Optional[str] = Field(
        default=None,
        description="Optional connection string; uses DefaultAzureCredential if unset",
    )
    blob_storage_prefix: str = Field(
        default="reports",
        description="Folder prefix inside the container",
    )

    @property
    def blob_storage_configured(self) -> bool:
        has_target = bool(
            self.blob_storage_connection_string
            or self.blob_storage_account
        )
        if not has_target:
            return False
        return self.blob_storage_enabled or bool(self.blob_storage_connection_string)

    @property
    def blob_storage_account_url(self) -> str:
        account = self.blob_storage_account.strip()
        if not account:
            raise ValueError("blob_storage_account is not set")
        return f"https://{account}.blob.core.windows.net"

    # ── Azure AI Search (Free tier — $0/month keyword search) ─────────────────
    ai_search_enabled: bool = Field(
        default=False,
        description="Enable Azure AI Search queries from the dashboard",
    )
    ai_search_endpoint: str = Field(
        default="",
        description="Search service URL, e.g. https://my-search.search.windows.net",
    )
    ai_search_index: str = Field(
        default="scan-reports",
        description="Target index name for scan report Markdown",
    )
    ai_search_indexer: str = Field(
        default="scan-reports-indexer",
        description="Blob indexer name to refresh after publish/scan",
    )
    ai_search_api_key: Optional[str] = Field(
        default=None,
        description="Search admin or query API key (Free tier uses API keys)",
    )
    ai_search_auto_index: bool = Field(
        default=True,
        description="Trigger blob indexer after each successful blob upload",
    )

    @property
    def ai_search_configured(self) -> bool:
        return bool(
            self.ai_search_enabled
            and self.ai_search_endpoint.strip()
            and self.ai_search_api_key
            and self.ai_search_index.strip()
        )

    # ── SharePoint (FinOps report upload via Microsoft Graph) ───────────────────
    sharepoint_enabled: bool = Field(
        default=False,
        description="Enable MSAL + SharePoint upload for PDF/PPTX exports",
    )
    sharepoint_azure_client_id: str = Field(
        default="",
        description="App registration client ID for SharePoint MSAL (falls back to AZURE_CLIENT_ID)",
    )
    sharepoint_azure_tenant_id: str = Field(
        default="",
        description="Tenant ID for SharePoint MSAL login (falls back to AZURE_TENANT_ID)",
    )
    sharepoint_msal_redirect_uri: str = Field(
        default="http://localhost:3000",
        description=(
            "SPA redirect URI registered in Azure AD — must match exactly "
            "(e.g. http://localhost:3000)"
        ),
    )
    sharepoint_site_url: str = Field(
        default="",
        description="SharePoint site URL, e.g. https://contoso.sharepoint.com/sites/FinOps",
    )
    sharepoint_folder_path: str = Field(
        default="FinOps Reports",
        description="Folder under the site default library (Shared Documents); omit library name",
    )
    sharepoint_group_object_id: str = Field(
        default="",
        description="Azure AD group object ID — user must be a member to upload",
    )
    sharepoint_require_group_membership: bool = Field(
        default=True,
        description="When true, block upload if user is not in sharepoint_group_object_id",
    )
    sharepoint_group_check_strict: bool = Field(
        default=False,
        description="When false, allow upload if group membership cannot be verified",
    )

    @property
    def sharepoint_msal_client_id(self) -> str:
        return (self.sharepoint_azure_client_id or self.azure_client_id or "").strip()

    @property
    def sharepoint_msal_tenant_id(self) -> str:
        return (self.sharepoint_azure_tenant_id or self.azure_tenant_id or "").strip()

    @property
    def sharepoint_config_status(self) -> dict[str, str]:
        """Why SharePoint UI is hidden — safe to expose in API (no secrets)."""
        if not self.sharepoint_enabled:
            return {"state": "disabled", "message": "Set SHAREPOINT_ENABLED=true in .env"}
        if not self.sharepoint_msal_client_id:
            return {
                "state": "missing_client",
                "message": "Set SHAREPOINT_AZURE_CLIENT_ID (app registration for MSAL)",
            }
        if not self.sharepoint_msal_tenant_id:
            return {
                "state": "missing_tenant",
                "message": "Set SHAREPOINT_AZURE_TENANT_ID (Ascendion directory tenant)",
            }
        if not self.sharepoint_site_url.strip():
            return {"state": "missing_site", "message": "Set SHAREPOINT_SITE_URL"}
        return {"state": "ready", "message": ""}

    @property
    def sharepoint_configured(self) -> bool:
        return self.sharepoint_config_status["state"] == "ready"

    @property
    def sharepoint_graph_scopes(self) -> list[str]:
        scopes = [
            "User.Read",
            "Sites.ReadWrite.All",
            "Files.ReadWrite.All",
        ]
        if self.sharepoint_group_object_id:
            scopes.append("GroupMember.Read.All")
        return scopes

    # ── Agentic AI Layer (Phase 1-5 feature flags — ALL DEFAULT OFF) ──────────
    # Master switch — when False, every /api/agentic/* endpoint short-circuits.
    agentic_enabled: bool = Field(
        default=False,
        description="Master switch for the agentic AI layer (ingestion + retrieval + MCP + planner)",
    )
    agentic_auto_ingest_after_scan: bool = Field(
        default=False,
        description="Auto-trigger Qdrant ingestion after each successful scan_report.generate_scan_report",
    )
    knowledge_auto_build_after_ingest: bool = Field(
        default=False,
        description=(
            "After Qdrant ingestion completes, run the Enterprise Knowledge Layer "
            "pipeline (classifier + relationships + business metadata + recommendations + history)"
        ),
    )

    # ── Qdrant (vector store) ─────────────────────────────────────────────────
    qdrant_enabled: bool = Field(default=False)
    qdrant_url: str = Field(
        default="",
        description="Qdrant base URL, e.g. https://my-cluster.qdrant.io or http://localhost:6333",
    )
    qdrant_api_key: Optional[str] = Field(
        default=None,
        description="Qdrant Cloud API key; not required for self-hosted instances",
    )
    qdrant_collection: str = Field(
        default="finops_scan_reports",
        description="Collection name for scan-report chunks",
    )
    qdrant_vector_size: int = Field(
        default=1536,
        description="Embedding dimensionality (1536 for text-embedding-3-small, 3072 for -large)",
    )
    qdrant_distance: str = Field(
        default="Cosine",
        description="Distance metric: Cosine | Dot | Euclid",
    )

    # ── Embeddings ────────────────────────────────────────────────────────────
    embeddings_provider: str = Field(
        default="auto",
        description="auto | azure_openai | openai | fastembed",
    )
    embeddings_model: str = Field(
        default="text-embedding-3-small",
        description="Embedding deployment / model name",
    )
    azure_openai_embedding_endpoint: Optional[str] = Field(
        default=None,
        description=(
            "Full Azure OpenAI embeddings endpoint, e.g. "
            "https://<resource>.openai.azure.com/openai/deployments/<deployment>"
            "/embeddings?api-version=2024-02-15-preview"
        ),
    )

    # ── MCP Gateway ───────────────────────────────────────────────────────────
    mcp_gateway_enabled: bool = Field(default=False)
    mcp_enabled_adapters: str = Field(
        default="filesystem,azure_sql,github,azure_cli",
        description="Comma-separated list of adapters to register at startup",
    )
    # Filesystem adapter sandbox
    mcp_filesystem_root: str = Field(
        default="scan_exports",
        description="Sandbox root (relative to project root) for filesystem MCP adapter",
    )
    # GitHub adapter
    github_token: Optional[str] = Field(
        default=None,
        description="GitHub PAT for the GitHub MCP adapter",
    )
    github_default_repo: str = Field(
        default="",
        description="Default owner/repo for GitHub adapter actions",
    )
    # Azure CLI adapter
    mcp_azure_cli_allowlist: str = Field(
        default="account,group,resource,monitor,storage,sql,advisor",
        description="Comma-separated `az` top-level command allowlist for safety",
    )
    mcp_invoke_timeout_seconds: int = Field(
        default=60,
        description="Per-tool invoke timeout for MCP Gateway",
    )
    mcp_max_retries: int = Field(
        default=2,
        description="Retry count for transient MCP invoke failures",
    )

    # ── Planner Agent (Phase 5 — orchestrates retrieval via MCP Gateway) ───────
    planner_enabled: bool = Field(default=False)
    planner_max_steps: int = Field(
        default=6,
        description="Maximum planner iterations (reserved for future tool loops)",
    )
    planner_default_provider: str = Field(
        default="azure_openai",
        description="Default LLM provider for planner answers: anthropic | azure_openai | openai",
    )
    planner_max_parallel_tasks: int = Field(
        default=8,
        description="Max concurrent retrieval tasks in the planner task graph",
    )
    planner_subquery_enabled: bool = Field(
        default=True,
        description="Spawn sub-queries for secondary classified domains",
    )
    planner_max_subqueries: int = Field(
        default=2,
        description="Max secondary-domain sub-queries per plan",
    )

    # ── Hybrid Retrieval Engine (Phase 4 — ALL DEFAULT OFF) ───────────────────
    retrieval_enabled: bool = Field(
        default=False,
        description="Enable Enterprise Hybrid Retrieval (POST /api/agentic/retrieve)",
    )
    retrieval_keyword_enabled: bool = Field(
        default=True,
        description="Include Azure AI Search keyword leg when configured",
    )
    retrieval_sql_enabled: bool = Field(
        default=True,
        description="Include Azure SQL structured search leg",
    )
    retrieval_graph_enabled: bool = Field(
        default=True,
        description="Include knowledge-graph expansion leg",
    )
    retrieval_rerank_enabled: bool = Field(
        default=True,
        description="Apply fastembed cross-encoder reranking after RRF",
    )
    retrieval_generate_answer_enabled: bool = Field(
        default=False,
        description="Allow optional LLM answer generation on retrieve requests",
    )
    retrieval_vector_top_k: int = Field(default=15, description="Vector ANN top-K")
    retrieval_keyword_top_k: int = Field(default=8, description="Keyword search top-K")
    retrieval_sql_top_k: int = Field(default=10, description="SQL search top-K")
    retrieval_rerank_top_n: int = Field(default=12, description="Hits kept after reranking")
    retrieval_rrf_k: int = Field(default=60, description="RRF constant k")
    retrieval_max_context_tokens: int = Field(default=6000, description="Default compression budget")
    retrieval_rerank_model: str = Field(
        default="BAAI/bge-reranker-base",
        description="fastembed cross-encoder model for reranking",
    )
    retrieval_llm_provider: str = Field(
        default="azure_openai",
        description="Default LLM for optional answer generation: anthropic | azure_openai | openai",
    )

    # ── Enterprise Recommendation Engine (Phase 7 — ALL DEFAULT OFF) ────────────
    recommendations_enabled: bool = Field(
        default=False,
        description="Enable business recommendation engine APIs and optional pipeline hooks",
    )
    recommendations_max_per_run: int = Field(
        default=50,
        description="Max recommendations returned per engine run",
    )
    recommendations_min_confidence: float = Field(
        default=0.3,
        description="Minimum confidence threshold for included recommendations",
    )
    recommendations_inr_to_usd: float = Field(
        default=1 / 83.5,
        description="INR to USD conversion rate for ROI calculations",
    )
    recommendations_auto_attach_planner: bool = Field(
        default=False,
        description="Automatically attach recommendations to planner run output",
    )
    recommendations_auto_attach_retrieval: bool = Field(
        default=False,
        description="Automatically attach recommendations to retrieval run output",
    )

    # ── Continuous Intelligence Engine (Phase 8 — ALL DEFAULT OFF) ──────────────
    intelligence_enabled: bool = Field(
        default=False,
        description="Enable Continuous Intelligence Engine APIs",
    )
    intelligence_trend_max_scans: int = Field(
        default=24,
        description="Max scan snapshots in trend analysis window",
    )
    intelligence_auto_capture_snapshot: bool = Field(
        default=False,
        description="Auto-capture snapshot after knowledge pipeline (future hook)",
    )

    @field_validator("log_level")
    @classmethod
    def validate_log_level(cls, v: str) -> str:
        allowed = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
        upper = v.upper()
        if upper not in allowed:
            raise ValueError(f"log_level must be one of {allowed}")
        return upper

    @field_validator("output_format")
    @classmethod
    def validate_output_format(cls, v: str) -> str:
        allowed = {"table", "json", "csv"}
        lower = v.lower()
        if lower not in allowed:
            raise ValueError(f"output_format must be one of {allowed}")
        return lower


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return singleton Settings instance (cached after first call)."""
    return Settings()  # type: ignore[call-arg]
