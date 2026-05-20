import json
from typing import Any, Optional
from redis.asyncio import Redis
from redis.asyncio.client import Pipeline


class RedisClient:
    def __init__(self, url: str, tenant_id: str):
        self.url = url
        self.tenant_id = tenant_id
        self._client: Optional[Redis] = None

    def _key(self, key: str) -> str:
        return f"mcpfilter:{self.tenant_id}:{key}"

    async def connect(self) -> None:
        self._client = Redis.from_url(self.url, decode_responses=False)

    async def disconnect(self) -> None:
        if self._client:
            await self._client.aclose()

    async def get(self, key: str) -> Optional[bytes]:
        return await self._client.get(self._key(key))  # type: ignore

    async def set(
        self,
        key: str,
        value: bytes,
        ttl_seconds: Optional[int] = None,
    ) -> None:
        full_key = self._key(key)
        if ttl_seconds:
            await self._client.setex(full_key, ttl_seconds, value)  # type: ignore
        else:
            await self._client.set(full_key, value)  # type: ignore

    async def delete(self, key: str) -> None:
        await self._client.delete(self._key(key))  # type: ignore

    async def exists(self, key: str) -> bool:
        return await self._client.exists(self._key(key)) > 0  # type: ignore

    async def get_json(self, key: str) -> Optional[Any]:
        data = await self.get(key)
        if data is None:
            return None
        return json.loads(data.decode("utf-8"))

    async def set_json(
        self,
        key: str,
        value: Any,
        ttl_seconds: Optional[int] = None,
    ) -> None:
        await self.set(key, json.dumps(value).encode("utf-8"), ttl_seconds)

    async def incr(self, key: str) -> int:
        return await self._client.incr(self._key(key))  # type: ignore

    async def expire(self, key: str, ttl_seconds: int) -> None:
        await self._client.expire(self._key(key), ttl_seconds)  # type: ignore

    async def scan_keys(self, pattern: str) -> list[str]:
        full_pattern = f"mcpfilter:{self.tenant_id}:{pattern}"
        keys = []
        async for key in self._client.scan_iter(match=full_pattern):
            decoded = key.decode("utf-8")
            keys.append(decoded[len(f"mcpfilter:{self.tenant_id}:"):])
        return keys

    async def acquire_lock(
        self,
        lock_name: str,
        timeout_seconds: int = 10,
    ) -> bool:
        return await self._client.set(  # type: ignore
            self._key(f"lock:{lock_name}"),
            b"1",
            ex=timeout_seconds,
            nx=True,
        )

    async def release_lock(self, lock_name: str) -> None:
        await self._client.delete(self._key(f"lock:{lock_name}"))  # type: ignore

    @property
    def client(self) -> Redis:
        return self._client  # type: ignore