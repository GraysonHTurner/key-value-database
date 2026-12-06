"""A small key-value index backed by a list rather than a dictionary."""

import math
import time

from values import HashValue, ListValue, collection_record


class Index:
    """Find keys by scanning entries; the latest value replaces the old one."""

    def __init__(self):
        self._entries = []

    def copy(self):
        """Copy immutable entries so transaction reads and writes are isolated."""
        duplicate = Index()
        duplicate._entries = self._entries.copy()
        return duplicate

    def replace_from(self, other) -> None:
        self._entries = other._entries.copy()

    def clear(self) -> None:
        self._entries.clear()

    def snapshot_records(self) -> list[list[str]]:
        """Encode a complete state using the existing mutation record format."""
        records = []
        for key, value, deadline in self._entries:
            if isinstance(value, str):
                records.append(["SET", key, value])
            else:
                records.append(collection_record(key, value, deadline))
            if isinstance(value, str) and deadline is not None:
                records.append(["EXPIREAT", key, str(deadline)])
        return records

    def set(self, key: str, value: str | HashValue | ListValue) -> None:
        for position, (stored_key, _, _) in enumerate(self._entries):
            if stored_key == key:
                self._entries[position] = (key, value, None)
                return
        self._entries.append((key, value, None))

    def get(self, key: str) -> str | HashValue | ListValue | None:
        for position, (stored_key, value, deadline) in enumerate(self._entries):
            if stored_key == key:
                if deadline is not None and deadline <= time.time():
                    del self._entries[position]
                    return None
                return value
        return None

    def deadline(self, key: str) -> float | None:
        for stored_key, _, deadline in self._entries:
            if stored_key == key:
                return deadline
        return None

    def delete(self, key: str) -> bool:
        for position, (stored_key, _, _) in enumerate(self._entries):
            if stored_key == key:
                del self._entries[position]
                return True
        return False

    def exists(self, key: str) -> bool:
        return self.get(key) is not None

    def expire_at(self, key: str, deadline: float) -> None:
        """Apply an absolute deadline without consulting the replay-time clock."""
        for position, (stored_key, value, _) in enumerate(self._entries):
            if stored_key == key:
                self._entries[position] = (key, value, deadline)
                return

    def ttl(self, key: str) -> int:
        if not self.exists(key):
            return -2
        for stored_key, _, deadline in self._entries:
            if stored_key == key:
                if deadline is None:
                    return -1
                remaining = deadline - time.time()
                if remaining <= 0:
                    self.delete(key)
                    return -2
                return math.ceil(remaining)
        return -2

    def range_keys(self, start: str, end: str) -> list[str]:
        """Empty bounds are unbounded; both nonempty bounds are inclusive."""
        return sorted(
            key
            for key, _, deadline in self._entries
            if (deadline is None or deadline > time.time())
            and (not start or key >= start)
            and (not end or key <= end)
        )
