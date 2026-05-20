from datetime import datetime
from typing import Optional

from ..core.models import AuditLog
from ..core.logging import get_logger

logger = get_logger(__name__)


class AuditLogger:
    def __init__(self, db):
        self.db = db

    async def log_tool_call(
        self,
        tenant_id: str,
        session_id: str,
        tool_name: str,
        was_in_filtered_set: bool,
        success: bool,
        duration_ms: int,
        phase: str,
        error_message: Optional[str] = None,
    ) -> None:
        async with self.db.session() as session:
            log_entry = AuditLog(
                tenant_id=tenant_id,
                session_id=session_id if session_id else None,
                event_type="tool_call",
                tool_name=tool_name,
                was_in_filtered_set=was_in_filtered_set,
                success=success,
                duration_ms=duration_ms,
                phase=phase,
                event_metadata={"tool_call_failure": True} if error_message else None,
            )
            session.add(log_entry)
            await session.commit()

        logger.info(
            "tool_call_audited",
            tenant_id=tenant_id,
            session_id=session_id,
            tool_name=tool_name,
            was_in_filtered_set=was_in_filtered_set,
            success=success,
            duration_ms=duration_ms,
        )

    async def log_session_created(
        self,
        tenant_id: str,
        session_id: str,
        agent_id: Optional[str] = None,
    ) -> None:
        logger.info("session_created", tenant_id=tenant_id, session_id=session_id, agent_id=agent_id)

    async def log_session_ended(
        self,
        tenant_id: str,
        session_id: str,
        duration_seconds: int,
    ) -> None:
        logger.info("session_ended", tenant_id=tenant_id, session_id=session_id, duration_seconds=duration_seconds)

    async def log_drift_detected(
        self,
        tenant_id: str,
        session_id: str,
        drift_score: float,
        threshold: float,
    ) -> None:
        async with self.db.session() as session:
            log_entry = AuditLog(
                tenant_id=tenant_id,
                session_id=session_id if session_id else None,
                event_type="context_drift",
                event_metadata={"drift_score": drift_score, "threshold": threshold},
            )
            session.add(log_entry)
            await session.commit()

        logger.info(
            "context_drift_detected",
            tenant_id=tenant_id,
            session_id=session_id,
            drift_score=drift_score,
            threshold=threshold,
        )

    async def log_phase_transition(
        self,
        tenant_id: str,
        session_id: str,
        old_phase: str,
        new_phase: str,
    ) -> None:
        async with self.db.session() as session:
            log_entry = AuditLog(
                tenant_id=tenant_id,
                session_id=session_id if session_id else None,
                event_type="phase_transition",
                event_metadata={"old_phase": old_phase, "new_phase": new_phase},
            )
            session.add(log_entry)
            await session.commit()

        logger.info(
            "phase_transition",
            tenant_id=tenant_id,
            session_id=session_id,
            old_phase=old_phase,
            new_phase=new_phase,
        )

    async def log_refresh_invoked(
        self,
        tenant_id: str,
        session_id: str,
        old_taxonomy: Optional[str],
        new_taxonomy: Optional[str],
        keep_current: bool,
    ) -> None:
        async with self.db.session() as session:
            log_entry = AuditLog(
                tenant_id=tenant_id,
                session_id=session_id if session_id else None,
                event_type="refresh_invoked",
                event_metadata={
                    "old_taxonomy": old_taxonomy,
                    "new_taxonomy": new_taxonomy,
                    "keep_current": keep_current,
                },
            )
            session.add(log_entry)
            await session.commit()

        logger.info(
            "refresh_tool_invoked",
            tenant_id=tenant_id,
            session_id=session_id,
            old_taxonomy=old_taxonomy,
            new_taxonomy=new_taxonomy,
            keep_current=keep_current,
        )

    async def log_sync_started(
        self,
        tenant_id: str,
        server_id: str,
        server_name: str,
    ) -> None:
        logger.info("sync_started", tenant_id=tenant_id, server_id=server_id, server_name=server_name)

    async def log_sync_completed(
        self,
        tenant_id: str,
        server_id: str,
        tools_count: int,
        duration_ms: int,
    ) -> None:
        logger.info(
            "sync_completed",
            tenant_id=tenant_id,
            server_id=server_id,
            tools_count=tools_count,
            duration_ms=duration_ms,
        )

    async def log_sync_failed(
        self,
        tenant_id: str,
        server_id: str,
        error: str,
    ) -> None:
        logger.error("sync_failed", tenant_id=tenant_id, server_id=server_id, error=error)
