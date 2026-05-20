
from .core.config import Config
from .core.logging import get_logger, setup_logging

logger = get_logger(__name__)


async def sync_server_job(ctx: dict, tenant_id: str, server_id: str) -> dict:
    from .engine.embedding import EmbeddingService
    from .registry.classifier import DomainClassifier
    from .registry.syncer import SyncWorker

    cfg = ctx["config"]

    if cfg.mode.mode == "local":
        from .core.memory_cache import MemoryCache
        from .core.numpy_vector_store import NumpyVectorStore
        from .core.sqlite_database import SQLiteDatabase

        db = SQLiteDatabase(cfg.database.url or "sqlite+aiosqlite:///./mcpfilter.db")
        redis_client = MemoryCache(tenant_id="local")
        qdrant = NumpyVectorStore()
    else:
        from .core.database import Database
        from .core.qdrant_client import QdrantClientWrapper
        from .core.redis_client import RedisClient

        db = Database(cfg.database)
        redis_client = RedisClient(cfg.redis.url, tenant_id="system")
        qdrant = QdrantClientWrapper(cfg.qdrant.url, cfg.qdrant.collection_prefix)

    embedding = EmbeddingService(cfg.openai)
    classifier = DomainClassifier()

    await redis_client.connect()
    qdrant.connect()

    try:
        worker = SyncWorker(db, qdrant, embedding, redis_client, cfg)
        worker.set_classifier(classifier)
        result = await worker.sync_server(tenant_id, server_id)
        return result
    finally:
        await redis_client.disconnect()
        qdrant.disconnect()


async def periodic_sync_all(ctx: dict) -> dict:
    from .engine.embedding import EmbeddingService
    from .registry.classifier import DomainClassifier
    from .registry.syncer import SyncWorker

    cfg = ctx["config"]

    if cfg.mode.mode == "local":
        from .core.memory_cache import MemoryCache
        from .core.numpy_vector_store import NumpyVectorStore
        from .core.sqlite_database import SQLiteDatabase

        db = SQLiteDatabase(cfg.database.url or "sqlite+aiosqlite:///./mcpfilter.db")
        redis_client = MemoryCache(tenant_id="local")
        qdrant = NumpyVectorStore()
    else:
        from .core.database import Database
        from .core.qdrant_client import QdrantClientWrapper
        from .core.redis_client import RedisClient

        db = Database(cfg.database)
        redis_client = RedisClient(cfg.redis.url, tenant_id="system")
        qdrant = QdrantClientWrapper(cfg.qdrant.url, cfg.qdrant.collection_prefix)

    embedding = EmbeddingService(cfg.openai)
    classifier = DomainClassifier()

    await redis_client.connect()
    qdrant.connect()

    try:
        worker = SyncWorker(db, qdrant, embedding, redis_client, cfg)
        worker.set_classifier(classifier)

        results = {}
        for srv in cfg.servers:
            tenant = "local" if cfg.mode.mode == "local" else "default"
            results[srv.name] = await worker.sync_server(tenant, srv.name)
        return results
    finally:
        await redis_client.disconnect()
        qdrant.disconnect()


class WorkerSettings:
    functions = [sync_server_job, periodic_sync_all]
    redis_settings = "redis://localhost:6379/1"
    max_jobs = 10
    job_timeout = 300
    burst = False

    @classmethod
    def on_startup(cls, ctx: dict) -> None:
        setup_logging(production=False)
        cfg = Config.load()
        ctx["config"] = cfg
        logger.info("worker_started", mode=cfg.mode.mode)

    @classmethod
    def on_shutdown(cls, ctx: dict) -> None:
        logger.info("worker_stopped")

    @classmethod
    def on_job_start(cls, ctx: dict) -> None:
        pass

    @classmethod
    def on_job_end(cls, ctx: dict) -> None:
        pass
