import uuid
from datetime import datetime
from typing import Optional
from sqlalchemy import (
    String,
    Integer,
    Float,
    Boolean,
    DateTime,
    Text,
    ForeignKey,
    Index,
    UniqueConstraint,
    Enum as SAEnum,
    JSON,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from sqlalchemy.ext.asyncio import AsyncAttrs
import enum


def uuid_str() -> str:
    return str(uuid.uuid4())


class Base(AsyncAttrs, DeclarativeBase):
    pass


class TenantPlan(str, enum.Enum):
    STARTER = "starter"
    GROWTH = "growth"
    SCALE = "scale"
    ENTERPRISE = "enterprise"


class TransportType(str, enum.Enum):
    STDIO = "stdio"
    SSE = "sse"
    HTTP = "http"


class TaskPhase(str, enum.Enum):
    EXPLORATION = "exploration"
    EXECUTION = "execution"
    VERIFICATION = "verification"
    INTEGRATION = "integration"


class ToolDomain(str, enum.Enum):
    FILESYSTEM = "filesystem"
    VERSION_CONTROL = "version_control"
    CODE_EXECUTION = "code_execution"
    TESTING = "testing"
    DATABASE = "database"
    PACKAGE_MANAGER = "package_manager"
    CI_CD = "ci_cd"
    MESSAGING = "messaging"
    EMAIL = "email"
    CALENDAR = "calendar"
    INFRASTRUCTURE = "infrastructure"
    DOCUMENTATION = "documentation"


class Tenant(Base):
    __tablename__ = "tenants"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uuid_str)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    plan: Mapped[TenantPlan] = mapped_column(SAEnum(TenantPlan), default=TenantPlan.STARTER)
    max_servers: Mapped[int] = mapped_column(Integer, default=3)
    max_sessions_per_day: Mapped[int] = mapped_column(Integer, default=500)
    max_tool_calls_per_day: Mapped[int] = mapped_column(Integer, default=5000)
    max_api_requests_per_min: Mapped[int] = mapped_column(Integer, default=60)
    custom_signal_weights: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    custom_taxonomy_rules: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    api_keys: Mapped[list["ApiKey"]] = relationship(back_populates="tenant", cascade="all, delete-orphan")
    servers: Mapped[list["MCPServer"]] = relationship(back_populates="tenant", cascade="all, delete-orphan")
    tools: Mapped[list["Tool"]] = relationship(back_populates="tenant", cascade="all, delete-orphan")
    sessions: Mapped[list["Session"]] = relationship(back_populates="tenant", cascade="all, delete-orphan")
    transitions: Mapped[list["ToolTransition"]] = relationship(back_populates="tenant", cascade="all, delete-orphan")


class ApiKey(Base):
    __tablename__ = "api_keys"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uuid_str)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    key_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    prefix: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    last_used_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    tenant: Mapped["Tenant"] = relationship(back_populates="api_keys")

    __table_args__ = (
        Index("ix_api_keys_key_hash", "key_hash"),
        Index("ix_api_keys_tenant_id", "tenant_id"),
    )


class MCPServer(Base):
    __tablename__ = "mcp_servers"
    __table_args__ = (
        Index("ix_mcp_servers_tenant_id", "tenant_id"),
        Index("ix_mcp_servers_name_tenant", "name", "tenant_id", unique=True),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uuid_str)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    transport_type: Mapped[TransportType] = mapped_column(SAEnum(TransportType), nullable=False)
    command: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)
    args: Mapped[Optional[list]] = mapped_column(JSON, nullable=True)
    env: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    url: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    health_status: Mapped[str] = mapped_column(String(32), default="unknown")
    last_health_check: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    last_sync_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    tool_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    tenant: Mapped["Tenant"] = relationship(back_populates="servers")
    tools: Mapped[list["Tool"]] = relationship(back_populates="server", cascade="all, delete-orphan")


