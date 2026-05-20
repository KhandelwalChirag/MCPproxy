from datetime import date, datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from ..core.database import Database
from ..core.models import AuditLog, Tool, ToolTransition
from .auth import get_db, get_tenant_id

router = APIRouter()


def _parse_uuid(value: str, field_name: str = "id") -> str:
    try:
        return str(UUID(value))
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid {field_name}: must be a valid UUID")


class UsageStats(BaseModel):
    total_tool_calls: int
    unique_tools_used: int
    tools_never_called: int
    top_tools: list[dict]
    least_used_tools: list[dict]


class TokenSavings(BaseModel):
    total_tools_in_catalog: int
    avg_tools_served_per_request: float
    avg_tokens_per_tool_schema: int
    total_requests: int
    tokens_saved: int
    estimated_cost_saved_usd: float


class PatternInfo(BaseModel):
    pattern: str
    confidence: float
    sample_count: int
    tool_set: list[str]


class PatternsResponse(BaseModel):
    patterns: list[PatternInfo]


@router.get("/usage", response_model=UsageStats)
async def get_usage_stats(
    start_date: date | None = None,
    end_date: date | None = None,
    tenant_id: str = Depends(get_tenant_id),
    db: Database = Depends(get_db),
):
    async with db.session() as session:
        from sqlalchemy import distinct, func, select

        base_filter = [AuditLog.tenant_id == _parse_uuid(tenant_id, "tenant_id"), AuditLog.event_type == "tool_call"]

        if start_date:
            base_filter.append(AuditLog.created_at >= datetime.combine(start_date, datetime.min.time()))
        if end_date:
            base_filter.append(AuditLog.created_at <= datetime.combine(end_date, datetime.max.time()))

        total_result = await session.execute(
            select(func.count(AuditLog.id)).where(*base_filter)
        )
        total_tool_calls = total_result.scalar() or 0

        unique_result = await session.execute(
            select(func.count(distinct(AuditLog.tool_name))).where(*base_filter)
        )
        unique_tools_used = unique_result.scalar() or 0

        never_called_result = await session.execute(
            select(func.count(Tool.id)).where(
                Tool.tenant_id == _parse_uuid(tenant_id, "tenant_id"),
                Tool.is_active,
                Tool.usage_count == 0,
            )
        )
        tools_never_called = never_called_result.scalar() or 0

        top_tools_result = await session.execute(
            select(AuditLog.tool_name, func.count(AuditLog.id).label("count"))
            .where(*base_filter)
            .group_by(AuditLog.tool_name)
            .order_by(func.count(AuditLog.id).desc())
            .limit(10)
        )
        top_tools = [
            {"tool_name": row[0], "call_count": row[1]}
            for row in top_tools_result.all()
        ]

        least_result = await session.execute(
            select(Tool.name, Tool.usage_count)
            .where(Tool.tenant_id == _parse_uuid(tenant_id, "tenant_id"), Tool.is_active)
            .order_by(Tool.usage_count.asc())
            .limit(10)
        )
        least_used_tools = [
            {"tool_name": row[0], "call_count": row[1] or 0}
            for row in least_result.all()
        ]

        return UsageStats(
            total_tool_calls=total_tool_calls,
            unique_tools_used=unique_tools_used,
            tools_never_called=tools_never_called,
            top_tools=top_tools,
            least_used_tools=least_used_tools,
        )


@router.get("/savings", response_model=TokenSavings)
async def get_token_savings(
    tenant_id: str = Depends(get_tenant_id),
    db: Database = Depends(get_db),
):
    async with db.session() as session:
        from sqlalchemy import func, select

        total_tools_result = await session.execute(
            select(func.count(Tool.id)).where(
                Tool.tenant_id == _parse_uuid(tenant_id, "tenant_id"),
                Tool.is_active,
            )
        )
        total_tools_in_catalog = total_tools_result.scalar() or 0

        total_requests_result = await session.execute(
            select(func.count(AuditLog.session_id.distinct())).where(
                AuditLog.tenant_id == _parse_uuid(tenant_id, "tenant_id"),
                AuditLog.event_type == "tool_call",
            )
        )
        total_requests = total_requests_result.scalar() or 0

        avg_tools_served = 0
        if total_requests > 0:
            avg_tools_result = await session.execute(
                select(
                    func.count(AuditLog.id).cast(float)
                    / func.count(AuditLog.session_id.distinct())
                ).where(
                    AuditLog.tenant_id == _parse_uuid(tenant_id, "tenant_id"),
                    AuditLog.event_type == "tool_call",
                )
            )
            avg_tools_served = avg_tools_result.scalar() or 0

        avg_tokens_per_tool = 150
        tokens_saved = (total_tools_in_catalog - avg_tools_served) * avg_tokens_per_tool * total_requests
        estimated_cost = tokens_saved / 1000 * 0.00001

        return TokenSavings(
            total_tools_in_catalog=total_tools_in_catalog,
            avg_tools_served_per_request=round(avg_tools_served, 2),
            avg_tokens_per_tool_schema=avg_tokens_per_tool,
            total_requests=total_requests,
            tokens_saved=max(0, tokens_saved),
            estimated_cost_saved_usd=estimated_cost,
        )


@router.get("/patterns", response_model=PatternsResponse)
async def get_patterns(
    tenant_id: str = Depends(get_tenant_id),
    db: Database = Depends(get_db),
):
    async with db.session() as session:
        from sqlalchemy import select

        result = await session.execute(
            select(ToolTransition)
            .where(ToolTransition.tenant_id == _parse_uuid(tenant_id, "tenant_id"))
            .where(ToolTransition.observation_count >= 10)
            .order_by(ToolTransition.probability.desc())
            .limit(50)
        )
        transitions = result.scalars().all()

        patterns_dict: dict[str, dict] = {}
        for t in transitions:
            key = f"{t.from_tool} -> {t.to_tool}"
            patterns_dict[key] = {
                "pattern": key,
                "confidence": t.probability,
                "sample_count": t.observation_count,
                "tool_set": [t.from_tool, t.to_tool],
            }

        patterns = list(patterns_dict.values())

        return PatternsResponse(patterns=patterns)
