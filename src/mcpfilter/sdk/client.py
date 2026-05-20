import httpx
from typing import Optional
from .models import ServerResponse, ToolResponse, SessionResponse, UsageStats, HealthResponse, SyncResponse
from .exceptions import ConnectionError, AuthenticationError, NotFoundError, ServerError


class MCPFilterClient:
    """HTTP client for the MCP Filter Management API."""

    def __init__(
        self,
        base_url: str = "http://localhost:3002",
        api_key: Optional[str] = None,
    ):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self._client: Optional[httpx.AsyncClient] = None

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            headers = {}
            if self.api_key:
                headers["Authorization"] = f"Bearer {self.api_key}"
            self._client = httpx.AsyncClient(
                base_url=self.base_url,
                headers=headers,
                timeout=30.0,
            )
        return self._client

    def _handle_response(self, response: httpx.Response) -> dict:
        if response.status_code == 401:
            raise AuthenticationError("Invalid or missing API key")
        if response.status_code == 404:
            raise NotFoundError(response.json().get("detail", "Resource not found"))
        if response.status_code >= 400:
            detail = response.json().get("detail", "Unknown error")
            raise ServerError(response.status_code, detail)
        return response.json()

    async def close(self) -> None:
        if self._client and not self._client.is_closed:
            await self._client.aclose()

    async def register_server(
        self,
        name: str,
        transport_type: str,
        command: Optional[str] = None,
        args: Optional[list[str]] = None,
        env: Optional[dict[str, str]] = None,
        url: Optional[str] = None,
        enabled: bool = True,
    ) -> ServerResponse:
        client = await self._get_client()
        response = await client.post(
            "/v1/servers",
            json={
                "name": name,
                "transport_type": transport_type,
                "command": command,
                "args": args,
                "env": env,
                "url": url,
                "enabled": enabled,
            },
        )
        data = self._handle_response(response)
        return ServerResponse(**data)

    async def list_servers(self) -> list[ServerResponse]:
        client = await self._get_client()
        response = await client.get("/v1/servers")
        data = self._handle_response(response)
        return [ServerResponse(**s) for s in data["servers"]]

    async def get_server(self, server_id: str) -> ServerResponse:
        client = await self._get_client()
        response = await client.get(f"/v1/servers/{server_id}")
        data = self._handle_response(response)
        return ServerResponse(**data)

    async def delete_server(self, server_id: str) -> None:
        client = await self._get_client()
        response = await client.delete(f"/v1/servers/{server_id}")
        self._handle_response(response)

    async def sync_server(self, server_id: str) -> SyncResponse:
        client = await self._get_client()
        response = await client.post(f"/v1/servers/{server_id}/sync")
        data = self._handle_response(response)
        return SyncResponse(**data)

    async def list_tools(
        self,
        server_id: Optional[str] = None,
        domain: Optional[str] = None,
        page: int = 1,
        page_size: int = 50,
    ) -> list[ToolResponse]:
        client = await self._get_client()
        params: dict = {"page": page, "page_size": page_size}
        if server_id:
            params["server_id"] = server_id
        if domain:
            params["domain"] = domain
        response = await client.get("/v1/tools", params=params)
        data = self._handle_response(response)
        return [ToolResponse(**t) for t in data["tools"]]

    async def get_tool(self, tool_id: str) -> ToolResponse:
        client = await self._get_client()
        response = await client.get(f"/v1/tools/{tool_id}")
        data = self._handle_response(response)
        return ToolResponse(**data)

    async def update_tool(
        self,
        tool_id: str,
        always_on: Optional[bool] = None,
        blacklisted: Optional[bool] = None,
        domain: Optional[str] = None,
        tags: Optional[list[str]] = None,
    ) -> ToolResponse:
        client = await self._get_client()
        payload: dict = {}
        if always_on is not None:
            payload["always_on"] = always_on
        if blacklisted is not None:
            payload["blacklisted"] = blacklisted
        if domain is not None:
            payload["domain"] = domain
        if tags is not None:
            payload["tags"] = tags
        response = await client.patch(f"/v1/tools/{tool_id}", json=payload)
        data = self._handle_response(response)
        return ToolResponse(**data)

    async def list_sessions(
        self,
        active_only: bool = False,
        limit: int = 50,
    ) -> list[SessionResponse]:
        client = await self._get_client()
        params = {"active_only": active_only, "limit": limit}
        response = await client.get("/v1/sessions", params=params)
        data = self._handle_response(response)
        return [SessionResponse(**s) for s in data["sessions"]]

    async def get_session(self, session_id: str) -> SessionResponse:
        client = await self._get_client()
        response = await client.get(f"/v1/sessions/{session_id}")
        data = self._handle_response(response)
        return SessionResponse(**data)

    async def end_session(self, session_id: str) -> SessionResponse:
        client = await self._get_client()
        response = await client.post(f"/v1/sessions/{session_id}/end")
        data = self._handle_response(response)
        return SessionResponse(**data)

    async def get_analytics(
        self,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
    ) -> UsageStats:
        client = await self._get_client()
        params: dict = {}
        if start_date:
            params["start_date"] = start_date
        if end_date:
            params["end_date"] = end_date
        response = await client.get("/v1/analytics/usage", params=params)
        data = self._handle_response(response)
        return UsageStats(**data)

    async def health(self) -> HealthResponse:
        client = await self._get_client()
        response = await client.get("/health")
        data = self._handle_response(response)
        return HealthResponse(**data)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        await self.close()
