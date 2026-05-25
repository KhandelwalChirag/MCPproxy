from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from mcpfilter.sdk.client import MCPFilterClient
from mcpfilter.sdk.exceptions import (
    AuthenticationError,
    ConnectionError,
    MCPFilterError,
    NotFoundError,
    ServerError,
)
from mcpfilter.sdk.filter import ToolFilter
from mcpfilter.sdk.models import (
    HealthResponse,
    ServerResponse,
    SessionResponse,
    SyncResponse,
    ToolResponse,
    UsageStats,
)


class TestMCPFilterClient:
    @pytest.fixture
    def client(self):
        return MCPFilterClient(base_url="http://localhost:3002", api_key="test-key")

    @pytest.mark.asyncio
    async def test_client_initialization(self):
        client = MCPFilterClient()
        assert client.base_url == "http://localhost:3002"
        assert client.api_key is None

        client_with_key = MCPFilterClient(api_key="my-key")
        assert client_with_key.api_key == "my-key"

    @pytest.mark.asyncio
    async def test_client_url_normalization(self):
        client = MCPFilterClient(base_url="http://localhost:3002/")
        assert client.base_url == "http://localhost:3002"

    @pytest.mark.asyncio
    async def test_handle_response_401(self, client):
        mock_response = MagicMock()
        mock_response.status_code = 401
        mock_response.json.return_value = {"detail": "Unauthorized"}

        with pytest.raises(AuthenticationError, match="Invalid or missing API key"):
            client._handle_response(mock_response)

    @pytest.mark.asyncio
    async def test_handle_response_404(self, client):
        mock_response = MagicMock()
        mock_response.status_code = 404
        mock_response.json.return_value = {"detail": "Not found"}

        with pytest.raises(NotFoundError, match="Not found"):
            client._handle_response(mock_response)

    @pytest.mark.asyncio
    async def test_handle_response_500(self, client):
        mock_response = MagicMock()
        mock_response.status_code = 500
        mock_response.json.return_value = {"detail": "Internal error"}

        with pytest.raises(ServerError) as exc_info:
            client._handle_response(mock_response)
        assert exc_info.value.status_code == 500

    @pytest.mark.asyncio
    async def test_handle_response_success(self, client):
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {"status": "ok"}

        result = client._handle_response(mock_response)
        assert result == {"status": "ok"}

    @pytest.mark.asyncio
    async def test_register_server(self, client):
        mock_response_data = {
            "id": "srv-1",
            "name": "filesystem",
            "transport_type": "stdio",
            "health_status": "healthy",
            "tool_count": 5,
            "last_sync_at": None,
            "enabled": True,
        }

        with patch.object(client, "_get_client", new_callable=AsyncMock) as mock_get:
            mock_client = AsyncMock()
            mock_response = MagicMock()
            mock_response.status_code = 200
            mock_response.json.return_value = mock_response_data
            mock_client.post = AsyncMock(return_value=mock_response)
            mock_get.return_value = mock_client

            result = await client.register_server(
                name="filesystem",
                transport_type="stdio",
                command="npx",
                args=["-y", "@modelcontextprotocol/server-filesystem"],
            )

            assert isinstance(result, ServerResponse)
            assert result.name == "filesystem"
            assert result.transport_type == "stdio"

    @pytest.mark.asyncio
    async def test_list_tools(self, client):
        mock_response_data = {
            "tools": [
                {
                    "id": "tool-1",
                    "name": "read_file",
                    "server_id": "srv-1",
                    "description": "Read a file",
                    "domain": "filesystem",
                    "tags": [],
                    "always_on": False,
                    "blacklisted": False,
                    "usage_count": 10,
                    "last_used_at": None,
                }
            ]
        }

        with patch.object(client, "_get_client", new_callable=AsyncMock) as mock_get:
            mock_client = AsyncMock()
            mock_response = MagicMock()
            mock_response.status_code = 200
            mock_response.json.return_value = mock_response_data
            mock_client.get = AsyncMock(return_value=mock_response)
            mock_get.return_value = mock_client

            tools = await client.list_tools(server_id="srv-1")

            assert len(tools) == 1
            assert tools[0].name == "read_file"
            assert tools[0].domain == "filesystem"

    @pytest.mark.asyncio
    async def test_list_sessions(self, client):
        mock_response_data = {
            "sessions": [
                {
                    "id": "sess-1",
                    "agent_id": "agent-1",
                    "task_intent": "read files",
                    "taxonomy": None,
                    "phase": "exploration",
                    "turn_count": 3,
                    "tool_count": 5,
                    "created_at": "2024-01-01T00:00:00",
                    "last_activity_at": "2024-01-01T00:01:00",
                    "ended_at": None,
                }
            ]
        }

        with patch.object(client, "_get_client", new_callable=AsyncMock) as mock_get:
            mock_client = AsyncMock()
            mock_response = MagicMock()
            mock_response.status_code = 200
            mock_response.json.return_value = mock_response_data
            mock_client.get = AsyncMock(return_value=mock_response)
            mock_get.return_value = mock_client

            sessions = await client.list_sessions(active_only=True)

            assert len(sessions) == 1
            assert sessions[0].agent_id == "agent-1"

    @pytest.mark.asyncio
    async def test_health(self, client):
        mock_response_data = {
            "status": "healthy",
            "version": "0.1.0",
            "components": {"database": "ok", "cache": "ok", "vector_store": "ok"},
        }

        with patch.object(client, "_get_client", new_callable=AsyncMock) as mock_get:
            mock_client = AsyncMock()
            mock_response = MagicMock()
            mock_response.status_code = 200
            mock_response.json.return_value = mock_response_data
            mock_client.get = AsyncMock(return_value=mock_response)
            mock_get.return_value = mock_client

            health = await client.health()

            assert isinstance(health, HealthResponse)
            assert health.status == "healthy"

    @pytest.mark.asyncio
    async def test_get_analytics(self, client):
        mock_response_data = {
            "total_tool_calls": 100,
            "unique_tools_used": 15,
            "tools_never_called": 5,
            "top_tools": [{"tool_name": "read_file", "call_count": 50}],
            "least_used_tools": [{"tool_name": "delete_file", "call_count": 1}],
        }

        with patch.object(client, "_get_client", new_callable=AsyncMock) as mock_get:
            mock_client = AsyncMock()
            mock_response = MagicMock()
            mock_response.status_code = 200
            mock_response.json.return_value = mock_response_data
            mock_client.get = AsyncMock(return_value=mock_response)
            mock_get.return_value = mock_client

            stats = await client.get_analytics(start_date="2024-01-01")

            assert isinstance(stats, UsageStats)
            assert stats.total_tool_calls == 100

    @pytest.mark.asyncio
    async def test_async_context_manager(self):
        with patch.object(MCPFilterClient, "_get_client", new_callable=AsyncMock):
            async with MCPFilterClient() as client:
                assert isinstance(client, MCPFilterClient)

    @pytest.mark.asyncio
    async def test_close(self, client):
        mock_client = AsyncMock()
        mock_client.is_closed = False
        client._client = mock_client

        await client.close()
        mock_client.aclose.assert_called_once()


