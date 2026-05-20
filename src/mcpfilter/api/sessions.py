from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, field_validator
from typing import Optional
from uuid import UUID

from .auth import get_tenant_id, get_db
from ..core.models import Session, TaskPhase
from ..core.database import Database

router = APIRouter()


def _parse_uuid(value: str, field_name: str = "id") -> str:
    try:
        return str(UUID(value))
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid {field_name}: must be a valid UUID")


class SessionResponse(BaseModel):
    id: str
    agent_id: Optional[str]
    task_intent: Optional[str]
    taxonomy: Optional[str]
    phase: str
    turn_count: int
    tool_count: int
    created_at: str
    last_activity_at: str
    ended_at: Optional[str]


class SessionDetailResponse(BaseModel):
    id: str
    agent_id: Optional[str]
    task_intent: Optional[str]
    taxonomy: Optional[str]
    phase: str
    turn_count: int
    active_tool_ids: list[str]
    tool_call_history: list[dict]
    message_window: list[str]
    context_hash: Optional[str]
    created_at: str
    last_activity_at: str
    ended_at: Optional[str]
    drift_events: list[dict] = []
    refresh_events: list[dict] = []


class SessionListResponse(BaseModel):
    sessions: list[SessionResponse]
    total: int


@router.get("", response_model=SessionListResponse)
async def list_sessions(
    active_only: bool = Query(False),
    limit: int = Query(50, ge=1, le=100),
    tenant_id: str = Depends(get_tenant_id),
    db: Database = Depends(get_db),
):
    async with db.session() as session:
        from sqlalchemy import select

        base_query = select(Session).where(Session.tenant_id == _parse_uuid(tenant_id, "tenant_id"))

        if active_only:
            base_query = base_query.where(Session.ended_at.is_(None))

        base_query = base_query.order_by(Session.created_at.desc()).limit(limit)

        result = await session.execute(base_query)
        sessions = result.scalars().all()

        return SessionListResponse(
            sessions=[
                SessionResponse(
                    id=str(s.id),
                    agent_id=s.agent_id,
                    task_intent=s.task_intent,
                    taxonomy=s.taxonomy,
                    phase=s.phase.value if s.phase else "exploration",
                    turn_count=s.turn_count or 0,
                    tool_count=len(s.active_tool_ids or []),
                    created_at=s.created_at.isoformat() if s.created_at else "",
                    last_activity_at=s.last_activity_at.isoformat() if s.last_activity_at else "",
                    ended_at=s.ended_at.isoformat() if s.ended_at else None,
                )
                for s in sessions
            ],
            total=len(sessions),
        )


@router.get("/{session_id}", response_model=SessionDetailResponse)
async def get_session(
    session_id: str,
    tenant_id: str = Depends(get_tenant_id),
    db: Database = Depends(get_db),
):
    async with db.session() as session:
        from sqlalchemy import select

        result = await session.execute(
            select(Session).where(
                Session.id == _parse_uuid(session_id, "session_id"),
                Session.tenant_id == _parse_uuid(tenant_id, "tenant_id"),
            )
        )
        s = result.scalar_one_or_none()

        if not s:
            raise HTTPException(status_code=404, detail="Session not found")

        return SessionDetailResponse(
            id=str(s.id),
            agent_id=s.agent_id,
            task_intent=s.task_intent,
            taxonomy=s.taxonomy,
            phase=s.phase.value if s.phase else "exploration",
            turn_count=s.turn_count or 0,
            active_tool_ids=s.active_tool_ids or [],
            tool_call_history=s.tool_call_history or [],
            message_window=s.message_window or [],
            context_hash=s.context_hash,
            created_at=s.created_at.isoformat() if s.created_at else "",
            last_activity_at=s.last_activity_at.isoformat() if s.last_activity_at else "",
            ended_at=s.ended_at.isoformat() if s.ended_at else None,
        )


@router.post("/{session_id}/end", response_model=SessionResponse)
async def end_session(
    session_id: str,
    tenant_id: str = Depends(get_tenant_id),
    db: Database = Depends(get_db),
):
    from datetime import datetime
    from sqlalchemy import update

    async with db.session() as session:
        from sqlalchemy import select

        result = await session.execute(
            select(Session).where(
                Session.id == _parse_uuid(session_id, "session_id"),
                Session.tenant_id == _parse_uuid(tenant_id, "tenant_id"),
            )
        )
        s = result.scalar_one_or_none()

        if not s:
            raise HTTPException(status_code=404, detail="Session not found")

        s.ended_at = datetime.utcnow()
        await session.commit()
        await session.refresh(s)

        return SessionResponse(
            id=str(s.id),
            agent_id=s.agent_id,
            task_intent=s.task_intent,
            taxonomy=s.taxonomy,
            phase=s.phase.value if s.phase else "exploration",
            turn_count=s.turn_count or 0,
            tool_count=len(s.active_tool_ids or []),
            created_at=s.created_at.isoformat() if s.created_at else "",
            last_activity_at=s.last_activity_at.isoformat() if s.last_activity_at else "",
            ended_at=s.ended_at.isoformat() if s.ended_at else None,
        )