from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel
from typing import Optional

from .auth import get_db
from ..core.database import Database
from ..core.metrics import get_metrics, get_content_type

router = APIRouter()


class ComponentStatus(BaseModel):
    database: str
    redis: str
    qdrant: str
    mcp_proxy: str


class HealthResponse(BaseModel):
    status: str
    version: str
    components: ComponentStatus


async def check_database_health(db: Database) -> str:
    try:
        async with db.session() as session:
            from sqlalchemy import text
            await session.execute(text("SELECT 1"))
        return "healthy"
    except Exception:
        return "unhealthy"


async def check_redis_health() -> str:
    try:
        from ..core.redis_client import RedisClient
        from ..core.config import Config
        cfg = Config.load()
        redis = RedisClient(cfg.redis.url, tenant_id="health_check")
        await redis.connect()
        await redis.set("health_check", b"ok", ttl_seconds=10)
        val = await redis.get("health_check")
        await redis.disconnect()
        return "healthy" if val == b"ok" else "unhealthy"
    except Exception:
        return "unhealthy"


async def check_qdrant_health() -> str:
    try:
        from ..core.qdrant_client import QdrantClientWrapper
        from ..core.config import Config
        cfg = Config.load()
        qdrant = QdrantClientWrapper(cfg.qdrant.url)
        qdrant.connect()
        info = qdrant.get_collection_info("health_check")
        qdrant.disconnect()
        return "healthy" if info is not None else "healthy"
    except Exception:
        return "unhealthy"


@router.get("/health", response_model=HealthResponse)
async def health_check(db: Database = Depends(get_db)):
    db_status = await check_database_health(db)
    redis_status = await check_redis_health()
    qdrant_status = await check_qdrant_health()

    overall_status = "healthy"
    if any(s == "unhealthy" for s in [db_status, redis_status, qdrant_status]):
        overall_status = "degraded"

    return HealthResponse(
        status=overall_status,
        version="0.1.0",
        components=ComponentStatus(
            database=db_status,
            redis=redis_status,
            qdrant=qdrant_status,
            mcp_proxy="running",
        ),
    )


@router.get("/metrics")
async def metrics():
    return Response(
        content=get_metrics().decode("utf-8"),
        media_type=get_content_type(),
    )