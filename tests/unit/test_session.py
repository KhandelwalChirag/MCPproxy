import pytest
from mcpfilter.proxy.session import SessionManager
from mcpfilter.core.models import TaskPhase


@pytest.fixture
def mock_redis():
    class MockRedis:
        def __init__(self):
            self.store = {}
        
        async def set_json(self, key, value, ttl_seconds=None):
            self.store[key] = value
        
        async def get_json(self, key):
            return self.store.get(key)
        
        async def scan_keys(self, pattern):
            import fnmatch
            return [k for k in self.store.keys() if fnmatch.fnmatch(k, pattern.replace("*", ".*"))]

    return MockRedis()


@pytest.mark.asyncio
async def test_create_session(mock_redis):
    manager = SessionManager(mock_redis)
    
    session = await manager.create_session(
        tenant_id="tenant-123",
        agent_id="agent-456",
        task_intent="building a web app",
        taxonomy="frontend_development",
    )
    
    assert session["tenant_id"] == "tenant-123"
    assert session["agent_id"] == "agent-456"
    assert session["task_intent"] == "building a web app"
    assert session["taxonomy"] == "frontend_development"
    assert session["phase"] == TaskPhase.EXPLORATION.value
    assert session["active_tool_ids"] == []
    assert session["turn_count"] == 0


@pytest.mark.asyncio
async def test_get_session(mock_redis):
    manager = SessionManager(mock_redis)
    
    created = await manager.create_session(tenant_id="tenant-123")
    retrieved = await manager.get_session(created["id"])
    
    assert retrieved is not None
    assert retrieved["id"] == created["id"]


@pytest.mark.asyncio
async def test_add_tool_call(mock_redis):
    manager = SessionManager(mock_redis)
    
    session = await manager.create_session(tenant_id="tenant-123")
    session_id = session["id"]
    
    await manager.add_tool_call(session_id, "create_file", "tool-001")
    updated = await manager.get_session(session_id)
    
    assert len(updated["tool_call_history"]) == 1
    assert updated["tool_call_history"][0]["tool_name"] == "create_file"
    assert "tool-001" in updated["active_tool_ids"]


@pytest.mark.asyncio
async def test_append_message(mock_redis):
    manager = SessionManager(mock_redis)
    
    session = await manager.create_session(tenant_id="tenant-123")
    session_id = session["id"]
    
    await manager.append_message(session_id, "I need to create a button component")
    await manager.append_message(session_id, "Let me check the existing components")
    
    updated = await manager.get_session(session_id)
    
    assert len(updated["message_window"]) == 2
    assert "check the existing components" in updated["message_window"][-1]


@pytest.mark.asyncio
async def test_update_phase(mock_redis):
    manager = SessionManager(mock_redis)
    
    session = await manager.create_session(tenant_id="tenant-123")
    session_id = session["id"]
    
    await manager.update_phase(session_id, TaskPhase.EXECUTION)
    updated = await manager.get_session(session_id)
    
    assert updated["phase"] == TaskPhase.EXECUTION.value


def test_detect_phase_exploration():
    manager = SessionManager(None)
    
    history = [
        {"tool_name": "read_file"},
        {"tool_name": "list_directory"},
    ]
    phase = manager.detect_phase_from_tool_calls(history)
    
    assert phase == TaskPhase.EXPLORATION


def test_detect_phase_execution():
    manager = SessionManager(None)
    
    history = [
        {"tool_name": "read_file"},
        {"tool_name": "create_file"},
        {"tool_name": "edit_file"},
    ]
    phase = manager.detect_phase_from_tool_calls(history)
    
    assert phase == TaskPhase.EXECUTION


def test_detect_phase_verification():
    manager = SessionManager(None)
    
    history = [
        {"tool_name": "create_file"},
        {"tool_name": "run_tests"},
        {"tool_name": "get_test_results"},
    ]
    phase = manager.detect_phase_from_tool_calls(history)
    
    assert phase == TaskPhase.VERIFICATION


def test_detect_phase_integration():
    manager = SessionManager(None)
    
    history = [
        {"tool_name": "run_tests"},
        {"tool_name": "create_branch"},
        {"tool_name": "commit"},
    ]
    phase = manager.detect_phase_from_tool_calls(history)
    
    assert phase == TaskPhase.INTEGRATION


def test_detect_phase_empty():
    manager = SessionManager(None)
    
    phase = manager.detect_phase_from_tool_calls([])
    assert phase == TaskPhase.EXPLORATION