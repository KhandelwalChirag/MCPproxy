from pydantic import BaseModel
from typing import Optional


class ServerResponse(BaseModel):
    id: str
    name: str
    transport_type: str
    health_status: str
    tool_count: int
    last_sync_at: Optional[str]
    enabled: bool


class ToolResponse(BaseModel):
    id: str
    name: str
    server_id: str
    description: Optional[str]
    domain: str
    tags: Optional[list[str]]
    always_on: bool
    blacklisted: bool
    usage_count: int
    last_used_at: Optional[str]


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
    reason: Optional[str] = None
