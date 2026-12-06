"""Coordinate durable writes and the in-memory index."""

from pathlib import Path
import time

from index import Index
from storage import Storage


class Database:
    def __init__(self, path: str | Path = "data.db"):
        self._storage = Storage(path)
        self._index = Index()
        self._storage.replay(self._index)
        self._before_transaction = None

    def begin(self) -> None:
        if self._before_transaction is not None:
            raise ValueError("A transaction is already active")
        self._before_transaction = self._index
        self._index = self._index.copy()

    def commit(self) -> None:
        if self._before_transaction is None:
            raise ValueError("No active transaction")
        self._storage.append_transaction(self._index)
        self._before_transaction = None

    def abort(self) -> None:
        if self._before_transaction is None:
            raise ValueError("No active transaction")
        self._index = self._before_transaction
        self._before_transaction = None

    def set(self, key: str, value: str) -> None:
        # Only expose the new value after the disk write succeeds.
        if not isinstance(key, str) or not isinstance(value, str):
            raise TypeError("Keys and values must be strings")
        if self._before_transaction is None:
            self._storage.append_set(key, value)
        self._index.set(key, value)

    def get(self, key: str) -> str | None:
        return self._index.get(key)

    def delete(self, key: str) -> bool:
        if not self._index.exists(key):
            return False
        if self._before_transaction is None:
            self._storage.append_delete(key)
        return self._index.delete(key)

    def exists(self, key: str) -> bool:
        return self._index.exists(key)

    def mset(self, pairs: list[tuple[str, str]]) -> None:
        # One record keeps a batch together during replay.
        if not pairs:
            raise ValueError("MSET requires at least one pair")
        for key, value in pairs:
            if not isinstance(key, str) or not isinstance(value, str):
                raise TypeError("Keys and values must be strings")
        if self._before_transaction is None:
            self._storage.append_mset(pairs)
        for key, value in pairs:
            self._index.set(key, value)

    def mget(self, keys: list[str]) -> list[str | None]:
        return [self.get(key) for key in keys]

    def range_keys(self, start: str, end: str) -> list[str]:
        return self._index.range_keys(start, end)

    def expire(self, key: str, seconds: int) -> bool:
        if type(seconds) is not int:
            raise TypeError("Expiration seconds must be an integer")
        if not self.exists(key):
            return False
        if seconds <= 0:
            return self.delete(key)
        deadline = time.time() + seconds
        if self._before_transaction is None:
            self._storage.append_expire(key, deadline)
        self._index.expire_at(key, deadline)
        return True

    def ttl(self, key: str) -> int:
        return self._index.ttl(key)
