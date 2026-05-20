# MCP Filter

Semantic context-aware tool routing for AI agents.

## What It Does

MCP Filter sits between your AI agent and MCP servers, dynamically filtering the tool catalog so your agent only sees the tools it actually needs right now. Instead of dumping 100+ tool schemas into every prompt, MCP Filter returns the 15-25 most relevant tools based on what the agent is currently trying to accomplish.

## Quick Start

```bash
pip install mcp-filter

mcpfilter config init
mcpfilter serve
```

That's it. No Docker, no database, no API keys. Runs entirely locally with SQLite and sentence-transformers embeddings.

### Add MCP Servers

Edit `mcpfilter.toml` to register your upstream MCP servers:

```toml
[[servers]]
name = "filesystem"
enabled = true
[servers.transport]
type = "stdio"
command = "npx"
args = ["-y", "@modelcontextprotocol/server-filesystem", "/home/user"]

[[servers]]
name = "github"
enabled = true
[servers.transport]
type = "sse"
url = "https://api.github.com/mcp"
```

Then sync and start:

```bash
mcpfilter sync
mcpfilter serve
```

### Point Your Agent at It

```
http://localhost:3000/mcp/sse/{session_id}
```

Your agent connects exactly as it would to any MCP server. No code changes needed.

## How It Works

```
Agent ──► MCP Filter ──► Upstream MCP Servers
          (Proxy)         (Filesystem, GitHub,
                           Database, etc.)
```

The proxy intercepts `tools/list` and `tools/call` requests, scoring each tool against the agent's current session context using four signals:

1. **Semantic Similarity** (35%) — Does the tool description match what the agent is trying to do?
2. **Workflow Graph** (30%) — What tools does the agent typically use after the last one?
3. **Phase Affinity** (20%) — What tools make sense for the current task phase (exploration, execution, verification, integration)?
4. **Taxonomy Rules** (15%) — What tools are always needed for this type of task?

The agent gets a focused tool list. Context window stays clean. Tokens are saved.

## SDK Integration

### HTTP Client

Talk to a running MCP Filter instance:

```python
from mcpfilter import MCPFilterClient

async with MCPFilterClient() as client:
    tools = await client.list_tools()
    for tool in tools:
        print(f"{tool.name} ({tool.domain})")
```

### In-Process

Run MCP Filter inside your agent process:

```python
from mcpfilter import ToolFilter

async with ToolFilter() as tf:
    filtered = await tf.filter_tools(
        session_id="session-1",
        context="I need to read and edit Python files",
    )
```

## CLI Commands

```bash
mcpfilter serve                    # Start the proxy
mcpfilter sync                     # Sync tools from servers
mcpfilter tools list               # List registered tools
mcpfilter tools list --domain filesystem
mcpfilter tools inspect read_file  # Inspect a tool
mcpfilter sessions list            # List active sessions
mcpfilter sessions inspect <id>    # Inspect a session
mcpfilter config init              # Generate config file
mcpfilter config validate          # Validate config
```

## Why Use It

| Without MCP Filter | With MCP Filter |
|---|---|
| All 100+ tool schemas in every prompt | Only 15-25 relevant tools |
| Agent gets confused by irrelevant tools | Agent sees only what it needs |
| Wastes context window tokens | Saves tokens, reduces cost |
| No awareness of task context | Adapts to what the agent is doing |

## Development

```bash
pip install -e ".[dev]"
pytest tests/ -v
ruff check src/
```

## Roadmap

- [x] Local mode (zero external dependencies)
- [x] Python SDK
- [x] Semantic tool filtering with 4-signal scoring
- [x] Session-aware context tracking
- [x] Workflow graph learning
- [ ] Hosted SaaS layer
- [ ] Framework adapters (LangChain, LangGraph, CrewAI)
- [ ] Cross-agent pattern sharing

## License

MIT
