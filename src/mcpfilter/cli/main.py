import asyncio
import contextlib
import signal
import sys

import click
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

console = Console()

_shutdown_event: asyncio.Event | None = None


@click.group()
@click.version_option(version="0.1.0")
def cli():
    """MCP Filter - Semantic context-aware tool routing for multi-agent systems."""
    pass


def _create_app():
    from ..api.app import create_app
    return create_app()


async def _run_servers(config_path: str | None, log_level: str, no_management: bool, port: int):
    import uvicorn

    from ..core.audit import AuditLogger
    from ..core.config import Config
    from ..core.logging import setup_logging
    from ..engine.embedding import EmbeddingService
    from ..engine.intent import IntentExtractor
    from ..engine.semantic_engine import SemanticEngine
    from ..proxy.handlers import ToolCallHandler, ToolListHandler
    from ..proxy.server import MCPProxyServer
    from ..proxy.session import SessionManager
    from ..registry.registry import ToolRegistry

    setup_logging(log_level=log_level, production=False)

    cfg = Config.load(config_path=config_path)

    if cfg.mode.mode == "local":
        from ..core.memory_cache import MemoryCache
        from ..core.numpy_vector_store import NumpyVectorStore
        from ..core.sqlite_database import SQLiteDatabase

        db = SQLiteDatabase(cfg.database.url or "sqlite+aiosqlite:///./mcpfilter.db")
        redis_client = MemoryCache(tenant_id="local")
        qdrant = NumpyVectorStore()
    else:
        from ..core.database import Database
        from ..core.qdrant_client import QdrantClientWrapper
        from ..core.redis_client import RedisClient

        db = Database(cfg.database)
        redis_client = RedisClient(cfg.redis.url, tenant_id="system")
        qdrant = QdrantClientWrapper(cfg.qdrant.url, cfg.qdrant.collection_prefix)

    embedding = EmbeddingService(cfg.openai)
    intent_extractor = IntentExtractor(cfg.openai)

    await db.create_tables()
    await redis_client.connect()
    qdrant.connect()

    semantic_engine = SemanticEngine(
        config=cfg,
        embedding_service=embedding,
        intent_extractor=intent_extractor,
        qdrant_client=qdrant,
        redis_client=redis_client,
    )

    tool_registry = ToolRegistry(db, qdrant, redis_client, cfg)
    session_manager = SessionManager(redis_client)
    audit_logger = AuditLogger(db)

    tool_list_handler = ToolListHandler(
        session_manager=session_manager,
        semantic_engine=semantic_engine,
        tool_registry=tool_registry,
        redis_client=redis_client,
        config=cfg,
    )

    tool_call_handler = ToolCallHandler(
        session_manager=session_manager,
        tool_registry=tool_registry,
        audit_logger=audit_logger,
        config=cfg,
        semantic_engine=semantic_engine,
        redis_client=redis_client,
    )

    proxy_server = MCPProxyServer(cfg)
    proxy_server.setup(session_manager, tool_list_handler, tool_call_handler)

    if cfg.mode.mode == "local":
        qdrant.create_collection("local")
    else:
        for tenant_id in cfg.servers:
            qdrant.create_collection(tenant_id.name if hasattr(tenant_id, 'name') else str(tenant_id))

    if cfg.mode.mode == "local":
        console.print(Panel(
            f"[bold]MCP Filter[/bold] v0.1.0 [dim](local mode)[/dim]\n\n"
            f"Proxy URL:     [cyan]http://localhost:{port}/mcp/sse[/cyan]\n"
            f"Management:    [cyan]http://localhost:{cfg.proxy.management_port}/docs[/cyan]\n"
            f"Config:        {config_path or 'mcpfilter.toml'}\n"
            f"Database:      [dim]SQLite (local file)[/dim]",
            title="Started",
        ))
    else:
        console.print(Panel(
            f"[bold]MCP Filter[/bold] v0.1.0 [dim](production mode)[/dim]\n\n"
            f"Proxy URL:     [cyan]http://localhost:{port}/mcp/sse[/cyan]\n"
            f"Management:    [cyan]http://localhost:{cfg.proxy.management_port}/docs[/cyan]\n"
            f"Config:        {config_path or 'mcpfilter.toml'}",
            title="Started",
        ))

    async def _shutdown():
        console.print("\n[yellow]Shutting down gracefully...[/yellow]")
        proxy_server._running = False
        await asyncio.sleep(0.5)
        with contextlib.suppress(Exception):
            await redis_client.disconnect()
        with contextlib.suppress(Exception):
            qdrant.disconnect()
        console.print("[green]Shutdown complete[/green]")

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, lambda: asyncio.ensure_future(_shutdown()))

    proxy_task = asyncio.create_task(proxy_server.start_sse("0.0.0.0", port))

    try:
        if not no_management:
            app = _create_app()
            management_config = uvicorn.Config(
                app,
                host="0.0.0.0",
                port=cfg.proxy.management_port,
                log_level=log_level.lower(),
            )
            management_server = uvicorn.Server(management_config)
            await management_server.serve()
        else:
            await proxy_task
    except asyncio.CancelledError:
        pass
    finally:
        await _shutdown()


