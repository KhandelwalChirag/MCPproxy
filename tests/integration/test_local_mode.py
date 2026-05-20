import asyncio
import json
import os
import tempfile
import pytest
from pathlib import Path
from unittest.mock import AsyncMock, patch, MagicMock

from mcpfilter.core.config import Config
from mcpfilter.core.sqlite_database import SQLiteDatabase
from mcpfilter.core.memory_cache import MemoryCache
from mcpfilter.core.numpy_vector_store import NumpyVectorStore
from mcpfilter.registry.registry import ToolRegistry
from mcpfilter.proxy.session import SessionManager
from mcpfilter.engine.embedding import EmbeddingService
from mcpfilter.engine.semantic_engine import SemanticEngine
from mcpfilter.registry.classifier import DomainClassifier
from mcpfilter.proxy.handlers import ToolListHandler, ToolCallHandler
from mcpfilter.core.audit import AuditLogger


@pytest.fixture
def local_config():
    config_content = """
[mode]
mode = "local"

[proxy]
port = 3000
management_port = 3002

[openai.embedding]
provider = "local"
model = "all-MiniLM-L6-v2"
batch_size = 100

[openai.intent_extraction]
model = "gpt-4o-mini"
timeout_seconds = 2

[sync]
interval_seconds = 300
batch_size = 100
"""
    with tempfile.NamedTemporaryFile(mode="w", suffix=".toml", delete=False) as f:
        f.write(config_content)
        f.flush()
        yield f.name
    os.unlink(f.name)


@pytest.fixture
async def local_backends(local_config):
    cfg = Config.load(config_path=local_config)
    db = SQLiteDatabase(cfg.database.url or "sqlite+aiosqlite:///./test_mcpfilter.db")
    redis_client = MemoryCache(tenant_id="local")
    qdrant = NumpyVectorStore()

    await db.create_tables()
    await redis_client.connect()
    qdrant.connect()

    yield cfg, db, redis_client, qdrant

    await redis_client.disconnect()
    qdrant.disconnect()
    await db.close()

    db_path = Path("test_mcpfilter.db")
    if db_path.exists():
        db_path.unlink()


@pytest.mark.asyncio
async def test_local_mode_db_operations(local_backends):
    cfg, db, redis_client, qdrant = local_backends

    async with db.session() as session:
        from sqlalchemy import select, func
        from mcpfilter.core.models import MCPServer

        result = await session.execute(select(func.count(MCPServer.id)))
        count = result.scalar()
        assert count == 0


@pytest.mark.asyncio
async def test_local_mode_memory_cache(local_backends):
    cfg, db, redis_client, qdrant = local_backends

    await redis_client.set("test_key", "test_value")
    value = await redis_client.get("test_key")
    assert value == "test_value"

    await redis_client.set_json("test_json", {"key": "value"})
    json_value = await redis_client.get_json("test_json")
    assert json_value == {"key": "value"}

    assert await redis_client.exists("test_key") is True
    await redis_client.delete("test_key")
    assert await redis_client.exists("test_key") is False


@pytest.mark.asyncio
async def test_local_mode_numpy_vector_store(local_backends):
    cfg, db, redis_client, qdrant = local_backends

    qdrant.create_collection("local")

    vectors = [
        {"id": "1", "vector": [0.1, 0.2, 0.3], "payload": {"name": "tool_a"}},
        {"id": "2", "vector": [0.4, 0.5, 0.6], "payload": {"name": "tool_b"}},
    ]
    qdrant.upsert_vectors("local", vectors)

    results = qdrant.search("local", [0.1, 0.2, 0.3], limit=2)
    assert len(results) == 2
    assert results[0]["payload"]["name"] == "tool_a"

    qdrant.delete_vectors("local", ["1"])
    results = qdrant.search("local", [0.1, 0.2, 0.3], limit=2)
    assert len(results) == 1


@pytest.mark.asyncio
async def test_local_mode_session_management(local_backends):
    cfg, db, redis_client, qdrant = local_backends

    session_manager = SessionManager(redis_client)
    session = await session_manager.create_session(
        tenant_id="local",
        agent_id="test-agent",
        task_intent="read files from disk",
    )

    assert session is not None
    assert session["agent_id"] == "test-agent"
    assert session["task_intent"] == "read files from disk"

    retrieved = await session_manager.get_session(session["id"])
    assert retrieved is not None
    assert retrieved["id"] == session["id"]


@pytest.mark.asyncio
async def test_local_mode_tool_registry(local_backends):
    cfg, db, redis_client, qdrant = local_backends

    registry = ToolRegistry(db, qdrant, redis_client, cfg)

    tools = await registry.get_all_tools("local")
    assert isinstance(tools, list)


@pytest.mark.asyncio
async def test_local_mode_config_validation(local_config):
    cfg = Config.load(config_path=local_config)

    assert cfg.mode.mode == "local"
    assert cfg.validate_signal_weights() is True
    assert cfg.secret_key is not None
    assert len(cfg.secret_key) >= 32


@pytest.mark.asyncio
async def test_local_mode_audit_logger(local_backends):
    cfg, db, redis_client, qdrant = local_backends

    audit_logger = AuditLogger(db)
    await audit_logger.log_tool_call(
        tenant_id="local",
        session_id="test-session",
        event_type="tool_call",
        tool_name="read_file",
        was_in_filtered_set=True,
        success=True,
        duration_ms=100,
        phase="exploration",
    )

    async with db.session() as session:
        from sqlalchemy import select, func
        from mcpfilter.core.models import AuditLog

        result = await session.execute(
            select(func.count(AuditLog.id)).where(
                AuditLog.tenant_id == "local",
                AuditLog.event_type == "tool_call",
            )
        )
        count = result.scalar()
        assert count >= 1


@pytest.mark.asyncio
async def test_local_mode_classifier():
    classifier = DomainClassifier()

    domain = classifier.classify("read_file", "Read a file from the filesystem")
    assert domain is not None

    domain = classifier.classify("run_tests", "Execute the test suite")
    assert domain is not None
