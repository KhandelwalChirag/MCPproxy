from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, field_validator
from typing import Optional
from uuid import UUID
from datetime import datetime

from .auth import get_tenant_id, require_admin, get_db
from ..core.models import MCPServer, Tenant, TransportType
from ..core.database import Database

router = APIRouter()


def _parse_uuid(value: str, field_name: str = "id") -> str:
    try:
        return str(UUID(value))
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid {field_name}: must be a valid UUID")


class ServerCreate(BaseModel):
    name: str
    transport_type: str
    command: Optional[str] = None
    args: Optional[list[str]] = None
    env: Optional[dict[str, str]] = None
    url: Optional[str] = None
    enabled: bool = True

    @field_validator("name")
    @classmethod
    def name_not_empty(cls, v: str) -> str:
        if not v or len(v.strip()) == 0:
            raise ValueError("name cannot be empty")
        if len(v) > 255:
            raise ValueError("name must be 255 characters or less")
        return v

    @field_validator("transport_type")
    @classmethod
    def transport_type_valid(cls, v: str) -> str:
        if v not in ("stdio", "sse", "http"):
            raise ValueError("transport_type must be one of: stdio, sse, http")
        return v

    @field_validator("command")
    @classmethod
    def command_length(cls, v: Optional[str]) -> Optional[str]:
        if v and len(v) > 1024:
            raise ValueError("command must be 1024 characters or less")
        return v

    @field_validator("url")
    @classmethod
    def url_length(cls, v: Optional[str]) -> Optional[str]:
        if v and len(v) > 1024:
            raise ValueError("url must be 1024 characters or less")
        return v


class ServerResponse(BaseModel):
    id: str
    name: str
    transport_type: str
    health_status: str
    tool_count: int
    last_sync_at: Optional[str]
    enabled: bool


class SyncResponse(BaseModel):
    status: str
    tools_count: int = 0
    reason: Optional[str] = None


class ServerListResponse(BaseModel):
    servers: list[ServerResponse]
    total: int


@router.post("", response_model=ServerResponse, status_code=201)
async def create_server(
    data: ServerCreate,
    tenant_id: str = Depends(get_tenant_id),
    db: Database = Depends(get_db),
):
    async with db.session() as session:
        from sqlalchemy import select, func

        tenant_count = await session.execute(
            select(func.count(MCPServer.id)).where(MCPServer.tenant_id == _parse_uuid(tenant_id, "tenant_id"))
        )
        server_count = tenant_count.scalar() or 0

        tenant_result = await session.execute(
            select(Tenant).where(Tenant.id == _parse_uuid(tenant_id, "tenant_id"))
        )
        tenant = tenant_result.scalar_one_or_none()

        if tenant and server_count >= tenant.max_servers:
            raise HTTPException(
                status_code=403,
                detail=f"Server limit reached ({tenant.max_servers}) for your plan",
            )

        server = MCPServer(
            tenant_id=_parse_uuid(tenant_id, "tenant_id"),
            name=data.name,
            transport_type=TransportType(data.transport_type),
            command=data.command,
            args=data.args,
            env=data.env,
            url=data.url,
            enabled=data.enabled,
            health_status="unknown",
        )
        session.add(server)
        await session.commit()
        await session.refresh(server)

        return ServerResponse(
            id=str(server.id),
            name=server.name,
            transport_type=server.transport_type.value,
            health_status=server.health_status,
            tool_count=server.tool_count,
            last_sync_at=server.last_sync_at.isoformat() if server.last_sync_at else None,
            enabled=server.enabled,
        )


