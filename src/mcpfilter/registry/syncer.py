import asyncio
import json
from datetime import datetime
from typing import Optional
from sqlalchemy import select, update
from mcp import ClientSession
from mcp.client.stdio import stdio_client
from mcp.client.sse import sse_client

from ..core.models import MCPServer, Tool, ToolTransition
from ..core.logging import get_logger

logger = get_logger(__name__)


class SyncWorker:
    def __init__(self, db, qdrant_client, embedding_service, redis_client, config):
        self.db = db
        self.qdrant = qdrant_client
        self.embedding = embedding_service
        self.redis = redis_client
        self.config = config
        self.classifier = None

    def set_classifier(self, classifier):
        self.classifier = classifier

    async def sync_server(
        self,
        tenant_id: str,
        server_id: str,
        lock_timeout: int = 60,
    ) -> dict:
        lock_acquired = await self.redis.acquire_lock(f"sync:{server_id}", timeout_seconds=lock_timeout)
        if not lock_acquired:
            logger.info("sync_already_running", server_id=server_id)
            return {"status": "skipped", "reason": "lock_not_acquired"}

        try:
            server = await self._get_server(tenant_id, server_id)
            if not server:
                return {"status": "error", "reason": "server_not_found"}

            logger.info("sync_started", server_id=server_id, server_name=server["name"])
            
            async with self.db.session() as session:
                stmt = update(MCPServer).where(
                    MCPServer.id == server["_id"]
                ).values(last_sync_at=datetime.utcnow(), health_status="syncing")
                await session.execute(stmt)
                await session.commit()

            tools = await self._fetch_tools_from_server(server)
            
            if not tools:
                return {"status": "empty", "tools_count": 0}

            embeddings = await self.embedding.embed_texts(
                [f"{t['name']}: {t.get('description', '')}" for t in tools]
            )

            new_tool_ids = []
            for tool, embedding in zip(tools, embeddings):
                tool_domain = self.classifier.classify(tool["name"], tool.get("description")) if self.classifier else None
                
                tool_id = await self._upsert_tool(tenant_id, server_id, tool, tool_domain)
                new_tool_ids.append(str(tool_id))

                point = {
                    "id": tool_id,
                    "vector": embedding,
                    "payload": {
                        "tenant_id": tenant_id,
                        "tool_name": tool["name"],
                        "description": tool.get("description", ""),
                        "domain": tool_domain.value if tool_domain else None,
                    },
                }
                self.qdrant.upsert_vectors(tenant_id, [point])

            existing_tool_ids = await self._get_existing_tool_ids(tenant_id, server_id)
            stale_ids = set(existing_tool_ids) - set(new_tool_ids)
            if stale_ids:
                await self._mark_stale_tools(tenant_id, list(stale_ids))

            async with self.db.session() as session:
                stmt = update(MCPServer).where(
                    MCPServer.id == server["_id"]
                ).values(
                    last_sync_at=datetime.utcnow(),
                    health_status="healthy",
                    tool_count=len(new_tool_ids),
                )
                await session.execute(stmt)
                await session.commit()

            logger.info("sync_completed", server_id=server_id, tools_count=len(new_tool_ids))
            return {"status": "success", "tools_count": len(new_tool_ids)}

        except Exception as e:
            logger.error("sync_failed", server_id=server_id, error=str(e))
            async with self.db.session() as session:
                stmt = update(MCPServer).where(
                    MCPServer.id == server["_id"]
                ).values(health_status="error")
                await session.execute(stmt)
                await session.commit()
            return {"status": "error", "reason": str(e)}
        finally:
            await self.redis.release_lock(f"sync:{server_id}")

    async def _get_server(self, tenant_id: str, server_id: str) -> Optional[dict]:
        async with self.db.session() as session:
            from sqlalchemy import select
            from ..core.models import MCPServer as MCPServerModel
            query = select(MCPServerModel).where(
                MCPServerModel.tenant_id == tenant_id,
                MCPServerModel.id == server_id,
            )
            result = await session.execute(query)
            server = result.scalar_one_or_none()
            if not server:
                return None
            return {
                "_id": server.id,
                "id": server.id,
                "name": server.name,
                "transport_type": server.transport_type.value,
                "command": server.command,
                "args": server.args or [],
                "env": server.env or {},
                "url": server.url,
                "enabled": server.enabled,
            }

    async def _fetch_tools_from_server(self, server: dict) -> list[dict]:
        try:
            if server["transport_type"] == "stdio":
                return await self._fetch_stdio(server)
            elif server["transport_type"] == "sse":
                return await self._fetch_sse(server)
            elif server["transport_type"] == "http":
                return await self._fetch_http(server)
            return []
        except Exception as e:
            logger.error("fetch_tools_failed", server=server["name"], error=str(e))
            return []

    async def _fetch_stdio(self, server: dict) -> list[dict]:
        command = server["command"]
        args = server["args"] or []
        env = server["env"] or {}
        
        import asyncio
        from mcp.client.stdio import stdio_client
        
        async with stdio_client({"command": command, "args": args, "env": env}) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools_result = await session.list_tools()
                return [
                    {
                        "name": t.name,
                        "description": t.description,
                        "input_schema": t.inputSchema,
                    }
                    for t in tools_result.tools
                ]

    async def _fetch_sse(self, server: dict) -> list[dict]:
        url = server.get("url", "")
        async with sse_client(url) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools_result = await session.list_tools()
                return [
                    {
                        "name": t.name,
                        "description": t.description,
                        "input_schema": t.inputSchema,
                    }
                    for t in tools_result.tools
                ]

    async def _fetch_http(self, server: dict) -> list[dict]:
        return []

    async def _upsert_tool(
        self,
        tenant_id: str,
        server_id: str,
        tool_data: dict,
        domain,
    ) -> str:
        async with self.db.session() as session:
            from sqlalchemy import select
            from ..core.models import Tool as ToolModel
            query = select(ToolModel).where(
                ToolModel.tenant_id == tenant_id,
                ToolModel.server_id == server_id,
                ToolModel.name == tool_data["name"],
            )
            result = await session.execute(query)
            existing = result.scalar_one_or_none()
            
            if existing:
                existing.description = tool_data.get("description")
                existing.input_schema = tool_data.get("input_schema")
                existing.is_active = True
                existing.updated_at = datetime.utcnow()
                if domain:
                    existing.domain = domain
                await session.commit()
                await session.refresh(existing)
                return existing.id
            else:
                new_tool = ToolModel(
                    tenant_id=tenant_id,
                    server_id=server_id,
                    name=tool_data["name"],
                    description=tool_data.get("description"),
                    input_schema=tool_data.get("input_schema"),
                    domain=domain,
                    is_active=True,
                )
                session.add(new_tool)
                await session.commit()
                await session.refresh(new_tool)
                return new_tool.id

    async def _get_existing_tool_ids(self, tenant_id: str, server_id: str) -> list[str]:
        async with self.db.session() as session:
            from sqlalchemy import select
            from ..core.models import Tool as ToolModel
            query = select(ToolModel.id).where(
                ToolModel.tenant_id == tenant_id,
                ToolModel.server_id == server_id,
            )
            result = await session.execute(query)
            return [r for r in result.scalars().all()]

    async def _mark_stale_tools(self, tenant_id: str, tool_ids: list[str]) -> None:
        async with self.db.session() as session:
            from sqlalchemy import update
            from ..core.models import Tool as ToolModel
            stmt = update(ToolModel).where(
                ToolModel.tenant_id == tenant_id,
                ToolModel.id.in_(tool_ids),
            ).values(is_active=False, updated_at=datetime.utcnow())
            await session.execute(stmt)
            await session.commit()


async def sync_server_tools(worker: SyncWorker, tenant_id: str, server_id: str) -> dict:
    return await worker.sync_server(tenant_id, server_id)