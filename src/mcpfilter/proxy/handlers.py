from typing import Optional
from ..core.models import TaskPhase, Tool
from ..core.logging import get_logger
from ..core.metrics import (
    TOOLS_LIST_REQUESTS,
    TOOLS_CALL_REQUESTS,
    TOOLS_LIST_DURATION,
    FILTERED_OUT_TOOL_CALLS,
)

logger = get_logger(__name__)


class ToolListHandler:
    def __init__(
        self,
        session_manager,
        semantic_engine,
        tool_registry,
        redis_client,
        config,
    ):
        self.session_manager = session_manager
        self.semantic_engine = semantic_engine
        self.tool_registry = tool_registry
        self.redis = redis_client
        self.config = config

    async def handle(
        self,
        session_id: str,
        include_inactive_tools: bool = False,
    ) -> list[dict]:
        import time
        start = time.monotonic()

        session = await self.session_manager.get_session(session_id)
        if not session:
            logger.warning("tools_list_no_session", session_id=session_id)
            TOOLS_LIST_REQUESTS.labels(cache_hit="false").inc()
            return []

        context_hash = session.get("context_hash", "") or ""
        cache_key = f"tools_list:{session_id}:{context_hash}"

        cached = await self.redis.get_json(cache_key)
        if cached:
            logger.debug("tools_list_cache_hit", session_id=session_id)
            TOOLS_LIST_REQUESTS.labels(cache_hit="true").inc()
            TOOLS_LIST_DURATION.observe(time.monotonic() - start)
            return cached

        TOOLS_LIST_REQUESTS.labels(cache_hit="false").inc()

        candidate_tools = await self.tool_registry.get_all_tools(session["tenant_id"])

        if session.get("active_tool_ids"):
            active_ids = set(session["active_tool_ids"])
            for tool in candidate_tools:
                if str(tool["id"]) in active_ids:
                    tool["force_include"] = True

        filtered = await self.semantic_engine.score_tools(
            session=session,
            candidate_tools=candidate_tools,
        )

        max_tools = self.config.proxy.max_tools_returned
        always_on_tools = [t for t in filtered if t.get("force_include") or t.get("always_on")]
        other_tools = [t for t in filtered if not t.get("force_include") and not t.get("always_on")]

        available_slots = max_tools - len(always_on_tools)
        result = always_on_tools[:max_tools] + other_tools[:max(0, available_slots)]

        for tool in result:
            tool.pop("scores", None)
            tool.pop("final_score", None)

        refresh_tool = {
            "name": "__mcp_refresh_tools",
            "description": "Refresh the tool set based on a new task context",
            "input_schema": {
                "type": "object",
                "properties": {
                    "new_context": {
                        "type": "string",
                        "description": "Description of the new task context",
                    },
                    "keep_current": {
                        "type": "boolean",
                        "description": "Keep currently active tools (default: true)",
                        "default": True,
                    },
                },
                "required": ["new_context"],
            },
            "always_on": True,
            "force_include": True,
            "domain": "meta",
        }
        result.append(refresh_tool)

        await self.redis.set_json(cache_key, result, ttl_seconds=self.config.redis.cache_ttl_seconds)
        TOOLS_LIST_DURATION.observe(time.monotonic() - start)

        logger.debug(
            "tools_list_cache_miss",
            session_id=session_id,
            tool_count=len(result),
            cache_hit=False,
        )

        return result

    async def invalidate_cache(self, session_id: str) -> None:
        keys = await self.redis.scan_keys(f"tools_list:{session_id}:*")
        for key in keys:
            await self.redis.delete(key)
        logger.debug("tools_list_cache_invalidated", session_id=session_id)


