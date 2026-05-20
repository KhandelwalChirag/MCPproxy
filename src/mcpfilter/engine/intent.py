from typing import Optional
from openai import AsyncOpenAI
import httpx

from ..core.config import OpenAIConfig, IntentExtractionConfig
from ..core.logging import get_logger

logger = get_logger(__name__)

PHASE_KEYWORDS = {
    "exploration": ["find", "search", "read", "explore", "understand", "look", "check", "list", "get"],
    "execution": ["create", "write", "edit", "update", "modify", "delete", "add", "implement", "build"],
    "verification": ["test", "verify", "validate", "check", "run", "assert", "coverage", "debug"],
    "integration": ["commit", "push", "merge", "deploy", "publish", "release", "pull_request", "create_branch"],
}

TAXONOMY_KEYWORDS = {
    "frontend_development": ["frontend", "ui", "react", "vue", "css", "html", "component", "button", "form"],
    "backend_development": ["api", "endpoint", "server", "database", "model", "service", "route", "controller"],
    "code_review": ["review", "pr", "pull_request", "comment", "approve", "changes"],
    "data_analysis": ["analyze", "data", "chart", "graph", "statistics", "pandas", "numpy"],
    "devops": ["deploy", "docker", "kubernetes", "ci", "cd", "build", "infrastructure"],
    "communication": ["message", "slack", "email", "notification", "send", "chat"],
}


class IntentExtractor:
    def __init__(self, config: OpenAIConfig):
        self.config = config
        self.intent_config = config.intent_extraction
        self._client: Optional[AsyncOpenAI] = None

    def _get_client(self) -> AsyncOpenAI:
        if self._client is None:
            api_key = self.intent_config.api_key or self.config.api_key
            api_url = self.intent_config.api_url or "https://api.openai.com/v1"
            self._client = AsyncOpenAI(api_key=api_key, base_url=api_url)
        return self._client

    async def extract_intent(
        self,
        session_id: str,
        first_message: Optional[str] = None,
    ) -> dict:
        if not first_message:
            return {
                "task_intent": "unknown",
                "taxonomy": None,
                "phase": "exploration",
            }

        try:
            client = self._get_client()
            response = await client.chat.completions.create(
                model=self.intent_config.model,
                messages=[
                    {
                        "role": "system",
                        "content": (
                            "Extract the task intent and classify the taxonomy from this agent message. "
                            "Respond with JSON with keys: task_intent (a short phrase), taxonomy (one of: "
                            "frontend_development, backend_development, code_review, data_analysis, devops, communication), "
                            "phase (one of: exploration, execution, verification, integration)."
                        ),
                    },
                    {"role": "user", "content": first_message},
                ],
                response_format={"type": "json_object"},
                timeout=self.intent_config.timeout_seconds,
            )
            import json
            content = response.choices[0].message.content or "{}"
            result = json.loads(content)
            return {
                "task_intent": result.get("task_intent", "unknown"),
                "taxonomy": result.get("taxonomy"),
                "phase": result.get("phase", "exploration"),
            }
        except Exception as e:
            logger.warning("intent_extraction_failed", session_id=session_id, error=str(e))
            return self._fallback_extraction(first_message)

    def _fallback_extraction(self, message: str) -> dict:
        message_lower = message.lower()
        
        taxonomy = None
        for tax, keywords in TAXONOMY_KEYWORDS.items():
            if any(kw in message_lower for kw in keywords):
                taxonomy = tax
                break
        
        phase = "exploration"
        for ph, keywords in PHASE_KEYWORDS.items():
            if any(kw in message_lower for kw in keywords):
                phase = ph
                break
        
        return {
            "task_intent": message[:100] if len(message) > 100 else message,
            "taxonomy": taxonomy,
            "phase": phase,
        }