@cli.command()
@click.option("--port", default=3000, help="Proxy port")
@click.option("--config", help="Config file path")
@click.option("--log-level", default="info", help="Log level")
@click.option("--no-management", is_flag=True, help="Disable management API")
def serve(port: int, config: str | None, log_level: str, no_management: bool):
    """Start the MCP Filter proxy and management API."""
    asyncio.run(_run_servers(config, log_level, no_management, port))


@cli.command()
@click.option("--server", help="Specific server to sync")
@click.option("--config", help="Config file path")
def sync(server: str | None, config: str | None):
    """Trigger immediate tool sync from MCP servers."""
    from ..core.config import Config
    from ..engine.embedding import EmbeddingService
    from ..registry.classifier import DomainClassifier
    from ..registry.syncer import SyncWorker

    cfg = Config.load(config_path=config)

    if cfg.mode.mode == "local":
        from ..core.memory_cache import MemoryCache
        from ..core.numpy_vector_store import NumpyVectorStore
        from ..core.sqlite_database import SQLiteDatabase

        db = SQLiteDatabase(cfg.database.url or "sqlite+aiosqlite:///./mcpfilter.db")
        redis_client = MemoryCache(tenant_id="local")
        qdrant = NumpyVectorStore()
    else:
        from ..core.database import Database
        from ..core.qdrant_client import QdrantClientWrapper
        from ..core.redis_client import RedisClient

        db = Database(cfg.database)
        redis_client = RedisClient(cfg.redis.url, tenant_id="system")
        qdrant = QdrantClientWrapper(cfg.qdrant.url, cfg.qdrant.collection_prefix)

    embedding = EmbeddingService(cfg.openai)
    classifier = DomainClassifier()

    async def _do_sync():
        await redis_client.connect()
        qdrant.connect()

        worker = SyncWorker(db, qdrant, embedding, redis_client, cfg)
        worker.set_classifier(classifier)

        if server:
            result = await worker.sync_server(cfg.servers[0].name if cfg.servers else "", server)
            console.print(f"[cyan]Synced server '{server}': {result}[/cyan]")
        else:
            for srv in cfg.servers:
                result = await worker.sync_server(srv.name, srv.name)
                console.print(f"[cyan]Synced server '{srv.name}': {result}[/cyan]")

        await redis_client.disconnect()
        qdrant.disconnect()

    asyncio.run(_do_sync())
    console.print("[green]Sync completed successfully[/green]")


@cli.group()
def tools():
    """Manage registered tools."""
    pass


async def _init_backends(cfg):
    if cfg.mode.mode == "local":
        from ..core.memory_cache import MemoryCache
        from ..core.numpy_vector_store import NumpyVectorStore
        from ..core.sqlite_database import SQLiteDatabase

        db = SQLiteDatabase(cfg.database.url or "sqlite+aiosqlite:///./mcpfilter.db")
        redis_client = MemoryCache(tenant_id="local")
        qdrant = NumpyVectorStore()
    else:
        from ..core.database import Database
        from ..core.qdrant_client import QdrantClientWrapper
        from ..core.redis_client import RedisClient

        db = Database(cfg.database)
        redis_client = RedisClient(cfg.redis.url, tenant_id="system")
        qdrant = QdrantClientWrapper(cfg.qdrant.url, cfg.qdrant.collection_prefix)

    await redis_client.connect()
    qdrant.connect()
    return db, redis_client, qdrant


@tools.command("list")
@click.option("--server", help="Filter by server name")
@click.option("--domain", help="Filter by domain")
@click.option("--format", type=click.Choice(["table", "json"]), default="table")
@click.option("--config", help="Config file path")
def tools_list(server: str | None, domain: str | None, format: str, config: str | None):
    """List all registered tools."""
    import json

    from ..core.config import Config
    from ..registry.registry import ToolRegistry

    cfg = Config.load(config_path=config)
    tenant_id = "local" if cfg.mode.mode == "local" else "default"

    async def _list():
        db, redis_client, qdrant = await _init_backends(cfg)
        try:
            registry = ToolRegistry(db, qdrant, redis_client, cfg)
            tools = await registry.get_all_tools(tenant_id)
            return tools
        finally:
            await redis_client.disconnect()
            qdrant.disconnect()

    all_tools = asyncio.run(_list())

    if server:
        all_tools = [t for t in all_tools if t.get("server_id") == server]
    if domain:
        all_tools = [t for t in all_tools if t.get("domain") == domain]

    if format == "json":
        console.print(json.dumps(all_tools, indent=2))
    else:
        table = Table(title="Registered Tools")
        table.add_column("Name", style="cyan")
        table.add_column("Server", style="green")
        table.add_column("Domain", style="yellow")
        table.add_column("Always-On", style="magenta")
        table.add_column("Usage", style="blue")

        for tool in all_tools:
            table.add_row(
                tool.get("name", ""),
                tool.get("server_id", ""),
                tool.get("domain", ""),
                str(tool.get("always_on", False)),
                str(tool.get("usage_count", 0)),
            )

        console.print(table)