class ToolCallHandler:
    def __init__(
        self,
        session_manager,
        tool_registry,
        audit_logger,
        config,
        semantic_engine,
        redis_client,
    ):
        self.session_manager = session_manager
        self.tool_registry = tool_registry
        self.audit_logger = audit_logger
        self.config = config
        self.semantic_engine = semantic_engine
        self.redis = redis_client

    async def handle(
        self,
        session_id: str,
        tool_name: str,
        arguments: Optional[dict] = None,
    ) -> dict:
        import time
        start = time.monotonic()

        session = await self.session_manager.get_session(session_id)
        if not session:
            return {"error": "Session not found", "success": False}

        tenant_id = session["tenant_id"]

        tool_record = await self.tool_registry.get_tool_by_name(tenant_id, tool_name)
        was_in_filtered = True
        if tool_record:
            tool_id = str(tool_record["id"])
            active_ids = session.get("active_tool_ids", [])
            if tool_id not in active_ids:
                was_in_filtered = False
                logger.warning(
                    "tool_called_outside_filtered_set",
                    session_id=session_id,
                    tool_name=tool_name,
                    tool_id=tool_id,
                )
                FILTERED_OUT_TOOL_CALLS.inc()
        else:
            was_in_filtered = False

        try:
            if tool_name == "__mcp_refresh_tools":
                result = await self._handle_refresh(session, arguments)
            else:
                result = await self.tool_registry.call_tool(
                    tenant_id=tenant_id,
                    tool_name=tool_name,
                    arguments=arguments or {},
                )

            duration_ms = int((time.monotonic() - start) * 1000)

            await self.session_manager.add_tool_call(
                session_id=session_id,
                tool_name=tool_name,
                tool_id=tool_record["id"] if tool_record else None,
            )

            await self.audit_logger.log_tool_call(
                tenant_id=tenant_id,
                session_id=session_id,
                tool_name=tool_name,
                was_in_filtered_set=was_in_filtered,
                success=True,
                duration_ms=duration_ms,
                phase=session.get("phase", "exploration"),
            )

            await self._check_phase_transition(session_id, session)
            await self._check_drift(session_id, session, arguments)

            TOOLS_CALL_REQUESTS.labels(tool_name=tool_name, success="true").inc()
            return result

        except Exception as e:
            duration_ms = int((time.monotonic() - start) * 1000)
            logger.error("tool_call_failed", session_id=session_id, tool_name=tool_name, error=str(e))

            await self.audit_logger.log_tool_call(
                tenant_id=tenant_id,
                session_id=session_id,
                tool_name=tool_name,
                was_in_filtered_set=was_in_filtered,
                success=False,
                duration_ms=duration_ms,
                phase=session.get("phase", "exploration"),
            )

            TOOLS_CALL_REQUESTS.labels(tool_name=tool_name, success="false").inc()
            return {"error": str(e), "success": False}

    async def _handle_refresh(self, session: dict, arguments: Optional[dict]) -> dict:
        new_context = arguments.get("new_context", "") if arguments else ""
        keep_current = arguments.get("keep_current", True) if arguments else True

        logger.info(
            "refresh_tool_invoked",
            session_id=session["id"],
            new_context=new_context,
            keep_current=keep_current,
        )

        await self.invalidate_cache(session["id"])

        if new_context:
            intent_result = await self.semantic_engine.extract_and_classify_intent(
                session_id=session["id"],
                message=new_context,
            )

            task_intent = intent_result.get("task_intent", "unknown")
            taxonomy = intent_result.get("taxonomy")
            new_phase = intent_result.get("phase", "exploration")

            embedding = None
            if task_intent and task_intent != "unknown":
                embedding = await self.semantic_engine.embedding.embed_single(task_intent)

            updates = {
                "task_intent": task_intent,
                "taxonomy": taxonomy,
                "phase": new_phase,
                "task_intent_embedding": embedding,
            }

            if not keep_current:
                updates["active_tool_ids"] = []
                updates["tool_call_history"] = []

            await self.session_manager.update_session(session["id"], updates)

            old_taxonomy = session.get("taxonomy")
            await self.audit_logger.log_refresh_invoked(
                tenant_id=session["tenant_id"],
                session_id=session["id"],
                old_taxonomy=old_taxonomy,
                new_taxonomy=taxonomy,
                keep_current=keep_current,
            )

        return {
            "success": True,
            "message": "Cache invalidated and context updated. Next tools/list call will use new context.",
            "new_context": new_context,
            "keep_current": keep_current,
        }

    async def invalidate_cache(self, session_id: str) -> None:
        keys = await self.redis.scan_keys(f"tools_list:{session_id}:*")
        for key in keys:
            await self.redis.delete(key)
        logger.debug("cache_invalidated", session_id=session_id)

    async def _check_phase_transition(self, session_id: str, session: dict) -> None:
        tool_history = session.get("tool_call_history", [])
        new_phase = self.session_manager.detect_phase_from_tool_calls(tool_history)

        if session.get("phase") != new_phase.value:
            old_phase = session.get("phase")
            await self.session_manager.update_phase(session_id, new_phase)
            await self.invalidate_cache(session_id)

            await self.audit_logger.log_phase_transition(
                tenant_id=session["tenant_id"],
                session_id=session_id,
                old_phase=old_phase,
                new_phase=new_phase.value,
            )

    async def _check_drift(self, session_id: str, session: dict, arguments: Optional[dict]) -> None:
        if arguments:
            message = arguments.get("new_context") or str(arguments)
        else:
            message = None

        if message and session.get("task_intent_embedding"):
            drift_detected = await self.semantic_engine.check_context_drift(session, message)

            if drift_detected:
                await self.invalidate_cache(session_id)

                intent_result = await self.semantic_engine.extract_and_classify_intent(
                    session_id=session_id,
                    message=message,
                )

                if intent_result.get("task_intent") and intent_result.get("task_intent") != "unknown":
                    embedding = await self.semantic_engine.embedding.embed_single(intent_result["task_intent"])
                    await self.session_manager.update_session(session_id, {
                        "task_intent": intent_result["task_intent"],
                        "taxonomy": intent_result.get("taxonomy"),
                        "task_intent_embedding": embedding,
                    })

                await self.audit_logger.log_drift_detected(
                    tenant_id=session["tenant_id"],
                    session_id=session_id,
                    drift_score=0.0,
                    threshold=self.config.semantic.drift_threshold,
                )