"""Append-only SET records and replay into the custom in-memory index."""

import json
import os
from pathlib import Path

from index import Index


class Storage:
    """Store one JSON array per line, preserving whitespace inside strings."""

    def __init__(self, path: str | Path = "data.db"):
        self.path = Path(path)
        # Create the database even when no records have been written yet.
        self.path.touch(exist_ok=True)

    def append_set(self, key: str, value: str) -> None:
        """Append and sync a SET before the caller updates its index."""
        if not isinstance(key, str) or not isinstance(value, str):
            raise TypeError("Keys and values must be strings")
        record = json.dumps(["SET", key, value], ensure_ascii=True) + "\n"
        with self.path.open("a", encoding="utf-8", newline="\n") as log:
            log.write(record)
            log.flush()
            os.fsync(log.fileno())

    def replay(self, index: Index) -> None:
        """Apply records in order; report damaged records instead of skipping."""
        with self.path.open("r", encoding="utf-8") as log:
            for line_number, line in enumerate(log, start=1):
                try:
                    record = json.loads(line)
                except json.JSONDecodeError as error:
                    raise ValueError(f"Invalid record at line {line_number}") from error
                if (
                    not line.endswith("\n")
                    or not isinstance(record, list)
                    or len(record) != 3
                    or record[0] != "SET"
                    or not all(isinstance(item, str) for item in record)
                ):
                    raise ValueError(f"Invalid record at line {line_number}")
                index.set(record[1], record[2])