@tools.command("inspect")
@click.argument("tool_name")
@click.option("--config", help="Config file path")
def tools_inspect(tool_name: str, config: str | None):
    """Show detailed information about a tool."""
    from ..core.config import Config
    from ..registry.registry import ToolRegistry

    cfg = Config.load(config_path=config)
    tenant_id = "local" if cfg.mode.mode == "local" else "default"

    async def _inspect():
        db, redis_client, qdrant = await _init_backends(cfg)
        try:
            registry = ToolRegistry(db, qdrant, redis_client, cfg)
            tool = await registry.get_tool_by_name(tenant_id, tool_name)
            return tool
        finally:
            await redis_client.disconnect()
            qdrant.disconnect()

    tool = asyncio.run(_inspect())

    if tool:
        console.print(Panel(
            f"[bold]Tool:[/bold] {tool.get('name', '')}\n"
            f"[bold]ID:[/bold] {tool.get('id', '')}\n"
            f"[bold]Domain:[/bold] {tool.get('domain', '')}\n"
            f"[bold]Server:[/bold] {tool.get('server_id', '')}\n"
            f"[bold]Always-On:[/bold] {tool.get('always_on', False)}\n"
            f"[bold]Usage Count:[/bold] {tool.get('usage_count', 0)}\n"
            f"[bold]Description:[/bold]\n{tool.get('description', 'N/A')}",
            title="Tool Inspector",
        ))
    else:
        console.print(f"[red]Tool not found:[/red] {tool_name}")


@cli.group()
def sessions():
    """Manage agent sessions."""
    pass


@sessions.command("list")
@click.option("--active", is_flag=True, help="Show only active sessions")
@click.option("--limit", default=50, help="Maximum sessions to show")
@click.option("--config", help="Config file path")
def sessions_list(active: bool, limit: int, config: str | None):
    """List recent agent sessions."""
    from ..core.config import Config

    cfg = Config.load(config_path=config)

    async def _list():
        db, redis_client, qdrant = await _init_backends(cfg)
        try:
            sessions = await redis_client.scan_keys("session:*")
            result = []
            for key in sessions[:limit]:
                session = await redis_client.get_json(key)
                if session and not session.get("ended_at"):
                    result.append(session)
            return result
        finally:
            await redis_client.disconnect()
            qdrant.disconnect()

    all_sessions = asyncio.run(_list())

    table = Table(title="Recent Sessions")
    table.add_column("Session ID", style="cyan")
    table.add_column("Agent ID", style="green")
    table.add_column("Task Intent", style="yellow")
    table.add_column("Phase", style="magenta")
    table.add_column("Turns", style="blue")

    for session in all_sessions:
        table.add_row(
            session.get("id", "")[:8] + "...",
            session.get("agent_id") or "N/A",
            (session.get("task_intent") or "unknown")[:30],
            session.get("phase", "exploration"),
            str(session.get("turn_count", 0)),
        )

    console.print(table)


@sessions.command("inspect")
@click.argument("session_id")
@click.option("--config", help="Config file path")
def sessions_inspect(session_id: str, config: str | None):
    """Show detailed session information."""
    from ..core.config import Config

    cfg = Config.load(config_path=config)

    async def _inspect():
        db, redis_client, qdrant = await _init_backends(cfg)
        try:
            session = await redis_client.get_json(f"session:{session_id}")
            return session
        finally:
            await redis_client.disconnect()
            qdrant.disconnect()

    session = asyncio.run(_inspect())

    if session:
        console.print(Panel(
            f"[bold]Session ID:[/bold] {session.get('id', '')}\n"
            f"[bold]Agent ID:[/bold] {session.get('agent_id') or 'N/A'}\n"
            f"[bold]Task Intent:[/bold] {session.get('task_intent') or 'unknown'}\n"
            f"[bold]Taxonomy:[/bold] {session.get('taxonomy') or 'N/A'}\n"
            f"[bold]Phase:[/bold] {session.get('phase', 'exploration')}\n"
            f"[bold]Turn Count:[/bold] {session.get('turn_count', 0)}\n"
            f"[bold]Active Tools:[/bold] {len(session.get('active_tool_ids', []))}\n"
            f"[bold]Tool History:[/bold] {len(session.get('tool_call_history', []))} calls",
            title="Session Inspector",
        ))
    else:
        console.print(f"[red]Session not found:[/red] {session_id}")


