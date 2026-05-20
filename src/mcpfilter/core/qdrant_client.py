from typing import Optional
from qdrant_client import QdrantClient as QdrantBaseClient
from qdrant_client.http import models
from qdrant_client.http.models import Distance, VectorParams


class QdrantClientWrapper:
    def __init__(self, url: str, collection_prefix: str = "tools"):
        self.url = url
        self.collection_prefix = collection_prefix
        self._client: Optional[QdrantBaseClient] = None

    def connect(self) -> None:
        self._client = QdrantBaseClient(url=self.url, prefer_grpc=True)

    def disconnect(self) -> None:
        if self._client:
            self._client.close()

    def _collection_name(self, tenant_id: str) -> str:
        return f"{self.collection_prefix}_{tenant_id}"

    def create_collection(
        self,
        tenant_id: str,
        vector_size: int = 1536,
        distance: Distance = Distance.COSINE,
    ) -> None:
        name = self._collection_name(tenant_id)
        if not self._client.collection_exists(name):
            self._client.create_collection(
                collection_name=name,
                vectors_config=VectorParams(size=vector_size, distance=distance),
            )

    def delete_collection(self, tenant_id: str) -> None:
        name = self._collection_name(tenant_id)
        if self._client.collection_exists(name):
            self._client.delete_collection(collection_name=name)

    def upsert_vectors(
        self,
        tenant_id: str,
        points: list[dict],
        vector_field: str = "vector",
    ) -> None:
        from qdrant_client.models import PointStruct
        name = self._collection_name(tenant_id)
        structured_points = [
            PointStruct(
                id=p["id"],
                vector=p[vector_field],
                payload=p.get("payload", {}),
            )
            for p in points
        ]
        self._client.upsert(collection_name=name, points=structured_points)

    def search(
        self,
        tenant_id: str,
        query_vector: list[float],
        limit: int = 40,
        score_threshold: Optional[float] = None,
        query_filter: Optional[dict] = None,
    ) -> list[dict]:
        name = self._collection_name(tenant_id)
        search_params = models.SearchParams(hnsw_ef=128)
        results = self._client.search(
            collection_name=name,
            query_vector=query_vector,
            limit=limit,
            score_threshold=score_threshold,
            search_params=search_params,
            query_filter=models.Filter(**query_filter) if query_filter else None,
        )
        return [
            {"id": r.id, "score": r.score, "payload": r.payload}
            for r in results
        ]

    def delete_vectors(
        self,
        tenant_id: str,
        vector_ids: list[str],
    ) -> None:
        name = self._collection_name(tenant_id)
        self._client.delete(
            collection_name=name,
            points_selector=models.PointIdsList(points=vector_ids),
        )

    def get_collection_info(self, tenant_id: str) -> Optional[dict]:
        name = self._collection_name(tenant_id)
        if not self._client.collection_exists(name):
            return None
        info = self._client.get_collection(collection_name=name)
        return {
            "name": name,
            "vectors_count": info.vectors_count,
            "points_count": info.points_count,
            "status": info.status,
        }

    @property
    def client(self) -> QdrantBaseClient:
        return self._client  # type: ignore