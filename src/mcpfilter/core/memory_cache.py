import json
import time
import asyncio
from typing import Any, Optional


class MemoryCache:
    def __init__(self, url: str = "", tenant_id: str = "local"):
        self.url = url
        self.tenant_id = tenant_id
        self._store: dict[str, tuple[Any, Optional[float]]] = {}
        self._key_index: dict[str, set[str]] = {}
        self._lock = asyncio.Lock()
        self._locks: dict[str, asyncio.Lock] = {}

    def _key(self, key: str) -> str:
        return f"mcpfilter:{self.tenant_id}:{key}"

    def _store_key(self, full_key: str) -> None:
        prefix = f"mcpfilter:{self.tenant_id}:"
        short_key = full_key[len(prefix):] if full_key.startswith(prefix) else full_key
        base_key = short_key.split(":")[0]
        if base_key not in self._key_index:
            self._key_index[base_key] = set()
        self._key_index[base_key].add(short_key)

    def _remove_key(self, full_key: str) -> None:
        prefix = f"mcpfilter:{self.tenant_id}:"
        short_key = full_key[len(prefix):] if full_key.startswith(prefix) else full_key
        base_key = short_key.split(":")[0]
        if base_key in self._key_index:
            self._key_index[base_key].discard(short_key)

    def _is_expired(self, key: str) -> bool:
        if key not in self._store:
            return True
        _, expiry = self._store[key]
        if expiry is not None and time.time() > expiry:
            del self._store[key]
            self._remove_key(key)
            return True
        return False

    async def connect(self) -> None:
        pass

    async def disconnect(self) -> None:
        self._store.clear()
        self._key_index.clear()

    async def get(self, key: str) -> Optional[bytes]:
        async with self._lock:
            full_key = self._key(key)
            if self._is_expired(full_key):
                return None
            value, _ = self._store.get(full_key, (None, None))
            return value

    async def set(
        self,
        key: str,
        value: bytes,
        ttl_seconds: Optional[int] = None,
    ) -> None:
        async with self._lock:
            full_key = self._key(key)
            expiry = time.time() + ttl_seconds if ttl_seconds else None
            self._store[full_key] = (value, expiry)
            self._store_key(full_key)

    async def delete(self, key: str) -> None:
        async with self._lock:
            full_key = self._key(key)
            if full_key in self._store:
                del self._store[full_key]
                self._remove_key(full_key)

    async def exists(self, key: str) -> bool:
        async with self._lock:
            full_key = self._key(key)
            return not self._is_expired(full_key)

    async def get_json(self, key: str) -> Optional[Any]:
        data = await self.get(key)
        if data is None:
            return None
        if isinstance(data, bytes):
            return json.loads(data.decode("utf-8"))
        return data

    async def set_json(
        self,
        key: str,
        value: Any,
        ttl_seconds: Optional[int] = None,
    ) -> None:
        await self.set(key, json.dumps(value).encode("utf-8"), ttl_seconds)

    async def incr(self, key: str) -> int:
        async with self._lock:
            full_key = self._key(key)
            current, expiry = self._store.get(full_key, (b"0", None))
            if isinstance(current, bytes):
                current = int(current.decode("utf-8"))
            new_value = current + 1
            self._store[full_key] = (str(new_value).encode("utf-8"), expiry)
            return new_value

    async def expire(self, key: str, ttl_seconds: int) -> None:
        async with self._lock:
            full_key = self._key(key)
            if full_key in self._store:
                value, _ = self._store[full_key]
                self._store[full_key] = (value, time.time() + ttl_seconds)

    async def scan_keys(self, pattern: str) -> list[str]:
        async with self._lock:
            prefix = f"mcpfilter:{self.tenant_id}:"
            result = []
            now = time.time()
            for full_key, (value, expiry) in list(self._store.items()):
                if expiry is not None and now > expiry:
                    del self._store[full_key]
                    self._remove_key(full_key)
                    continue
                if full_key.startswith(prefix):
                    short_key = full_key[len(prefix):]
                    if pattern.endswith("*"):
                        if short_key.startswith(pattern[:-1]):
                            result.append(short_key)
                    else:
                        if short_key == pattern:
                            result.append(short_key)
            return result

    async def acquire_lock(
        self,
        lock_name: str,
        timeout_seconds: int = 10,
    ) -> bool:
        async with self._lock:
            full_key = self._key(f"lock:{lock_name}")
            if full_key in self._store and not self._is_expired(full_key):
                return False
            self._store[full_key] = (b"1", time.time() + timeout_seconds)
            self._store_key(full_key)
            return True

    async def release_lock(self, lock_name: str) -> None:
        async with self._lock:
            full_key = self._key(f"lock:{lock_name}")
            if full_key in self._store:
                del self._store[full_key]
                self._remove_key(full_key)
