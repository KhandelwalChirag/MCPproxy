from fastapi import APIRouter, Depends, HTTPException, Header
from typing import Optional
from uuid import UUID
from sqlalchemy import select, update, delete, func
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.encryption import hash_api_key, constant_time_compare
from ..core.models import ApiKey, Tenant
from ..core.database import Database
from ..core.logging import get_logger

logger = get_logger(__name__)

_tenant_cache: dict[str, str] = {}


def _is_local_mode() -> bool:
    from ..core.config import Config
    cfg = Config.load()
    return cfg.mode.mode == "local"


async def get_db():
    from ..core.config import Config
    cfg = Config.load()

    if cfg.mode.mode == "local":
        from ..core.sqlite_database import SQLiteDatabase
        db = SQLiteDatabase(cfg.database.url or "sqlite+aiosqlite:///./mcpfilter.db")
    else:
        db = Database(cfg.database)
    yield db


async def get_tenant_id(
    authorization: Optional[str] = Header(None),
    db: Database = Depends(get_db),
) -> str:
    if _is_local_mode():
        return "local"

    if not authorization:
        raise HTTPException(status_code=401, detail="Missing Authorization header")

    if not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Invalid Authorization format")

    api_key = authorization[7:]
    key_hash = hash_api_key(api_key)

    if key_hash in _tenant_cache:
        tenant_id = _tenant_cache[key_hash]
        await _update_key_last_used(db, key_hash)
        return tenant_id

    async with db.session() as session:
        result = await session.execute(
            select(ApiKey).where(ApiKey.key_hash == key_hash)
        )
        api_key_record = result.scalar_one_or_none()

        if not api_key_record:
            raise HTTPException(status_code=401, detail="Invalid API key")

        tenant_id = str(api_key_record.tenant_id)
        _tenant_cache[key_hash] = tenant_id

        api_key_record.last_used_at = func.now()
        await session.commit()

    logger.info("api_key_authenticated", tenant_id=tenant_id)
    return tenant_id


async def _update_key_last_used(db: Database, key_hash: str) -> None:
    async with db.session() as session:
        await session.execute(
            update(ApiKey).where(ApiKey.key_hash == key_hash).values(last_used_at=func.now())
        )
        await session.commit()


async def require_admin(
    authorization: Optional[str] = Header(None),
    db: Database = Depends(get_db),
) -> str:
    if _is_local_mode():
        return "local"

    if not authorization:
        raise HTTPException(status_code=401, detail="Missing Authorization header")

    if not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Invalid Authorization format")

    api_key = authorization[7:]
    key_hash = hash_api_key(api_key)

    async with db.session() as session:
        result = await session.execute(
            select(ApiKey).where(ApiKey.key_hash == key_hash)
        )
        api_key_record = result.scalar_one_or_none()

        if not api_key_record or not api_key_record.is_admin:
            raise HTTPException(status_code=403, detail="Admin access required")

        return str(api_key_record.tenant_id)


def invalidate_tenant_cache(api_key_hash: str) -> None:
    if api_key_hash in _tenant_cache:
        del _tenant_cache[api_key_hash]
