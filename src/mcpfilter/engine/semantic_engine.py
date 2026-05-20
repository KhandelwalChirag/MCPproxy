from typing import Optional
from sqlalchemy import select

from .embedding import EmbeddingService
from .intent import IntentExtractor
from .scoring import ScoringPipeline, DEFAULT_TAXONOMY_RULES
from ..core.config import Config
from ..core.models import TaskPhase, ToolTransition
from ..core.redis_client import RedisClient
from ..core.logging import get_logger

logger = get_logger(__name__)


class SemanticEngine:
    def __init__(
        self,
        config: Config,
        embedding_service: EmbeddingService,
        intent_extractor: IntentExtractor,
        qdrant_client,
        redis_client: RedisClient,
        db=None,
    ):
        self.config = config
        self.embedding = embedding_service
        self.intent = intent_extractor
        self.qdrant = qdrant_client
        self.redis = redis_client
        self.db = db
        self.scoring = ScoringPipeline(config.semantic)

    async def get_filtered_tools(
        self,
        session: dict,
        candidate_tools: list[dict],
    ) -> list[dict]:
        tenant_id = session.get("tenant_id", "default")

        query = self._build_retrieval_query(session)
        query_vector = await self.embedding.embed_single(query)

        try:
            qdrant_results = self.qdrant.search(
                tenant_id=tenant_id,
                query_vector=query_vector,
                limit=self.config.semantic.ann_candidate_count,
            )
        except Exception:
            qdrant_results = []

        tool_id_to_score = {str(r["id"]): r["score"] for r in qdrant_results}

        semantic_scores = []
        tools_with_semantic = []
        for tool in candidate_tools:
            tool_id = str(tool.get("id", ""))
            score = tool_id_to_score.get(tool_id, 0.0)
            semantic_scores.append(score)
            tools_with_semantic.append(tool)

        workflow_scores = await self._get_workflow_scores(
            tenant_id=tenant_id,
            recent_tools=[c.get("tool_name", "") for c in session.get("tool_call_history", [])[-5:]],
            all_tool_names=[t["name"] for t in candidate_tools],
        )

        scored = self.scoring.score_tools(
            session=session,
            candidate_tools=tools_with_semantic,
            semantic_scores=semantic_scores,
            workflow_scores=workflow_scores,
        )

        reranked = self.scoring.rerank(scored, session)

        logger.debug(
            "semantic_scoring_complete",
            session_id=session.get("id"),
            candidates=len(candidate_tools),
            returned=len(reranked),
        )

        return reranked

    async def score_tools(
        self,
        session: dict,
        candidate_tools: list[dict],
    ) -> list[dict]:
        return await self.get_filtered_tools(session, candidate_tools)

    def _build_retrieval_query(self, session: dict) -> str:
        components = []

        if session.get("task_intent"):
            components.append(session["task_intent"])

        if session.get("message_window"):
            recent = session["message_window"][-1]
            if recent:
                components.append(recent)

        if session.get("phase"):
            components.append(f"Current phase: {session['phase']}")

        last_call = session.get("tool_call_history", [])
        if last_call:
            last_tool = last_call[-1].get("tool_name", "")
            if last_tool:
                components.append(f"Last tool used: {last_tool}")

        return " | ".join(components) if components else "general tool access"

    async def _get_workflow_scores(
        self,
        tenant_id: str,
        recent_tools: list[str],
        all_tool_names: list[str],
    ) -> dict[str, float]:
        scores = {name: 0.0 for name in all_tool_names}

        if not recent_tools:
            return scores

        for recent_tool in recent_tools[-3:]:
            transitions = await self._get_likely_transitions(tenant_id, recent_tool)
            for tool, prob in transitions.items():
                if tool in scores:
                    scores[tool] = max(scores[tool], prob)

        return scores

    async def _get_likely_transitions(
        self,
        tenant_id: str,
        from_tool: str,
    ) -> dict[str, float]:
        if not self.db:
            return {}

        try:
            async with self.db.session() as session:
                result = await session.execute(
                    select(ToolTransition).where(
                        ToolTransition.tenant_id == tenant_id,
                        ToolTransition.from_tool == from_tool,
                        ToolTransition.observation_count >= 10,
                    )
                )
                transitions = result.scalars().all()

                return {t.to_tool: t.probability for t in transitions}
        except Exception as e:
            logger.warning("workflow_graph_lookup_failed", tenant_id=tenant_id, from_tool=from_tool, error=str(e))
            return {}

    async def check_context_drift(
        self,
        session: dict,
        current_message: str,
    ) -> bool:
        if not session.get("task_intent_embedding") or not current_message:
            return False

        try:
            current_embedding = await self.embedding.embed_single(current_message)
            original_embedding = session["task_intent_embedding"]

            similarity = self.embedding.cosine_similarity(current_embedding, original_embedding)
            drift = 1.0 - similarity

            if drift > self.config.semantic.drift_threshold:
                logger.info(
                    "context_drift_detected",
                    session_id=session.get("id"),
                    drift_score=drift,
                    threshold=self.config.semantic.drift_threshold,
                )
                return True
        except Exception as e:
            logger.warning("drift_check_failed", session_id=session.get("id"), error=str(e))

        return False

    async def extract_and_classify_intent(
        self,
        session_id: str,
        message: str,
    ) -> dict:
        return await self.intent.extract_intent(session_id, message)

    def get_phase_affinity_matrix(self) -> dict:
        return {
            phase.value: [d.value for d in domains]
            for phase, domains in {
                TaskPhase.EXPLORATION: [],
                TaskPhase.EXECUTION: [],
                TaskPhase.VERIFICATION: [],
                TaskPhase.INTEGRATION: [],
            }.items()
        }

    def get_taxonomy_rules(self, taxonomy: Optional[str]) -> dict:
        return DEFAULT_TAXONOMY_RULES.get(taxonomy, {"always_include_domains": [], "always_include_tools": []})