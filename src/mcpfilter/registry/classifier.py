import re

from ..core.logging import get_logger
from ..core.models import ToolDomain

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
    def classify(self, tool_name: str, description: str | None = None) -> ToolDomain:
        text = f"{tool_name} {description or ''}".lower()

        # Exact match logic can be tricky if we just check `kw in text`. Let's use word boundaries to be more robust.

        scores: dict[ToolDomain, int] = {}
        for domain, keywords in DOMAIN_KEYWORDS.items():
            score = 0
            normalized_text = text.replace("_", " ").replace("-", " ")
            for kw in keywords:
                # Use a slightly looser match since tool names might use underscores
                # like 'list_tables' -> 'list' and 'tables'
                # Let's replace underscores and hyphens with spaces for the regex
                normalized_kw = kw.replace("_", " ").replace("-", " ")
                if re.search(r"\b" + re.escape(normalized_kw) + r"\b", normalized_text):
                    score += 1
            if score > 0:
                scores[domain] = score

        if not scores:
            return ToolDomain.FILESYSTEM

        if ToolDomain.TESTING in scores and ToolDomain.CODE_EXECUTION in scores:
            scores[ToolDomain.TESTING] += scores[ToolDomain.CODE_EXECUTION]

        if ToolDomain.DATABASE in scores and ToolDomain.CODE_EXECUTION in scores:
            scores[ToolDomain.DATABASE] += scores[ToolDomain.CODE_EXECUTION]

        if ToolDomain.DATABASE in scores and ToolDomain.FILESYSTEM in scores:
            scores[ToolDomain.DATABASE] += scores[ToolDomain.FILESYSTEM]

        best_domain = max(scores, key=scores.get)
        return best_domain  # type: ignore

    def classify_batch(self, tools: list[dict]) -> dict[str, ToolDomain]:
        results = {}
        for tool in tools:
            name = tool.get("name", "")
            desc = tool.get("description")
            domain = self.classify(name, desc)
            results[name] = domain
            logger.debug("tool_domain_classified", tool=name, domain=domain.value)
        return results
