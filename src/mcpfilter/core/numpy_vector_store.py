import numpy as np
from typing import Optional


class NumpyVectorStore:
    def __init__(self, url: str = "", collection_prefix: str = "tools"):
        self.url = url
        self.collection_prefix = collection_prefix
        self._collections: dict[str, dict[str, dict]] = {}

    def _collection_name(self, tenant_id: str) -> str:
        return f"{self.collection_prefix}_{tenant_id}"

    def connect(self) -> None:
        pass

    def disconnect(self) -> None:
        self._collections.clear()

    def create_collection(
        self,
        tenant_id: str,
        vector_size: int = 384,
        distance: str = "cosine",
    ) -> None:
        name = self._collection_name(tenant_id)
        if name not in self._collections:
            self._collections[name] = {}

    def delete_collection(self, tenant_id: str) -> None:
        name = self._collection_name(tenant_id)
        if name in self._collections:
            del self._collections[name]

    def upsert_vectors(
        self,
        tenant_id: str,
        points: list[dict],
        vector_field: str = "vector",
    ) -> None:
        name = self._collection_name(tenant_id)
        if name not in self._collections:
            self._collections[name] = {}

        for point in points:
            point_id = str(point["id"])
            self._collections[name][point_id] = {
                "vector": np.array(point[vector_field], dtype=np.float32),
                "payload": point.get("payload", {}),
            }

    def search(
        self,
        tenant_id: str,
        query_vector: list[float],
        limit: int = 40,
        score_threshold: Optional[float] = None,
        query_filter: Optional[dict] = None,
    ) -> list[dict]:
        name = self._collection_name(tenant_id)
        if name not in self._collections:
            return []

        query = np.array(query_vector, dtype=np.float32)
        results = []

        for point_id, data in self._collections[name].items():
            vector = data["vector"]
            payload = data["payload"]

            if query_filter:
                match = True
                for key, value in query_filter.get("must", []):
                    if payload.get(key) != value:
                        match = False
                        break
                if not match:
                    continue

            norm_query = np.linalg.norm(query)
            norm_vector = np.linalg.norm(vector)
            if norm_query == 0 or norm_vector == 0:
                score = 0.0
            else:
                score = float(np.dot(query, vector) / (norm_query * norm_vector))

            if score_threshold is not None and score < score_threshold:
                continue

            results.append({"id": point_id, "score": score, "payload": payload})

        results.sort(key=lambda x: x["score"], reverse=True)
        return results[:limit]

    def delete_vectors(
        self,
        tenant_id: str,
        vector_ids: list[str],
    ) -> None:
        name = self._collection_name(tenant_id)
        if name in self._collections:
            for vid in vector_ids:
                self._collections[name].pop(str(vid), None)

    def get_collection_info(self, tenant_id: str) -> Optional[dict]:
        name = self._collection_name(tenant_id)
        if name not in self._collections:
            return None
        collection = self._collections[name]
        return {
            "name": name,
            "vectors_count": len(collection),
            "points_count": len(collection),
            "status": "green",
        }

    def collection_exists(self, tenant_id: str) -> bool:
        name = self._collection_name(tenant_id)
        return name in self._collections
