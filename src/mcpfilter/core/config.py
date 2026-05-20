import os
from pathlib import Path

import toml
from pydantic import BaseModel, Field, field_validator


class ProxyConfig(BaseModel):
    host: str = "0.0.0.0"
    port: int = 3000
    log_level: str = "info"
    max_tools_returned: int = 20
    session_timeout_hours: int = 4
    management_port: int = 3002


class SemanticConfig(BaseModel):
    semantic_weight: float = 0.35
    workflow_weight: float = 0.30
    phase_weight: float = 0.20
    taxonomy_weight: float = 0.15
    ann_candidate_count: int = 40
    reranker_top_n: int = 20
    drift_threshold: float = 0.15
    embedding_cache_ttl_seconds: int = 600
    reranker_model: str = "cross-encoder/ms-marco-MiniLM-L-12-v2"
    reranker_type: str = "local"
    reranker_api_url: str | None = None

    @field_validator("semantic_weight", "workflow_weight", "phase_weight", "taxonomy_weight")
    @classmethod
    def weights_sum_to_one(cls, v: float) -> float:
        return v


class ModeConfig(BaseModel):
    mode: str = "local"

    @field_validator("mode")
    @classmethod
    def mode_valid(cls, v: str) -> str:
        if v not in ("local", "production"):
            raise ValueError("mode must be 'local' or 'production'")
        return v


class DatabaseConfig(BaseModel):
    url: str = ""
    pool_size: int = 20
    max_overflow: int = 10


class RedisConfig(BaseModel):
    url: str = ""
    session_ttl_seconds: int = 14400
    cache_ttl_seconds: int = 600


class QdrantConfig(BaseModel):
    url: str = ""
    collection_prefix: str = "tools"


class EmbeddingConfig(BaseModel):
    provider: str = "local"
    model: str = "all-MiniLM-L6-v2"
    api_url: str | None = None
    api_key: str | None = None
    batch_size: int = 100


class IntentExtractionConfig(BaseModel):
    model: str = "gpt-4o-mini"
    api_url: str | None = None
    api_key: str | None = None
    timeout_seconds: int = 2


class OpenAIConfig(BaseModel):
    api_key: str = Field(default="")
    embedding: EmbeddingConfig = Field(default_factory=EmbeddingConfig)
    intent_extraction: IntentExtractionConfig = Field(default_factory=IntentExtractionConfig)


class SyncConfig(BaseModel):
    interval_seconds: int = 300
    batch_size: int = 100


class MCPServerTransport(BaseModel):
    type: str
    command: str | None = None
    args: list[str] = Field(default_factory=list)
    env: dict[str, str] = Field(default_factory=dict)
    url: str | None = None


class MCPServerConfig(BaseModel):
    name: str
    transport: MCPServerTransport
    enabled: bool = True


class Config(BaseModel):
    mode: ModeConfig = Field(default_factory=ModeConfig)
    proxy: ProxyConfig = Field(default_factory=ProxyConfig)
    semantic: SemanticConfig = Field(default_factory=SemanticConfig)
    database: DatabaseConfig = Field(default_factory=DatabaseConfig)
    redis: RedisConfig = Field(default_factory=RedisConfig)
    qdrant: QdrantConfig = Field(default_factory=QdrantConfig)
    openai: OpenAIConfig = Field(default_factory=OpenAIConfig)
    sync: SyncConfig = Field(default_factory=SyncConfig)
    servers: list[MCPServerConfig] = Field(default_factory=list)
    secret_key: str = Field(default="")

    @field_validator("secret_key")
    @classmethod
    def validate_secret_key(cls, v: str, info) -> str:
        mode_data = info.data.get("mode")
        mode_value = mode_data.mode if hasattr(mode_data, "mode") else mode_data.get("mode") if isinstance(mode_data, dict) else "local"
        if mode_value == "production":
            if not v or len(v) < 32:
                raise ValueError("secret_key must be at least 32 characters in production mode")
            if len(set(v)) < 8:
                raise ValueError("secret_key must have sufficient entropy (too few unique characters)")
            if v == v[0] * len(v):
                raise ValueError("secret_key must not be a repeated single character")
        return v

    def model_post_init(self, __context) -> None:
        if self.mode.mode == "production":
            missing = []
            if not self.database.url:
                missing.append("database.url")
            if not self.redis.url:
                missing.append("redis.url")
            if not self.qdrant.url:
                missing.append("qdrant.url")
            if missing:
                raise ValueError(f"Production mode requires: {', '.join(missing)}")
        if self.mode.mode == "local" and not self.secret_key:
            import secrets
            self.secret_key = secrets.token_hex(32)

    @classmethod
    def load(
        cls,
        config_path: str | None = None,
        secret_key: str | None = None,
    ) -> "Config":
        if config_path:
            path = Path(config_path)
        else:
            for candidate in [Path.cwd() / "mcpfilter.toml", Path.home() / ".config" / "mcpfilter" / "config.toml"]:
                if candidate.exists():
                    path = candidate
                    break
            else:
                path = None

        config_data = {}
        if path and path.exists():
            config_data = toml.loads(path.read_text())

        if "mode" not in config_data:
            config_data["mode"] = {"mode": "local"}

        config_data = cls._apply_env_overrides(config_data)

        if secret_key:
            config_data["secret_key"] = secret_key
        elif "secret_key" not in config_data:
            config_data["secret_key"] = os.environ.get("MCPFILTER__SECRET_KEY", "")

        if not config_data.get("openai", {}).get("api_key"):
            config_data.setdefault("openai", {})["api_key"] = os.environ.get(
                "OPENAI_API_KEY", ""
            )

        return cls(**config_data)

    @classmethod
    def _apply_env_overrides(cls, config_data: dict) -> dict:
        for full_key, value in os.environ.items():
            if not full_key.startswith("MCPFILTER__"):
                continue
            parts = full_key[11:].lower().split("__")
            if len(parts) < 2:
                continue
            section = parts[0]
            key = "__".join(parts[1:])
            if section not in config_data:
                config_data[section] = {}
            config_data[section][key] = value
        return config_data

    def validate_signal_weights(self) -> bool:
        total = (
            self.semantic.semantic_weight
            + self.semantic.workflow_weight
            + self.semantic.phase_weight
            + self.semantic.taxonomy_weight
        )
        return abs(total - 1.0) < 1e-6
