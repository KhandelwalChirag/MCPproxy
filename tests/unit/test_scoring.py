import pytest
from mcpfilter.engine.scoring import ScoringPipeline, DEFAULT_TAXONOMY_RULES
from mcpfilter.core.config import SemanticConfig
from mcpfilter.core.models import TaskPhase, ToolDomain


@pytest.fixture
def scoring_pipeline():
    config = SemanticConfig()
    return ScoringPipeline(config)


def test_phase_affinity_exploration(scoring_pipeline):
    tools = [
        {"name": "read_file", "domain": ToolDomain.FILESYSTEM.value},
        {"name": "run_tests", "domain": ToolDomain.TESTING.value},
        {"name": "commit", "domain": ToolDomain.VERSION_CONTROL.value},
    ]
    
    scores = scoring_pipeline._compute_phase_affinity(TaskPhase.EXPLORATION, tools)
    
    assert scores["read_file"] == 1.0
    assert scores["commit"] >= 0.1


def test_phase_affinity_execution(scoring_pipeline):
    tools = [
        {"name": "read_file", "domain": ToolDomain.FILESYSTEM.value},
        {"name": "create_file", "domain": ToolDomain.FILESYSTEM.value},
        {"name": "run_tests", "domain": ToolDomain.TESTING.value},
    ]
    
    scores = scoring_pipeline._compute_phase_affinity(TaskPhase.EXECUTION, tools)
    
    assert scores["create_file"] == 1.0


def test_phase_affinity_verification(scoring_pipeline):
    tools = [
        {"name": "run_tests", "domain": ToolDomain.TESTING.value},
        {"name": "check_coverage", "domain": ToolDomain.TESTING.value},
        {"name": "create_file", "domain": ToolDomain.FILESYSTEM.value},
    ]
    
    scores = scoring_pipeline._compute_phase_affinity(TaskPhase.VERIFICATION, tools)
    
    assert scores["run_tests"] == 1.0


def test_phase_affinity_integration(scoring_pipeline):
    tools = [
        {"name": "commit", "domain": ToolDomain.VERSION_CONTROL.value},
        {"name": "push", "domain": ToolDomain.VERSION_CONTROL.value},
        {"name": "create_file", "domain": ToolDomain.FILESYSTEM.value},
    ]
    
    scores = scoring_pipeline._compute_phase_affinity(TaskPhase.INTEGRATION, tools)
    
    assert scores["commit"] == 1.0


def test_taxonomy_rules_frontend_development(scoring_pipeline):
    tools = [
        {"name": "commit", "domain": ToolDomain.VERSION_CONTROL.value},
        {"name": "run_tests", "domain": ToolDomain.TESTING.value},
        {"name": "create_file", "domain": ToolDomain.FILESYSTEM.value},
    ]
    
    scores = scoring_pipeline._compute_taxonomy_scores("frontend_development", tools)
    
    assert scores["commit"] == 1.0
    assert scores["run_tests"] == 1.0
    assert scores["create_file"] == 0.0


def test_taxonomy_rules_backend_development(scoring_pipeline):
    tools = [
        {"name": "commit", "domain": ToolDomain.VERSION_CONTROL.value},
        {"name": "run_query", "domain": ToolDomain.DATABASE.value},
        {"name": "create_file", "domain": ToolDomain.FILESYSTEM.value},
    ]
    
    scores = scoring_pipeline._compute_taxonomy_scores("backend_development", tools)
    
    assert scores["commit"] == 1.0


def test_taxonomy_rules_no_taxonomy(scoring_pipeline):
    tools = [
        {"name": "commit", "domain": ToolDomain.VERSION_CONTROL.value},
        {"name": "run_tests", "domain": ToolDomain.TESTING.value},
    ]
    
    scores = scoring_pipeline._compute_taxonomy_scores(None, tools)
    
    assert all(v == 0.0 for v in scores.values())


def test_score_tools_combines_signals(scoring_pipeline):
    session = {
        "phase": TaskPhase.EXECUTION.value,
        "taxonomy": "frontend_development",
        "task_intent": "building a component",
        "message_window": [],
        "tool_call_history": [],
    }
    
    tools = [
        {"name": "create_file", "domain": ToolDomain.FILESYSTEM.value, "id": "1"},
        {"name": "commit", "domain": ToolDomain.VERSION_CONTROL.value, "id": "2"},
    ]
    
    semantic_scores = [0.9, 0.3]
    workflow_scores = {"create_file": 0.5, "commit": 0.8}
    
    scored = scoring_pipeline.score_tools(session, tools, semantic_scores, workflow_scores)
    
    assert len(scored) == 2
    assert all("final_score" in t for t in scored)
    assert all("scores" in t for t in scored)
    assert scored[0]["final_score"] >= scored[1]["final_score"]


def test_rerank_local(scoring_pipeline):
    tools = [
        {"name": "read_file", "description": "Read a file from disk", "final_score": 0.8},
        {"name": "create_file", "description": "Create a new file", "final_score": 0.7},
        {"name": "commit", "description": "Commit to git", "final_score": 0.6},
    ]
    
    session = {"task_intent": "read some files", "message_window": ["read some files"]}
    
    reranked = scoring_pipeline._rerank_local(tools[:2], session)
    
    assert len(reranked) <= scoring_pipeline.config.reranker_top_n