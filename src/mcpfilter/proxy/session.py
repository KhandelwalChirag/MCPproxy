import uuid
import hashlib
import json
from datetime import datetime
from typing import Optional
from ..core.models import Session, TaskPhase, ToolTransition
from ..core.redis_client import RedisClient
from ..core.logging import get_logger

logger = get_logger(__name__)


class SessionManager:
    def __init__(self, redis: RedisClient):
        self.redis = redis

    async def create_session(
        self,
        tenant_id: str,
        agent_id: Optional[str] = None,
        task_intent: Optional[str] = None,
        taxonomy: Optional[str] = None,
        task_intent_embedding: Optional[list[float]] = None,
        message: Optional[str] = None,
        db=None,
        semantic_engine=None,
    ) -> Session:
        session_id = str(uuid.uuid4())
        now = datetime.utcnow()

        final_intent = task_intent
        final_taxonomy = taxonomy
        final_embedding = task_intent_embedding

        if message and not task_intent and semantic_engine:
            try:
                intent_result = await semantic_engine.extract_and_classify_intent(
                    session_id=session_id,
                    message=message,
                )
                final_intent = intent_result.get("task_intent", "unknown")
                final_taxonomy = intent_result.get("taxonomy")
                phase_str = intent_result.get("phase", "exploration")

                if final_intent and final_intent != "unknown":
                    final_embedding = await semantic_engine.embedding.embed_single(final_intent)

                logger.info(
                    "intent_extracted",
                    session_id=session_id,
                    intent=final_intent,
                    taxonomy=final_taxonomy,
                    phase=phase_str,
                )
            except Exception as e:
                logger.warning("intent_extraction_failed", session_id=session_id, error=str(e))

        session_data = {
            "id": session_id,
            "tenant_id": tenant_id,
            "agent_id": agent_id,
            "task_intent": final_intent,
            "task_intent_embedding": final_embedding,
            "taxonomy": final_taxonomy,
            "phase": TaskPhase.EXPLORATION.value,
            "active_tool_ids": [],
            "tool_call_history": [],
            "message_window": [message] if message else [],
            "turn_count": 0,
            "context_hash": None,
            "last_activity_at": now.isoformat(),
            "created_at": now.isoformat(),
            "ended_at": None,
        }

        await self.redis.set_json(f"session:{session_id}", session_data, ttl_seconds=14400)
        logger.info("session_created", session_id=session_id, tenant_id=tenant_id, agent_id=agent_id)
        return session_data

    async def get_session(self, session_id: str) -> Optional[dict]:
        return await self.redis.get_json(f"session:{session_id}")

    async def update_session(self, session_id: str, updates: dict) -> None:
        session = await self.get_session(session_id)
        if session:
            session.update(updates)
            session["last_activity_at"] = datetime.utcnow().isoformat()
            new_hash = self._compute_context_hash(session)
            session["context_hash"] = new_hash
            await self.redis.set_json(f"session:{session_id}", session, ttl_seconds=14400)

    async def add_tool_call(
        self,
        session_id: str,
        tool_name: str,
        tool_id: Optional[str] = None,
    ) -> None:
        session = await self.get_session(session_id)
        if not session:
            return

        history = session.get("tool_call_history", [])
        history.append({
            "tool_name": tool_name,
            "tool_id": tool_id,
            "timestamp": datetime.utcnow().isoformat(),
        })
        session["tool_call_history"] = history

        active_ids = session.get("active_tool_ids", [])
        if tool_id and str(tool_id) not in active_ids:
            active_ids.append(str(tool_id))
        session["active_tool_ids"] = active_ids

        session["turn_count"] = session.get("turn_count", 0) + 1
        session["last_activity_at"] = datetime.utcnow().isoformat()

        new_hash = self._compute_context_hash(session)
        session["context_hash"] = new_hash

        await self.redis.set_json(f"session:{session_id}", session, ttl_seconds=14400)

    async def append_message(self, session_id: str, message: str) -> None:
        session = await self.get_session(session_id)
        if not session:
            return

        window = session.get("message_window", [])
        window.append(message)
        if len(window) > 5:
            window = window[-5:]
        session["message_window"] = window

        new_hash = self._compute_context_hash(session)
        session["context_hash"] = new_hash
        session["last_activity_at"] = datetime.utcnow().isoformat()
        await self.redis.set_json(f"session:{session_id}", session, ttl_seconds=14400)

    async def update_phase(self, session_id: str, phase: TaskPhase) -> None:
        session = await self.get_session(session_id)
        if session and session.get("phase") != phase.value:
            old_phase = session.get("phase")
            session["phase"] = phase.value
            session["last_activity_at"] = datetime.utcnow().isoformat()
            await self.redis.set_json(f"session:{session_id}", session, ttl_seconds=14400)
            logger.info("phase_transition", session_id=session_id, old_phase=old_phase, new_phase=phase.value)

    async def end_session(self, session_id: str, db=None) -> Optional[dict]:
        session = await self.get_session(session_id)
        if session:
            session["ended_at"] = datetime.utcnow().isoformat()
            logger.info("session_ended", session_id=session_id, tenant_id=session.get("tenant_id"))

            if db and session.get("tool_call_history"):
                await self._update_workflow_graph(db, session)

        return session

    async def _update_workflow_graph(self, db, session: dict) -> None:
        tenant_id = session.get("tenant_id")
        tool_history = session.get("tool_call_history", [])

        if len(tool_history) < 2:
            return

        from sqlalchemy import select
        from collections import Counter

        transitions = Counter()
        for i in range(len(tool_history) - 1):
            from_tool = tool_history[i].get("tool_name", "")
            to_tool = tool_history[i + 1].get("tool_name", "")
            if from_tool and to_tool and from_tool != to_tool:
                transitions[(from_tool, to_tool)] += 1

        async with db.session() as db_session:
            for (from_tool, to_tool), count in transitions.items():
                result = await db_session.execute(
                    select(ToolTransition).where(
                        ToolTransition.tenant_id == tenant_id,
                        ToolTransition.from_tool == from_tool,
                        ToolTransition.to_tool == to_tool,
                    )
                )
                existing = result.scalar_one_or_none()

                if existing:
                    new_count = existing.observation_count + count
                    existing.probability = existing.probability * 0.7 + (count / max(new_count, 10)) * 0.3
                    existing.observation_count = new_count
                    existing.updated_at = datetime.utcnow()
                else:
                    new_transition = ToolTransition(
                        tenant_id=tenant_id,
                        from_tool=from_tool,
                        to_tool=to_tool,
                        observation_count=count,
                        probability=min(1.0, count / 10.0),
                    )
                    db_session.add(new_transition)

            await db_session.commit()

        logger.info(
            "workflow_graph_updated",
            session_id=session["id"],
            tenant_id=tenant_id,
            transitions_count=len(transitions),
        )

    async def list_active_sessions(self, tenant_id: str, limit: int = 50) -> list[dict]:
        keys = await self.redis.scan_keys("session:*")
        sessions = []
        for key in keys[:limit]:
            session = await self.redis.get_json(key)
            if session and session.get("tenant_id") == tenant_id and not session.get("ended_at"):
                sessions.append(session)
        return sessions

    def _compute_context_hash(self, session: dict) -> str:
        components = [
            session.get("task_intent", ""),
            session.get("phase", ""),
            str(len(session.get("active_tool_ids", []))),
            session.get("message_window", [""])[-1] if session.get("message_window") else "",
        ]
        return hashlib.sha256("|".join(components).encode()).hexdigest()[:16]

    def detect_phase_from_tool_calls(self, tool_call_history: list[dict]) -> TaskPhase:
        if not tool_call_history:
            return TaskPhase.EXPLORATION

        recent = tool_call_history[-5:]
        write_tools = {"create_file", "edit_file", "write_file", "create_directory", "delete_file"}
        test_tools = {"run_tests", "get_test_results", "check_coverage", "run_test", "check_test"}
        version_control_tools = {"create_branch", "commit", "push", "create_pull_request", "merge", "create_pr"}

        write_count = sum(1 for c in recent if c.get("tool_name", "").lower() in write_tools)
        test_count = sum(1 for c in recent if c.get("tool_name", "").lower() in test_tools)
        vc_count = sum(1 for c in recent if c.get("tool_name", "").lower() in version_control_tools)

        if test_count >= 2:
            return TaskPhase.VERIFICATION
        elif vc_count >= 2:
            return TaskPhase.INTEGRATION
        elif write_count >= 2:
            return TaskPhase.EXECUTION
        return TaskPhase.EXPLORATION