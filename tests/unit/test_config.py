import pytest
from mcpfilter.core.config import (
    Config,
    ProxyConfig,
    SemanticConfig,
    MCPServerConfig,
    MCPServerTransport,
)


def test_default_proxy_config():
    config = ProxyConfig()
    assert config.host == "0.0.0.0"
    assert config.port == 3000
    assert config.max_tools_returned == 20
    assert config.session_timeout_hours == 4


def test_default_semantic_config():
    config = SemanticConfig()
    assert config.semantic_weight == 0.35
    assert config.workflow_weight == 0.30
    assert config.phase_weight == 0.20
    assert config.taxonomy_weight == 0.15
    assert config.ann_candidate_count == 40
    assert config.reranker_top_n == 20


def test_semantic_weights_sum_validation():
    config = SemanticConfig(
        semantic_weight=0.4,
        workflow_weight=0.3,
        phase_weight=0.2,
        taxonomy_weight=0.1,
    )
    assert config.semantic_weight == 0.4


def test_config_validate_signal_weights():
    cfg = Config()
    assert cfg.validate_signal_weights() is True


def test_mcp_server_config_stdio():
    config = MCPServerConfig(
        name="filesystem",
        transport=MCPServerTransport(
            type="stdio",
            command="npx",
            args=["-y", "@modelcontextprotocol/server-filesystem"],
        ),
    )
    assert config.name == "filesystem"
    assert config.transport.type == "stdio"
    assert config.transport.command == "npx"


def test_mcp_server_config_sse():
    config = MCPServerConfig(
        name="github",
        transport=MCPServerTransport(
            type="sse",
            url="https://api.github.com/mcp",
        ),
    )
    assert config.name == "github"
    assert config.transport.type == "sse"
    assert config.transport.url == "https://api.github.com/mcp"