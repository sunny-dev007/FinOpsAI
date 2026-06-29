"""
Phase 6 (Enterprise MCP Gateway) tests — no network required.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from agentic.mcp.gateway import MCPGateway, get_gateway, reset_gateway
from agentic.mcp.metrics import global_metrics, reset_metrics
from agentic.mcp.models import ToolInvokeRequest
from agentic.mcp.registry import ToolRegistry, reset_registry
from agentic.retrieval.models import RetrievalHit


@pytest.fixture(autouse=True)
def _reset_mcp_singletons():
    reset_registry()
    reset_gateway()
    reset_metrics()
    yield
    reset_registry()
    reset_gateway()
    reset_metrics()


class TestToolRegistry:
    def test_lists_retrieval_tools(self):
        from agentic.mcp.registry import get_registry
        reg = get_registry()
        names = {t.name for t in reg.list_tools(enabled_adapters=set())}
        assert "retrieval.vector" in names
        assert "retrieval.graph" in names

    def test_register_custom_tool(self):
        reg = ToolRegistry()

        async def _echo(args):
            return args

        reg.register_custom("terraform.plan", _echo)
        tools = reg.list_tools(enabled_adapters=set())
        assert any(t.name == "terraform.plan" for t in tools)


class TestMCPGateway:
    @pytest.mark.asyncio
    async def test_retrieval_invoke_works_when_gateway_disabled(self, monkeypatch):
        class _Stub:
            mcp_gateway_enabled = False
            mcp_enabled_adapters = ""
            mcp_max_retries = 0
            mcp_invoke_timeout_seconds = 30

        monkeypatch.setattr("agentic.mcp.gateway.get_settings", lambda: _Stub())

        fake_hit = RetrievalHit(hit_id="h1", source="vector", text="evidence", score=0.8)

        with patch(
            "agentic.mcp.retrieval_tools.vector_search",
            AsyncMock(return_value=[fake_hit]),
        ):
            gw = MCPGateway()
            result = await gw.invoke("retrieval.vector", {"query": "cost drivers"})

        assert result.success is True
        assert isinstance(result.output, list)
        assert result.output[0]["hit_id"] == "h1"

    @pytest.mark.asyncio
    async def test_external_tool_blocked_when_disabled(self, monkeypatch):
        class _Stub:
            mcp_gateway_enabled = False
            mcp_enabled_adapters = "filesystem"
            mcp_max_retries = 0
            mcp_invoke_timeout_seconds = 30

        monkeypatch.setattr("agentic.mcp.gateway.get_settings", lambda: _Stub())
        gw = MCPGateway()
        result = await gw.invoke("filesystem.list", {})
        assert result.success is False
        assert "MCP_GATEWAY_ENABLED" in (result.error or "")

    @pytest.mark.asyncio
    async def test_filesystem_list_sandboxed(self, monkeypatch, tmp_path):
        class _Stub:
            mcp_gateway_enabled = True
            mcp_enabled_adapters = "filesystem"
            mcp_max_retries = 0
            mcp_invoke_timeout_seconds = 30
            mcp_filesystem_root = str(tmp_path.name)

        monkeypatch.setattr("agentic.mcp.gateway.get_settings", lambda: _Stub())
        monkeypatch.setattr("agentic.mcp.adapters.filesystem.get_settings", lambda: _Stub())
        monkeypatch.setattr(
            "agentic.mcp.adapters.filesystem._PROJECT_ROOT",
            tmp_path.parent,
        )
        (tmp_path / "report.md").write_text("# scan", encoding="utf-8")

        gw = MCPGateway()
        result = await gw.invoke("filesystem.list", {"path": "."})
        assert result.success is True
        names = {item["name"] for item in result.output}
        assert "report.md" in names


class TestToolInvokeRequest:
    def test_from_body_accepts_params_alias(self):
        req = ToolInvokeRequest.from_body({"tool": "retrieval.sql", "params": {"query": "x"}})
        assert req.tool == "retrieval.sql"
        assert req.arguments["query"] == "x"

    def test_missing_tool_raises(self):
        with pytest.raises(ValueError, match="tool is required"):
            ToolInvokeRequest.from_body({})


class TestMetrics:
    @pytest.mark.asyncio
    async def test_records_success(self, monkeypatch):
        class _Stub:
            mcp_gateway_enabled = False
            mcp_enabled_adapters = ""
            mcp_max_retries = 0
            mcp_invoke_timeout_seconds = 30

        monkeypatch.setattr("agentic.mcp.gateway.get_settings", lambda: _Stub())
        with patch(
            "agentic.mcp.retrieval_tools.vector_search",
            AsyncMock(return_value=[]),
        ):
            await get_gateway().invoke("retrieval.vector", {"query": "test"})
        m = global_metrics()
        assert m["invocations_total"] >= 1
        assert m["invocations_success"] >= 1


@pytest.fixture(scope="module")
def client():
    from fastapi.testclient import TestClient
    from web.app import app
    return TestClient(app)


class TestMCPEndpoints:
    def test_tools_503_when_agentic_off(self, client, monkeypatch):
        from config.settings import get_settings
        get_settings.cache_clear()
        monkeypatch.setenv("AGENTIC_ENABLED", "false")
        r = client.get("/api/agentic/mcp/tools")
        assert r.status_code == 503
        get_settings.cache_clear()

    def test_health_always_200(self, client):
        r = client.get("/api/agentic/mcp/health")
        assert r.status_code == 200
        body = r.json()
        assert "mcp_gateway" in body
        assert "cumulative_metrics" in body

    def test_invoke_retrieval_when_agentic_on(self, client, monkeypatch):
        from config.settings import get_settings

        get_settings.cache_clear()
        monkeypatch.setenv("AGENTIC_ENABLED", "true")
        monkeypatch.setenv("MCP_GATEWAY_ENABLED", "false")

        with patch(
            "agentic.mcp.retrieval_tools.vector_search",
            AsyncMock(return_value=[
                RetrievalHit(hit_id="x", source="vector", text="t", score=1.0),
            ]),
        ):
            r = client.post(
                "/api/agentic/mcp/invoke",
                json={"tool": "retrieval.vector", "arguments": {"query": "idle vms"}},
            )
        assert r.status_code == 200
        assert r.json()["success"] is True
        get_settings.cache_clear()


class TestPlannerGatewayIntegration:
    @pytest.mark.asyncio
    async def test_retrieve_leg_uses_gateway(self, monkeypatch):
        from agentic.planner.models import PlannerRequest
        from agentic.planner.pipeline import run_planner

        mock_hit = RetrievalHit(hit_id="g1", source="sql", text="cost row", score=0.7)

        async def fake_invoke(tool, args):
            from agentic.mcp.models import ToolInvokeResult
            return ToolInvokeResult(
                tool=tool, success=True, output=[mock_hit.to_dict()], adapter="retrieval",
            )

        with patch("agentic.planner.pipeline.get_gateway") as mock_gw, \
             patch("agentic.planner.pipeline.execute_plan", AsyncMock()) as mock_exec:

            mock_gw.return_value.invoke = AsyncMock(side_effect=fake_invoke)

            async def fake_execute(graph, handlers, **kw):
                for t in graph.tasks.values():
                    cap = t.capability
                    if cap.startswith("retrieve_") and cap in handlers:
                        await handlers[cap](t)

            mock_exec.side_effect = fake_execute

            req = PlannerRequest(query="Top SQL spend?", rerank=False, compress=False)
            await run_planner(req)

        assert mock_gw.return_value.invoke.await_count >= 1
