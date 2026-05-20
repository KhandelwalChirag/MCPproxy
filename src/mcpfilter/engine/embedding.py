import numpy as np
from typing import Optional
from openai import AsyncOpenAI
import httpx

from ..core.config import OpenAIConfig, EmbeddingConfig
from ..core.logging import get_logger

logger = get_logger(__name__)


class EmbeddingService:
    def __init__(self, config: OpenAIConfig):
        self.config = config
        self.embedding_config = config.embedding
        self._client: Optional[AsyncOpenAI] = None
        self._model = None

    def _get_client(self) -> AsyncOpenAI:
        if self._client is None:
            api_key = self.embedding_config.api_key or self.config.api_key
            api_url = self.embedding_config.api_url or "https://api.openai.com/v1"
            self._client = AsyncOpenAI(api_key=api_key, base_url=api_url)
        return self._client

    def _get_local_model(self):
        if self._model is None:
            from sentence_transformers import SentenceTransformer
            model_name = self.embedding_config.model
            logger.info("loading_local_embedding_model", model=model_name)
            self._model = SentenceTransformer(model_name)
        return self._model

    async def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if self.embedding_config.provider == "openai":
            return await self._embed_openai(texts)
        elif self.embedding_config.provider == "local":
            return await self._embed_local(texts)
        else:
            raise ValueError(f"Unknown embedding provider: {self.embedding_config.provider}")

    async def _embed_openai(self, texts: list[str]) -> list[list[float]]:
        client = self._get_client()
        response = await client.embeddings.create(
            model=self.embedding_config.model,
            input=texts,
        )
        return [item.embedding for item in response.data]

    async def _embed_local(self, texts: list[str]) -> list[list[float]]:
        model = self._get_local_model()
        embeddings = model.encode(texts, convert_to_numpy=True)
        return embeddings.tolist()

    async def embed_single(self, text: str) -> list[float]:
        results = await self.embed_texts([text])
        return results[0]

    def cosine_similarity(self, a: list[float], b: list[float]) -> float:
        a_np = np.array(a)
        b_np = np.array(b)
        dot = np.dot(a_np, b_np)
        norm_a = np.linalg.norm(a_np)
        norm_b = np.linalg.norm(b_np)
        if norm_a == 0 or norm_b == 0:
            return 0.0
        return float(dot / (norm_a * norm_b))
