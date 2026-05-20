import asyncio
from datetime import datetime
from typing import Optional
from ..core.models import MCPServer, Tool, ToolDomain
from ..core.redis_client import RedisClient
from ..core.logging import get_logger

logger = get_logger(__name__)


class ToolRegistry:
    def __init__(self, db, qdrant_client, redis_client: RedisClient, config):
        self.db = db
        self.qdrant = qdrant_client
        self.redis = redis_client
        self.config = config

    async def get_all_tools(self, tenant_id: str, active_only: bool = True) -> list[dict]:
        async with self.db.session() as session:
            from sqlalchemy import select
            query = select(Tool).where(Tool.tenant_id == tenant_id)
            if active_only:
                query = query.where(Tool.is_active.is_(True), Tool.blacklisted.is_(False))
            result = await session.execute(query)
            tools = result.scalars().all()
            return [
                {
                    "id": t.id,
                    "server_id": t.server_id,
                    "name": t.name,
                    "description": t.description,
                    "input_schema": t.input_schema,
                    "domain": t.domain.value if t.domain else None,
                    "tags": t.tags,
                    "always_on": t.always_on,
                    "qdrant_id": t.qdrant_id,
                    "usage_count": t.usage_count,
                    "created_at": t.created_at.isoformat() if t.created_at else None,
                }
                for t in tools
            ]

    async def get_tool_by_name(self, tenant_id: str, tool_name: str) -> Optional[dict]:
        async with self.db.session() as session:
            from sqlalchemy import select
            query = select(Tool).where(
                Tool.tenant_id == tenant_id,
                Tool.name == tool_name,
                Tool.is_active.is_(True),
            )
            result = await session.execute(query)
            tool = result.scalar_one_or_none()
            if not tool:
                return None
            return {
                "id": tool.id,
                "server_id": tool.server_id,
                "name": tool.name,
                "description": tool.description,
                "input_schema": tool.input_schema,
                "domain": tool.domain.value if tool.domain else None,
                "tags": tool.tags,
                "always_on": tool.always_on,
                "qdrant_id": tool.qdrant_id,
                "usage_count": tool.usage_count,
            }

    async def register_tool(
        self,
        tenant_id: str,
        server_id: str,
        name: str,
        description: Optional[str] = None,
        input_schema: Optional[dict] = None,
        domain: ToolDomain = ToolDomain.FILESYSTEM,
        tags: Optional[list[str]] = None,
    ) -> dict:
        async with self.db.session() as session:
            from sqlalchemy import select
            query = select(Tool).where(
                Tool.tenant_id == tenant_id,
                Tool.server_id == server_id,
                Tool.name == name,
            )
            existing = await session.execute(query)
            tool = existing.scalar_one_or_none()
            
            if tool:
                tool.description = description
                tool.input_schema = input_schema
                tool.domain = domain
                tool.tags = tags
                tool.updated_at = datetime.utcnow()
            else:
                tool = Tool(
                    tenant_id=tenant_id,
                    server_id=server_id,
                    name=name,
                    description=description,
                    input_schema=input_schema,
                    domain=domain,
                    tags=tags,
                )
                session.add(tool)
            
            await session.commit()
            await session.refresh(tool)
            
            return {
                "id": tool.id,
                "name": tool.name,
                "domain": tool.domain.value,
            }

    async def update_tool(
        self,
        tenant_id: str,
        tool_id: str,
        updates: dict,
    ) -> Optional[dict]:
        async with self.db.session() as session:
            from sqlalchemy import select
            query = select(Tool).where(
                Tool.tenant_id == tenant_id,
                Tool.id == tool_id,
            )
            result = await session.execute(query)
            tool = result.scalar_one_or_none()
            if not tool:
                return None
            
            if "always_on" in updates:
                tool.always_on = updates["always_on"]
            if "blacklisted" in updates:
                tool.blacklisted = updates["blacklisted"]
            if "domain" in updates:
                tool.domain = ToolDomain(updates["domain"])
            if "tags" in updates:
                tool.tags = updates["tags"]
            
            tool.updated_at = datetime.utcnow()
            await session.commit()
            
            return {
                "id": tool.id,
                "name": tool.name,
                "always_on": tool.always_on,
                "blacklisted": tool.blacklisted,
                "domain": tool.domain.value,
            }

    async def mark_tool_inactive(self, tenant_id: str, tool_id: str) -> None:
        async with self.db.session() as session:
            from sqlalchemy import select
            query = select(Tool).where(
                Tool.tenant_id == tenant_id,
                Tool.id == tool_id,
            )
            result = await session.execute(query)
            tool = result.scalar_one_or_none()
            if tool:
                tool.is_active = False
                tool.updated_at = datetime.utcnow()
                await session.commit()

    async def increment_usage(self, tenant_id: str, tool_name: str) -> None:
        async with self.db.session() as session:
            from sqlalchemy import select
            query = select(Tool).where(
                Tool.tenant_id == tenant_id,
                Tool.name == tool_name,
            )
            result = await session.execute(query)
            tool = result.scalar_one_or_none()
            if tool:
                tool.usage_count = (tool.usage_count or 0) + 1
                tool.last_used_at = datetime.utcnow()
                await session.commit()

    async def call_tool(
        self,
        tenant_id: str,
        tool_name: str,
        arguments: dict,
    ) -> dict:
        tool = await self.get_tool_by_name(tenant_id, tool_name)
        if not tool:
            raise ValueError(f"Tool not found: {tool_name}")
        
        await self.increment_usage(tenant_id, tool_name)
        
        server = await self._get_server(tenant_id, tool["server_id"])
        if not server:
            raise ValueError(f"Server not found for tool: {tool_name}")
        
        try:
            result = await self._call_mcp_tool(server, tool_name, arguments)
            return result
        except Exception as e:
            logger.error("tool_call_failed", tool_name=tool_name, error=str(e))
            raise

    async def _get_server(self, tenant_id: str, server_id: str) -> Optional[dict]:
        async with self.db.session() as session:
            from sqlalchemy import select
            query = select(MCPServer).where(
                MCPServer.tenant_id == tenant_id,
                MCPServer.id == server_id,
                MCPServer.enabled.is_(True),
            )
            result = await session.execute(query)
            server = result.scalar_one_or_none()
            if not server:
                return None
            return {
                "id": server.id,
                "name": server.name,
                "transport_type": server.transport_type.value,
                "command": server.command,
                "args": server.args,
                "env": server.env,
                "url": server.url,
            }

    async def _call_mcp_tool(
        self,
        server: dict,
        tool_name: str,
        arguments: dict,
    ) -> dict:
        logger.info("calling_upstream_tool", server=server["name"], tool=tool_name)
        transport_type = server["transport_type"]
        timeout = self.config.proxy.session_timeout_hours * 3600 if hasattr(self.config, 'proxy') else 30

        try:
            if transport_type == "stdio":
                return await self._call_via_stdio(server, tool_name, arguments, timeout)
            elif transport_type == "sse":
                return await self._call_via_sse(server, tool_name, arguments, timeout)
            elif transport_type == "http":
                return await self._call_via_http(server, tool_name, arguments, timeout)
            else:
                raise ValueError(f"Unsupported transport type: {transport_type}")
        except asyncio.TimeoutError:
            logger.error("tool_call_timeout", server=server["name"], tool=tool_name)
            raise
        except Exception as e:
            logger.error("tool_call_failed", server=server["name"], tool=tool_name, error=str(e))
            raise

    async def _call_via_stdio(
        self,
        server: dict,
        tool_name: str,
        arguments: dict,
        timeout: int,
    ) -> dict:
        from mcp import ClientSession
        from mcp.client.stdio import stdio_client

        command = server["command"]
        args = server.get("args") or []
        env = server.get("env") or {}

        async with stdio_client({"command": command, "args": args, "env": env}) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                result = await asyncio.wait_for(
                    session.call_tool(tool_name, arguments=arguments),
                    timeout=timeout,
                )
                return self._format_tool_result(result)

    async def _call_via_sse(
        self,
        server: dict,
        tool_name: str,
        arguments: dict,
        timeout: int,
    ) -> dict:
        from mcp import ClientSession
        from mcp.client.sse import sse_client

        url = server.get("url", "")
        if not url:
            raise ValueError("SSE transport requires a URL")

        async with sse_client(url) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                result = await asyncio.wait_for(
                    session.call_tool(tool_name, arguments=arguments),
                    timeout=timeout,
                )
                return self._format_tool_result(result)

    async def _call_via_http(
        self,
        server: dict,
        tool_name: str,
        arguments: dict,
        timeout: int,
    ) -> dict:
        import httpx
        from mcp import ClientSession
        from mcp.client.streamable_http import streamablehttp_client

        url = server.get("url", "")
        if not url:
            raise ValueError("HTTP transport requires a URL")

        async with streamablehttp_client(url) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                result = await asyncio.wait_for(
                    session.call_tool(tool_name, arguments=arguments),
                    timeout=timeout,
                )
                return self._format_tool_result(result)

    def _format_tool_result(self, result) -> dict:
        content_list = []
        if hasattr(result, "content") and result.content:
            for item in result.content:
                if hasattr(item, "text"):
                    content_list.append({"type": "text", "text": item.text})
                elif hasattr(item, "data"):
                    content_list.append({"type": "resource", "data": item.data})
                else:
                    content_list.append({"type": "unknown", "value": str(item)})

        return {
            "success": not getattr(result, "isError", False),
            "content": content_list,
            "raw": str(result.content) if result.content else "",
        }