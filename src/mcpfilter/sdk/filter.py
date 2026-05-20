import asyncio
from typing import Optional
from ..core.config import Config
from ..core.logging import get_logger

logger = get_logger(__name__)


class ToolFilter:
    """Direct Python API for tool filtering without HTTP.

    Use this when running MCP Filter in the same process as your agent.
    """

    def __init__(self, config_path: Optional[str] = None):
        self.config_path = config_path
        self._cfg: Optional[Config] = None
        self._db = None
        self._redis_client = None
        self._qdrant = None
        self._embedding = None
        self._intent_extractor = None
        self._semantic_engine = None
        self._tool_registry = None
        self._session_manager = None
        self._audit_logger = None
        self._classifier = None
        self._tool_list_handler = None
        self._tool_call_handler = None
        self._proxy_server = None
        self._started = False

    async def start(self):
        """Starts the proxy server and management API."""
        from ..core.logging import setup_logging
        from ..engine.embedding import EmbeddingService
        from ..engine.intent import IntentExtractor
        from ..engine.semantic_engine import SemanticEngine
        from ..registry.registry import ToolRegistry
        from ..registry.classifier import DomainClassifier
        from ..proxy.session import SessionManager
        from ..proxy.handlers import ToolListHandler, ToolCallHandler
        from ..proxy.server import MCPProxyServer
        from ..core.audit import AuditLogger

        self._cfg = Config.load(config_path=self.config_path)
        setup_logging(log_level=self._cfg.log_level, production=False)

        if self._cfg.mode.mode == "local":
            from ..core.sqlite_database import SQLiteDatabase
            from ..core.memory_cache import MemoryCache
            from ..core.numpy_vector_store import NumpyVectorStore

            self._db = SQLiteDatabase(self._cfg.database.url or "sqlite+aiosqlite:///./mcpfilter.db")
            self._redis_client = MemoryCache(tenant_id="local")
            self._qdrant = NumpyVectorStore()
        else:
            from ..core.database import Database
            from ..core.redis_client import RedisClient
            from ..core.qdrant_client import QdrantClientWrapper

            self._db = Database(self._cfg.database)
            self._redis_client = RedisClient(self._cfg.redis.url, tenant_id="system")
            self._qdrant = QdrantClientWrapper(self._cfg.qdrant.url, self._cfg.qdrant.collection_prefix)

        self._embedding = EmbeddingService(self._cfg.openai)
        self._intent_extractor = IntentExtractor(self._cfg.openai)

        await self._db.create_tables()
        await self._redis_client.connect()
        self._qdrant.connect()

        self._semantic_engine = SemanticEngine(
            config=self._cfg,
            embedding_service=self._embedding,
            intent_extractor=self._intent_extractor,
            qdrant_client=self._qdrant,
            redis_client=self._redis_client,
        )

        self._tool_registry = ToolRegistry(self._db, self._qdrant, self._redis_client, self._cfg)
        self._session_manager = SessionManager(self._redis_client)
        self._audit_logger = AuditLogger(self._db)
        self._classifier = DomainClassifier()

        self._tool_list_handler = ToolListHandler(
            session_manager=self._session_manager,
            semantic_engine=self._semantic_engine,
            tool_registry=self._tool_registry,
            redis_client=self._redis_client,
            config=self._cfg,
        )

        self._tool_call_handler = ToolCallHandler(
            session_manager=self._session_manager,
            tool_registry=self._tool_registry,
            audit_logger=self._audit_logger,
            config=self._cfg,
            semantic_engine=self._semantic_engine,
            redis_client=self._redis_client,
        )

        self._proxy_server = MCPProxyServer(self._cfg)
        self._proxy_server.setup(self._session_manager, self._tool_list_handler, self._tool_call_handler)

        if self._cfg.mode.mode == "local":
            self._qdrant.create_collection("local")

        self._started = True
        logger.info("tool_filter_started", mode=self._cfg.mode.mode)

    async def filter_tools(self, session_id: str, context: str) -> list[dict]:
        """Get filtered tools for a given session context."""
        if not self._started:
            raise RuntimeError("ToolFilter not started. Call start() first.")

        tenant_id = "local" if self._cfg.mode.mode == "local" else "default"
        all_tools = await self._tool_registry.get_all_tools(tenant_id)

        session = await self._session_manager.get_session(session_id)
        if not session:
            session = await self._session_manager.create_session(
                tenant_id=tenant_id,
                task_intent=context,
            )

        scored_tools = await self._semantic_engine.score_tools(
            session=session,
            tools=all_tools,
        )

        return scored_tools

    async def call_tool(self, session_id: str, tool_name: str, arguments: dict) -> dict:
        """Call a tool through the proxy."""
        if not self._started:
            raise RuntimeError("ToolFilter not started. Call start() first.")

        tenant_id = "local" if self._cfg.mode.mode == "local" else "default"
        result = await self._tool_registry.call_tool(tenant_id, tool_name, arguments)
        return result

    async def stop(self):
        """Shut down the ToolFilter and release resources."""
        if self._proxy_server:
            await self._proxy_server.stop()
        if self._redis_client:
            await self._redis_client.disconnect()
        if self._qdrant:
            self._qdrant.disconnect()
        if self._db:
            await self._db.close()
        self._started = False
        logger.info("tool_filter_stopped")

    async def __aenter__(self):
        await self.start()
        return self

    async def __aexit__(self, *args):
        await self.stop()
