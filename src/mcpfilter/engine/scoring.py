import numpy as np
from typing import Optional
from sentence_transformers import CrossEncoder

from ..core.config import SemanticConfig
from ..core.models import TaskPhase, ToolDomain
from ..core.logging import get_logger

logger = get_logger(__name__)

PHASE_DOMAINS = {
    TaskPhase.EXPLORATION: [ToolDomain.FILESYSTEM, ToolDomain.DOCUMENTATION, ToolDomain.CODE_EXECUTION],
    TaskPhase.EXECUTION: [ToolDomain.FILESYSTEM, ToolDomain.CODE_EXECUTION, ToolDomain.VERSION_CONTROL],
    TaskPhase.VERIFICATION: [ToolDomain.TESTING, ToolDomain.CODE_EXECUTION, ToolDomain.DATABASE],
    TaskPhase.INTEGRATION: [ToolDomain.VERSION_CONTROL, ToolDomain.CI_CD, ToolDomain.MESSAGING],
}

DEFAULT_TAXONOMY_RULES = {
    "frontend_development": {
        "always_include_domains": [ToolDomain.VERSION_CONTROL.value, ToolDomain.TESTING.value],
        "always_include_tools": [],
    },
    "backend_development": {
        "always_include_domains": [ToolDomain.VERSION_CONTROL.value, ToolDomain.TESTING.value, ToolDomain.API.value if hasattr(ToolDomain, 'API') else None],
        "always_include_tools": [],
    },
    "code_review": {
        "always_include_domains": [ToolDomain.FILESYSTEM.value, ToolDomain.CODE_EXECUTION.value],
        "always_include_tools": [],
    },
    "data_analysis": {
        "always_include_domains": [ToolDomain.CODE_EXECUTION.value],
        "always_include_tools": [],
    },
    "devops": {
        "always_include_domains": [ToolDomain.VERSION_CONTROL.value, ToolDomain.CODE_EXECUTION.value],
        "always_include_tools": [],
    },
    "communication": {
        "always_include_domains": [],
        "always_include_tools": [],
    },
}


class ScoringPipeline:
    def __init__(self, config: SemanticConfig):
        self.config = config
        self._cross_encoder: Optional[CrossEncoder] = None

    def score_tools(
        self,
        session: dict,
        candidate_tools: list[dict],
        semantic_scores: list[float],
        workflow_scores: dict[str, float],
    ) -> list[dict]:
        if not candidate_tools:
            return []

        w_sem = self.config.semantic_weight
        w_wf = self.config.workflow_weight
        w_phase = self.config.phase_weight
        w_tax = self.config.taxonomy_weight

        phase = TaskPhase(session.get("phase", "exploration"))
        taxonomy = session.get("taxonomy")

        phase_affinity = self._compute_phase_affinity(phase, candidate_tools)
        taxonomy_scores = self._compute_taxonomy_scores(taxonomy, candidate_tools)

        final_scores = []
        for i, tool in enumerate(candidate_tools):
            sem_score = semantic_scores[i] if i < len(semantic_scores) else 0.0
            wf_score = workflow_scores.get(tool["name"], 0.0)
            ph_score = phase_affinity.get(tool["name"], 0.0)
            tax_score = taxonomy_scores.get(tool["name"], 0.0)

            final_score = (w_sem * sem_score) + (w_wf * wf_score) + (w_phase * ph_score) + (w_tax * tax_score)

            final_scores.append({
                **tool,
                "scores": {
                    "semantic": sem_score,
                    "workflow": wf_score,
                    "phase": ph_score,
                    "taxonomy": tax_score,
                },
                "final_score": final_score,
            })

        final_scores.sort(key=lambda x: x["final_score"], reverse=True)
        return final_scores

    def _compute_phase_affinity(self, phase: TaskPhase, tools: list[dict]) -> dict[str, float]:
        preferred_domains = PHASE_DOMAINS.get(phase, [])
        scores = {}
        for tool in tools:
            tool_domain_str = tool.get("domain", "")
            try:
                tool_domain = ToolDomain(tool_domain_str)
            except ValueError:
                scores[tool["name"]] = 0.1
                continue
            
            if tool_domain in preferred_domains:
                scores[tool["name"]] = 1.0
            else:
                scores[tool["name"]] = 0.1
        return scores

    def _compute_taxonomy_scores(self, taxonomy: Optional[str], tools: list[dict]) -> dict[str, float]:
        if not taxonomy:
            return {t["name"]: 0.0 for t in tools}

        rule = DEFAULT_TAXONOMY_RULES.get(taxonomy, {"always_include_domains": []})
        always_include_domains = rule.get("always_include_domains", [])
        
        scores = {}
        for tool in tools:
            tool_domain_str = tool.get("domain", "")
            if tool_domain_str in always_include_domains:
                scores[tool["name"]] = 1.0
            else:
                scores[tool["name"]] = 0.0
        return scores

    def rerank(
        self,
        tools: list[dict],
        session: dict,
    ) -> list[dict]:
        if self.config.reranker_type == "local":
            return self._rerank_local(tools, session)
        elif self.config.reranker_type == "api":
            return self._rerank_api(tools, session)
        return tools[: self.config.reranker_top_n]

    def _rerank_local(self, tools: list[dict], session: dict) -> list[dict]:
        if self._cross_encoder is None:
            self._cross_encoder = CrossEncoder(self.config.reranker_model)
        
        if len(tools) <= self.config.reranker_top_n:
            return tools
        
        query = session.get("task_intent", "")
        if not query and session.get("message_window"):
            query = session["message_window"][-1]
        
        pairs = [(query, f"{t.get('name', '')}: {t.get('description', '')}") for t in tools]
        scores = self._cross_encoder.predict(pairs)
        
        if isinstance(scores, np.ndarray):
            scores = scores.tolist()
        
        scored = list(zip(tools, scores))
        scored.sort(key=lambda x: x[1], reverse=True)
        
        return [t for t, _ in scored[: self.config.reranker_top_n]]

    def _rerank_api(self, tools: list[dict], session: dict) -> list[dict]:
        logger.warning("API-based reranker not yet implemented, using scores")
        return tools[: self.config.reranker_top_n]