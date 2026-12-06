"""A small key-value index backed by a list rather than a dictionary."""


class Index:
    """Find keys by scanning entries; the latest value replaces the old one."""

    def __init__(self):
        self._entries = []

    def set(self, key: str, value: str) -> None:
        for position, (stored_key, _) in enumerate(self._entries):
            if stored_key == key:
                self._entries[position] = (key, value)
                return
        self._entries.append((key, value))

    def get(self, key: str) -> str | None:
        for stored_key, value in self._entries:
            if stored_key == key:
                return value
        return None

    def delete(self, key: str) -> bool:
        for position, (stored_key, _) in enumerate(self._entries):
            if stored_key == key:
                del self._entries[position]
                return True
        return False

    def exists(self, key: str) -> bool:
        return self.get(key) is not None

    def range_keys(self, start: str, end: str) -> list[str]:
        """Empty bounds are unbounded; both nonempty bounds are inclusive."""
        return sorted(
            key for key, _ in self._entries
            if (not start or key >= start) and (not end or key <= end)
        )