@router.get("", response_model=ServerListResponse)
async def list_servers(
    tenant_id: str = Depends(get_tenant_id),
    db: Database = Depends(get_db),
):
    async with db.session() as session:
        from sqlalchemy import select

        result = await session.execute(
            select(MCPServer).where(MCPServer.tenant_id == _parse_uuid(tenant_id, "tenant_id"))
        )
        servers = result.scalars().all()

        return ServerListResponse(
            servers=[
                ServerResponse(
                    id=str(s.id),
                    name=s.name,
                    transport_type=s.transport_type.value,
                    health_status=s.health_status,
                    tool_count=s.tool_count,
                    last_sync_at=s.last_sync_at.isoformat() if s.last_sync_at else None,
                    enabled=s.enabled,
                )
                for s in servers
            ],
            total=len(servers),
        )


@router.get("/{server_id}", response_model=ServerResponse)
async def get_server(
    server_id: str,
    tenant_id: str = Depends(get_tenant_id),
    db: Database = Depends(get_db),
):
    async with db.session() as session:
        from sqlalchemy import select

        result = await session.execute(
            select(MCPServer).where(
                MCPServer.id == _parse_uuid(server_id, "server_id"),
                MCPServer.tenant_id == _parse_uuid(tenant_id, "tenant_id"),
            )
        )
        server = result.scalar_one_or_none()

        if not server:
            raise HTTPException(status_code=404, detail="Server not found")

        return ServerResponse(
            id=str(server.id),
            name=server.name,
            transport_type=server.transport_type.value,
            health_status=server.health_status,
            tool_count=server.tool_count,
            last_sync_at=server.last_sync_at.isoformat() if server.last_sync_at else None,
            enabled=server.enabled,
        )


@router.delete("/{server_id}", status_code=204)
async def delete_server(
    server_id: str,
    tenant_id: str = Depends(get_tenant_id),
    db: Database = Depends(get_db),
):
    async with db.session() as session:
        from sqlalchemy import delete

        result = await session.execute(
            delete(MCPServer).where(
                MCPServer.id == _parse_uuid(server_id, "server_id"),
                MCPServer.tenant_id == _parse_uuid(tenant_id, "tenant_id"),
            )
        )
        await session.commit()

        if result.rowcount == 0:
            raise HTTPException(status_code=404, detail="Server not found")


@router.post("/{server_id}/sync", response_model=SyncResponse)
async def sync_server(
    server_id: str,
    tenant_id: str = Depends(get_tenant_id),
    db: Database = Depends(get_db),
):
    from ..registry.syncer import SyncWorker
    from ..core.config import Config
    from ..core.qdrant_client import QdrantClientWrapper
    from ..core.redis_client import RedisClient
    from ..engine.embedding import EmbeddingService
    from ..core.logging import get_logger

    logger = get_logger(__name__)

    cfg = Config.load()
    redis = RedisClient(cfg.redis.url, tenant_id="system")
    qdrant = QdrantClientWrapper(cfg.qdrant.url, cfg.qdrant.collection_prefix)
    embedding = EmbeddingService(cfg.openai)
    worker = SyncWorker(db, qdrant, embedding, redis, cfg)

    await redis.connect()
    qdrant.connect()

    result = await worker.sync_server(tenant_id, server_id)

    await redis.disconnect()
    qdrant.disconnect()

    return SyncResponse(
        status=result.get("status", "unknown"),
        tools_count=result.get("tools_count", 0),
        reason=result.get("reason"),
    )


@router.get("/{server_id}/health")
async def get_server_health(
    server_id: str,
    tenant_id: str = Depends(get_tenant_id),
    db: Database = Depends(get_db),
):
    async with db.session() as session:
        from sqlalchemy import select

        result = await session.execute(
            select(MCPServer).where(
                MCPServer.id == _parse_uuid(server_id, "server_id"),
                MCPServer.tenant_id == _parse_uuid(tenant_id, "tenant_id"),
            )
        )
        server = result.scalar_one_or_none()

        if not server:
            raise HTTPException(status_code=404, detail="Server not found")

        return {
            "server_id": str(server.id),
            "name": server.name,
            "health_status": server.health_status,
            "last_health_check": server.last_health_check.isoformat() if server.last_health_check else None,
        }