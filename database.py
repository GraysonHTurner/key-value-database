"""Coordinate durable writes and the in-memory index."""

from pathlib import Path

from index import Index
from storage import Storage


class Database:
    def __init__(self, path: str | Path = "data.db"):
        self._storage = Storage(path)
        self._index = Index()
        self._storage.replay(self._index)

    def set(self, key: str, value: str) -> None:
        # Only expose the new value after the disk write succeeds.
        self._storage.append_set(key, value)
        self._index.set(key, value)

    def get(self, key: str) -> str | None:
        return self._index.get(key)
