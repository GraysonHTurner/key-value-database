"""Coordinate durable writes and the in-memory index."""

import time
from pathlib import Path

from index import Index
from storage import Storage
from values import (
    CounterError,
    HashValue,
    ListValue,
    WrongTypeError,
    collection_record,
    counter_integer,
    decode_collection,
)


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
        value = self._index.get(key)
        if value is not None and not isinstance(value, str):
            raise WrongTypeError("GET requires a string value")
        return value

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

    def incr(self, key: str) -> int:
        return self._change_counter(key, 1)

    def decr(self, key: str) -> int:
        return self._change_counter(key, -1)

    def _change_counter(self, key: str, amount: int) -> int:
        current = self.get(key)
        number = (0 if current is None else counter_integer(current)) + amount
        try:
            value = str(number)
        except ValueError as error:
            raise CounterError("Counter value is too large") from error
        deadline = self._index.deadline(key)
        if self._before_transaction is None:
            self._storage.append_counter(key, value, deadline)
        self._index.set(key, value)
        if deadline is not None:
            self._index.expire_at(key, deadline)
        return number

    def flushdb(self) -> None:
        if self._before_transaction is None:
            self._storage.append_flush()
        self._index.clear()

    def _collection(self, key: str, expected_type):
        value = self._index.get(key)
        if value is not None and not isinstance(value, expected_type):
            raise WrongTypeError("Command requires a different value type")
        return value

    def _store_collection(self, key: str, value) -> None:
        if not isinstance(key, str):
            raise TypeError("Keys must be strings")
        deadline = self._index.deadline(key)
        record = collection_record(key, value, deadline)
        decode_collection(record)
        if self._before_transaction is None:
            self._storage.append_collection(record)
        self._index.set(key, value)
        if deadline is not None:
            self._index.expire_at(key, deadline)

    def hset(self, key: str, field: str, value: str) -> int:
        current = self._collection(key, HashValue) or HashValue()
        added = current.get(field) is None
        self._store_collection(key, current.updated(field, value))
        return int(added)

    def hget(self, key: str, field: str) -> str | None:
        current = self._collection(key, HashValue)
        return None if current is None else current.get(field)

    def hgetall(self, key: str) -> list[tuple[str, str]]:
        current = self._collection(key, HashValue)
        return [] if current is None else list(current.fields)

    def lpush(self, key: str, value: str) -> int:
        current = self._collection(key, ListValue) or ListValue()
        updated = ListValue((value,) + current.items)
        self._store_collection(key, updated)
        return len(updated.items)

    def rpush(self, key: str, value: str) -> int:
        current = self._collection(key, ListValue) or ListValue()
        updated = ListValue(current.items + (value,))
        self._store_collection(key, updated)
        return len(updated.items)

    def lrange(self, key: str, start: int, stop: int) -> list[str]:
        current = self._collection(key, ListValue)
        if current is None:
            return []
        length = len(current.items)
        start = max(0, start + length if start < 0 else start)
        stop = stop + length if stop < 0 else stop
        if stop < 0 or start > stop:
            return []
        return list(current.items[start : stop + 1])

    def lpop(self, key: str) -> str | None:
        current = self._collection(key, ListValue)
        if current is None or not current.items:
            return None
        value = current.items[0]
        if len(current.items) == 1:
            self.delete(key)
        else:
            self._store_collection(key, ListValue(current.items[1:]))
        return value
