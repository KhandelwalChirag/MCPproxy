from typing import Optional
from ..core.models import ToolDomain
from ..core.logging import get_logger
import re

logger = get_logger(__name__)

DOMAIN_KEYWORDS = {
    ToolDomain.FILESYSTEM: ["read", "write", "file", "directory", "folder", "list", "delete", "mkdir", "path"],
    ToolDomain.VERSION_CONTROL: ["git", "commit", "branch", "pull", "push", "merge", "clone", "pull_request", "pr"],
    ToolDomain.CODE_EXECUTION: ["run", "execute", "command", "shell", "bash", "script", "build", "compile"],
    ToolDomain.TESTING: ["test", "coverage", "pytest", "jest", "unit", "integration", "verify"],
    ToolDomain.DATABASE: ["query", "sql", "database", "table", "schema", "select", "insert", "update"],
    ToolDomain.PACKAGE_MANAGER: ["install", "package", "npm", "pip", "dependency", "version"],
    ToolDomain.CI_CD: ["deploy", "build", "ci", "pipeline", "workflow", "release", "publish"],
    ToolDomain.MESSAGING: ["message", "slack", "chat", "send", "channel", "notification"],
    ToolDomain.EMAIL: ["email", "mail", "send", "inbox", "attachment"],
    ToolDomain.CALENDAR: ["calendar", "event", "schedule", "meeting", "appointment"],
    ToolDomain.INFRASTRUCTURE: ["server", "instance", "cloud", "vm", "container", "kubernetes", "docker"],
    ToolDomain.DOCUMENTATION: ["docs", "documentation", "readme", "guide", "api", "spec"],
}


class DomainClassifier:
    def classify(self, tool_name: str, description: Optional[str] = None) -> ToolDomain:
        text = f"{tool_name} {description or ''}".lower()
        
        scores: dict[ToolDomain, int] = {}
        for domain, keywords in DOMAIN_KEYWORDS.items():
            score = sum(1 for kw in keywords if kw in text)
            if score > 0:
                scores[domain] = score
        
        if not scores:
            return ToolDomain.FILESYSTEM
        
        return max(scores, key=scores.get)  # type: ignore

    def classify_batch(self, tools: list[dict]) -> dict[str, ToolDomain]:
        results = {}
        for tool in tools:
            name = tool.get("name", "")
            desc = tool.get("description")
            domain = self.classify(name, desc)
            results[name] = domain
            logger.debug("tool_domain_classified", tool=name, domain=domain.value)
        return results