class TestToolFilter:
    @pytest.mark.asyncio
    async def test_tool_filter_not_started_error(self):
        tf = ToolFilter()

        with pytest.raises(RuntimeError, match="not started"):
            await tf.filter_tools("session-1", "test context")

        with pytest.raises(RuntimeError, match="not started"):
            await tf.call_tool("session-1", "read_file", {})

    @pytest.mark.asyncio
    async def test_tool_filter_async_context_manager(self):
        with patch.object(ToolFilter, "start", new_callable=AsyncMock) as mock_start:
            with patch.object(ToolFilter, "stop", new_callable=AsyncMock) as mock_stop:
                async with ToolFilter() as tf:
                    mock_start.assert_called_once()
                mock_stop.assert_called_once()


class TestSDKExceptions:
    def test_mcp_filter_error(self):
        err = MCPFilterError("test error")
        assert str(err) == "test error"

    def test_connection_error(self):
        err = ConnectionError("connection failed")
        assert str(err) == "connection failed"
        assert isinstance(err, MCPFilterError)

    def test_authentication_error(self):
        err = AuthenticationError("invalid key")
        assert str(err) == "invalid key"
        assert isinstance(err, MCPFilterError)

    def test_not_found_error(self):
        err = NotFoundError("resource missing")
        assert str(err) == "resource missing"
        assert isinstance(err, MCPFilterError)

    def test_server_error(self):
        err = ServerError(500, "internal error")
        assert err.status_code == 500
        assert err.detail == "internal error"
        assert "500" in str(err)
        assert isinstance(err, MCPFilterError)


class TestSDKModels:
    def test_server_response(self):
        resp = ServerResponse(
            id="srv-1",
            name="filesystem",
            transport_type="stdio",
            health_status="healthy",
            tool_count=5,
            last_sync_at=None,
            enabled=True,
        )
        assert resp.name == "filesystem"
        assert resp.tool_count == 5

    def test_tool_response(self):
        resp = ToolResponse(
            id="tool-1",
            name="read_file",
            server_id="srv-1",
            description="Read a file",
            domain="filesystem",
            tags=["io"],
            always_on=False,
            blacklisted=False,
            usage_count=10,
            last_used_at=None,
        )
        assert resp.domain == "filesystem"
        assert resp.usage_count == 10

    def test_session_response(self):
        resp = SessionResponse(
            id="sess-1",
            agent_id="agent-1",
            task_intent="read files",
            taxonomy=None,
            phase="exploration",
            turn_count=3,
            tool_count=5,
            created_at="2024-01-01T00:00:00",
            last_activity_at="2024-01-01T00:01:00",
            ended_at=None,
        )
        assert resp.phase == "exploration"

    def test_usage_stats(self):
        stats = UsageStats(
            total_tool_calls=100,
            unique_tools_used=15,
            tools_never_called=5,
            top_tools=[{"tool_name": "read_file", "call_count": 50}],
            least_used_tools=[{"tool_name": "delete_file", "call_count": 1}],
        )
        assert stats.total_tool_calls == 100

    def test_health_response(self):
        resp = HealthResponse(
            status="healthy",
            version="0.1.0",
            components={"database": "ok"},
        )
        assert resp.status == "healthy"

    def test_sync_response(self):
        resp = SyncResponse(status="success", tools_count=10)
        assert resp.status == "success"
        assert resp.tools_count == 10

        resp_empty = SyncResponse(status="skipped", reason="lock_not_acquired")
        assert resp_empty.reason == "lock_not_acquired"