@cli.group()
def config():
    """Configuration management."""
    pass


@config.command("init")
@click.option("--output", help="Output file path")
@click.option("--mode", type=click.Choice(["local", "production"]), default="local", help="Configuration mode")
def config_init(output: str | None, mode: str):
    """Generate a starter mcpfilter.toml configuration file."""
    if mode == "local":
        content = """# MCP Filter Configuration (Local Mode)
# Run with: mcpfilter serve
# No external dependencies required - uses SQLite, in-memory cache, and local embeddings

[mode]
mode = "local"

[proxy]
host = "0.0.0.0"
port = 3000
log_level = "info"
max_tools_returned = 20
session_timeout_hours = 4
management_port = 3002

[semantic]
semantic_weight = 0.35
workflow_weight = 0.30
phase_weight = 0.20
taxonomy_weight = 0.15
ann_candidate_count = 40
reranker_top_n = 20
drift_threshold = 0.15
embedding_cache_ttl_seconds = 600
reranker_model = "cross-encoder/ms-marco-MiniLM-L-12-v2"
reranker_type = "local"

[openai.embedding]
provider = "local"
model = "all-MiniLM-L6-v2"
batch_size = 100

[openai.intent_extraction]
model = "gpt-4o-mini"
api_url = ""
timeout_seconds = 2

[sync]
interval_seconds = 300
batch_size = 100

# Add your MCP servers here:
# [[servers]]
# name = "filesystem"
# enabled = true
# [servers.transport]
# type = "stdio"
# command = "npx"
# args = ["-y", "@modelcontextprotocol/server-filesystem", "/path/to/dir"]
"""
    else:
        content = """# MCP Filter Configuration (Production Mode)
# Requires: PostgreSQL, Redis, Qdrant

[mode]
mode = "production"

[proxy]
host = "0.0.0.0"
port = 3000
log_level = "info"
max_tools_returned = 20
session_timeout_hours = 4
management_port = 3002

[semantic]
semantic_weight = 0.35
workflow_weight = 0.30
phase_weight = 0.20
taxonomy_weight = 0.15
ann_candidate_count = 40
reranker_top_n = 20
drift_threshold = 0.15
embedding_cache_ttl_seconds = 600
reranker_model = "cross-encoder/ms-marco-MiniLM-L-12-v2"
reranker_type = "local"

[database]
url = "postgresql+asyncpg://user:pass@localhost:5432/mcpfilter"
pool_size = 20
max_overflow = 10

[redis]
url = "redis://localhost:6379/0"
session_ttl_seconds = 14400
cache_ttl_seconds = 600

[qdrant]
url = "http://localhost:6333"
collection_prefix = "tools"

[openai]
api_key = ""

[openai.embedding]
provider = "openai"
model = "text-embedding-3-small"
api_url = ""
batch_size = 100

[openai.intent_extraction]
model = "gpt-4o-mini"
api_url = ""
timeout_seconds = 2

[sync]
interval_seconds = 300
batch_size = 100

# Add your MCP servers here:
# [[servers]]
# name = "filesystem"
# enabled = true
# [servers.transport]
# type = "stdio"
# command = "npx"
# args = ["-y", "@modelcontextprotocol/server-filesystem", "/path/to/dir"]
"""
    path = output or "mcpfilter.toml"
    with open(path, "w") as f:
        f.write(content)
    console.print(f"[green]Generated configuration file:[/green] {path}")


@config.command("validate")
@click.option("--config", help="Config file path")
def config_validate(config: str | None):
    """Validate a configuration file."""
    from ..core.config import Config
    try:
        cfg = Config.load(config_path=config or "mcpfilter.toml")
        if cfg.validate_signal_weights():
            console.print("[green]Configuration is valid[/green]")
        else:
            console.print("[red]Error: Signal weights must sum to 1.0[/red]")
            sys.exit(1)
    except Exception as e:
        console.print(f"[red]Configuration error:[/red] {e}")
        sys.exit(1)


@cli.command()
@click.option("--config", help="Config file path")
@click.option("--burst", is_flag=True, help="Process all pending jobs and exit")
def worker(config: str | None, burst: bool):
    """Start the background task worker for sync jobs."""
    from arq import run_worker

    from ..core.config import Config
    from ..worker import WorkerSettings

    cfg = Config.load(config_path=config)
    WorkerSettings.redis_settings = cfg.redis.url or "redis://localhost:6379/1"
    WorkerSettings.burst = burst

    console.print(f"[green]Starting worker[/green] [dim](burst={burst})[/dim]")
    run_worker(WorkerSettings)


def run():
    cli(prog_name="mcpfilter")


if __name__ == "__main__":
    run()
