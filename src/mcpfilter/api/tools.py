from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, field_validator
from typing import Optional
from uuid import UUID

from .auth import get_tenant_id, get_db
from ..core.models import Tool, ToolDomain
from ..core.database import Database

router = APIRouter()


def _parse_uuid(value: str, field_name: str = "id") -> str:
    try:
        return str(UUID(value))
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid {field_name}: must be a valid UUID")


class ToolResponse(BaseModel):
    id: str
    name: str
    server_id: str
    description: Optional[str]
    domain: str
    tags: Optional[list[str]]
    always_on: bool
    blacklisted: bool
    usage_count: int
    last_used_at: Optional[str]


class ToolUpdate(BaseModel):
    always_on: Optional[bool] = None
    blacklisted: Optional[bool] = None
    domain: Optional[str] = None
    tags: Optional[list[str]] = None

    @field_validator("domain")
    @classmethod
    def domain_valid(cls, v: Optional[str]) -> Optional[str]:
        if v is not None:
            valid_domains = [d.value for d in ToolDomain]
            if v not in valid_domains:
                raise ValueError(f"domain must be one of: {', '.join(valid_domains)}")
        return v


class ToolListResponse(BaseModel):
    tools: list[ToolResponse]
    total: int
    page: int
    page_size: int


@router.get("", response_model=ToolListResponse)
async def list_tools(
    server_id: Optional[str] = Query(None),
    domain: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=100),
    tenant_id: str = Depends(get_tenant_id),
    db: Database = Depends(get_db),
):
    async with db.session() as session:
        from sqlalchemy import select, func

        base_query = select(Tool).where(
            Tool.tenant_id == _parse_uuid(tenant_id, "tenant_id"),
            Tool.is_active == True,
        )

        if server_id:
            base_query = base_query.where(Tool.server_id == _parse_uuid(server_id, "server_id"))

        if domain:
            try:
                base_query = base_query.where(Tool.domain == ToolDomain(domain))
            except ValueError:
                valid_domains = [d.value for d in ToolDomain]
                raise HTTPException(status_code=400, detail=f"Invalid domain: must be one of {', '.join(valid_domains)}")

        count_query = select(func.count()).select_from(base_query.subquery())
        count_result = await session.execute(count_query)
        total = count_result.scalar() or 0

        offset = (page - 1) * page_size
        paginated_query = base_query.offset(offset).limit(page_size)
        result = await session.execute(paginated_query)
        tools = result.scalars().all()

        return ToolListResponse(
            tools=[
                ToolResponse(
                    id=str(t.id),
                    name=t.name,
                    server_id=str(t.server_id),
                    description=t.description,
                    domain=t.domain.value if t.domain else None,
                    tags=t.tags,
                    always_on=t.always_on,
                    blacklisted=t.blacklisted,
                    usage_count=t.usage_count,
                    last_used_at=t.last_used_at.isoformat() if t.last_used_at else None,
                )
                for t in tools
            ],
            total=total,
            page=page,
            page_size=page_size,
        )


@router.get("/{tool_id}", response_model=ToolResponse)
async def get_tool(
    tool_id: str,
    tenant_id: str = Depends(get_tenant_id),
    db: Database = Depends(get_db),
):
    async with db.session() as session:
        from sqlalchemy import select

        result = await session.execute(
            select(Tool).where(
                Tool.id == _parse_uuid(tool_id, "tool_id"),
                Tool.tenant_id == _parse_uuid(tenant_id, "tenant_id"),
            )
        )
        tool = result.scalar_one_or_none()

        if not tool:
            raise HTTPException(status_code=404, detail="Tool not found")

        return ToolResponse(
            id=str(tool.id),
            name=tool.name,
            server_id=str(tool.server_id),
            description=tool.description,
            domain=tool.domain.value if tool.domain else None,
            tags=tool.tags,
            always_on=tool.always_on,
            blacklisted=tool.blacklisted,
            usage_count=tool.usage_count,
            last_used_at=tool.last_used_at.isoformat() if tool.last_used_at else None,
        )


@router.patch("/{tool_id}", response_model=ToolResponse)
async def update_tool(
    tool_id: str,
    data: ToolUpdate,
    tenant_id: str = Depends(get_tenant_id),
    db: Database = Depends(get_db),
):
    async with db.session() as session:
        from sqlalchemy import select, update

        result = await session.execute(
            select(Tool).where(
                Tool.id == _parse_uuid(tool_id, "tool_id"),
                Tool.tenant_id == _parse_uuid(tenant_id, "tenant_id"),
            )
        )
        tool = result.scalar_one_or_none()

        if not tool:
            raise HTTPException(status_code=404, detail="Tool not found")

        update_data = {}
        if data.always_on is not None:
            update_data["always_on"] = data.always_on
        if data.blacklisted is not None:
            update_data["blacklisted"] = data.blacklisted
            if data.blacklisted:
                update_data["is_active"] = False
        if data.domain is not None:
            update_data["domain"] = ToolDomain(data.domain)
        if data.tags is not None:
            update_data["tags"] = data.tags

        if update_data:
            await session.execute(
                update(Tool).where(Tool.id == _parse_uuid(tool_id, "tool_id")).values(**update_data)
            )
            await session.commit()

        await session.refresh(tool)

        return ToolResponse(
            id=str(tool.id),
            name=tool.name,
            server_id=str(tool.server_id),
            description=tool.description,
            domain=tool.domain.value if tool.domain else None,
            tags=tool.tags,
            always_on=tool.always_on,
            blacklisted=tool.blacklisted,
            usage_count=tool.usage_count,
            last_used_at=tool.last_used_at.isoformat() if tool.last_used_at else None,
        )