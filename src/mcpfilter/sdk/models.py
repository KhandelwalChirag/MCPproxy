
from pydantic import BaseModel


class ServerResponse(BaseModel):
    id: str
    name: str
    transport_type: str
    health_status: str
    tool_count: int
    last_sync_at: str | None
    enabled: bool


class ToolResponse(BaseModel):
    id: str
    name: str
    server_id: str
    description: str | None
    domain: str
    tags: list[str] | None
    always_on: bool
    blacklisted: bool
    usage_count: int
    last_used_at: str | None


class SessionResponse(BaseModel):
    id: str
    agent_id: str | None
    task_intent: str | None
    taxonomy: str | None
    phase: str
    turn_count: int
    tool_count: int
    created_at: str
    last_activity_at: str
    ended_at: str | None


class UsageStats(BaseModel):
    total_tool_calls: int
    unique_tools_used: int
    tools_never_called: int
    top_tools: list[dict]
    least_used_tools: list[dict]


class HealthResponse(BaseModel):
    status: str
    version: str
    components: dict[str, str]


class SyncResponse(BaseModel):
    status: str
    tools_count: int = 0
    reason: str | None = None