class Tool(Base):
    __tablename__ = "tools"
    __table_args__ = (
        Index("ix_tools_tenant_id", "tenant_id"),
        Index("ix_tools_server_id", "server_id"),
        Index("ix_tools_name_tenant", "name", "tenant_id"),
        Index("ix_tools_domain", "domain"),
        Index("ix_tools_qdrant_id", "qdrant_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uuid_str)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    server_id: Mapped[str] = mapped_column(String(36), ForeignKey("mcp_servers.id", ondelete="CASCADE"), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    input_schema: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    domain: Mapped[ToolDomain] = mapped_column(SAEnum(ToolDomain), default=ToolDomain.FILESYSTEM)
    tags: Mapped[Optional[list[str]]] = mapped_column(JSON, nullable=True)
    qdrant_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    always_on: Mapped[bool] = mapped_column(Boolean, default=False)
    blacklisted: Mapped[bool] = mapped_column(Boolean, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    usage_count: Mapped[int] = mapped_column(Integer, default=0)
    last_used_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    tenant: Mapped["Tenant"] = relationship(back_populates="tools")
    server: Mapped["MCPServer"] = relationship(back_populates="tools")


class Session(Base):
    __tablename__ = "sessions"
    __table_args__ = (
        Index("ix_sessions_tenant_id", "tenant_id"),
        Index("ix_sessions_agent_id", "agent_id"),
        Index("ix_sessions_created_at", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uuid_str)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    agent_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    task_intent: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    task_intent_embedding: Mapped[Optional[list[float]]] = mapped_column(JSON, nullable=True)
    taxonomy: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    phase: Mapped[TaskPhase] = mapped_column(SAEnum(TaskPhase), default=TaskPhase.EXPLORATION)
    active_tool_ids: Mapped[Optional[list]] = mapped_column(JSON, nullable=True)
    tool_call_history: Mapped[Optional[list]] = mapped_column(JSON, nullable=True)
    message_window: Mapped[Optional[list]] = mapped_column(JSON, nullable=True)
    turn_count: Mapped[int] = mapped_column(Integer, default=0)
    context_hash: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    last_activity_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    ended_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    tenant: Mapped["Tenant"] = relationship(back_populates="sessions")
    tool_calls: Mapped[list["ToolCall"]] = relationship(back_populates="session", cascade="all, delete-orphan")
    audit_logs: Mapped[list["AuditLog"]] = relationship(back_populates="session", cascade="all, delete-orphan")


class ToolCall(Base):
    __tablename__ = "tool_calls"
    __table_args__ = (
        Index("ix_tool_calls_session_id", "session_id"),
        Index("ix_tool_calls_tenant_id", "tenant_id"),
        Index("ix_tool_calls_tool_name", "tool_name"),
        Index("ix_tool_calls_created_at", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uuid_str)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    session_id: Mapped[str] = mapped_column(String(36), ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False)
    tool_name: Mapped[str] = mapped_column(String(255), nullable=False)
    tool_id: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("tools.id", ondelete="SET NULL"), nullable=True)
    was_in_filtered_set: Mapped[bool] = mapped_column(Boolean, default=True)
    success: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    duration_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    phase_at_call: Mapped[TaskPhase] = mapped_column(SAEnum(TaskPhase), default=TaskPhase.EXPLORATION)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    session: Mapped["Session"] = relationship(back_populates="tool_calls")
    tool: Mapped[Optional["Tool"]] = relationship()


class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("ix_audit_logs_tenant_id", "tenant_id"),
        Index("ix_audit_logs_session_id", "session_id"),
        Index("ix_audit_logs_created_at", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uuid_str)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    session_id: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("sessions.id", ondelete="SET NULL"), nullable=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    tool_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    was_in_filtered_set: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    success: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    duration_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    phase: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    event_metadata: Mapped[Optional[dict]] = mapped_column("metadata", JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    session: Mapped[Optional["Session"]] = relationship(back_populates="audit_logs")


class ToolTransition(Base):
    __tablename__ = "tool_transitions"
    __table_args__ = (
        Index("ix_tool_transitions_tenant_id", "tenant_id"),
        Index("ix_tool_transitions_from_tool", "from_tool"),
        Index("ix_tool_transitions_pair", "tenant_id", "from_tool", "to_tool", unique=True),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uuid_str)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    from_tool: Mapped[str] = mapped_column(String(255), nullable=False)
    to_tool: Mapped[str] = mapped_column(String(255), nullable=False)
    observation_count: Mapped[int] = mapped_column(Integer, default=0)
    probability: Mapped[float] = mapped_column(Float, default=0.0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    tenant: Mapped["Tenant"] = relationship(back_populates="transitions")
