"""Append-only mutation records and replay into the custom index."""

import json
import math
import os
from pathlib import Path

from index import Index
from values import counter_integer, decode_collection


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
        self._append(["SET", key, value])

    def append_delete(self, key: str) -> None:
        if not isinstance(key, str):
            raise TypeError("Keys must be strings")
        self._append(["DEL", key])

    def append_mset(self, pairs: list[tuple[str, str]]) -> None:
        if not pairs:
            raise ValueError("MSET requires at least one pair")
        record = ["MSET"]
        for key, value in pairs:
            if not isinstance(key, str) or not isinstance(value, str):
                raise TypeError("Keys and values must be strings")
            record.extend((key, value))
        self._append(record)

    def append_expire(self, key: str, deadline: float) -> None:
        if not isinstance(key, str):
            raise TypeError("Keys must be strings")
        if not math.isfinite(deadline):
            raise ValueError("Expiration must be finite")
        self._append(["EXPIREAT", key, str(deadline)])

    def append_transaction(self, index: Index) -> None:
        # A complete snapshot in one line makes commit replay all-or-nothing.
        self._append(["TRANSACTION", index.snapshot_records()])

    def append_collection(self, record: list[str]) -> None:
        decode_collection(record)
        self._append(record)

    def append_counter(self, key: str, value: str, deadline: float | None) -> None:
        record = ["COUNTER", key, value, "" if deadline is None else str(deadline)]
        self._apply_record(Index(), record)
        self._append(record)

    def append_flush(self) -> None:
        self._append(["FLUSHDB"])

    def _append(self, fields: list) -> None:
        record = json.dumps(fields, ensure_ascii=True) + "\n"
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
                if not line.endswith("\n"):
                    raise ValueError(f"Invalid record at line {line_number}")
                try:
                    if (
                        isinstance(record, list)
                        and len(record) == 2
                        and record[0] == "TRANSACTION"
                        and isinstance(record[1], list)
                    ):
                        restored = Index()
                        for mutation in record[1]:
                            self._apply_record(restored, mutation)
                        index.replace_from(restored)
                    else:
                        self._apply_record(index, record)
                except ValueError as error:
                    raise ValueError(f"Invalid record at line {line_number}") from error

    @staticmethod
    def _apply_record(index: Index, record: list) -> None:
        """Validate a mutation before applying it; nested transactions are invalid."""
        if (
            not isinstance(record, list)
            or not record
            or not all(isinstance(item, str) for item in record)
        ):
            raise ValueError("Invalid mutation")
        if record == ["FLUSHDB"]:
            index.clear()
        elif record[0] == "COUNTER" and len(record) == 4:
            counter_integer(record[2])
            deadline = None if record[3] == "" else float(record[3])
            if deadline is not None and not math.isfinite(deadline):
                raise ValueError("Invalid expiration")
            index.set(record[1], record[2])
            if deadline is not None:
                index.expire_at(record[1], deadline)
        elif record[0] == "SET" and len(record) == 3:
            index.set(record[1], record[2])
        elif record[0] == "DEL" and len(record) == 2:
            index.delete(record[1])
        elif record[0] == "MSET" and len(record) >= 3 and len(record) % 2 == 1:
            for position in range(1, len(record), 2):
                index.set(record[position], record[position + 1])
        elif record[0] in ("HASH", "LIST") and len(record) == 4:
            value, deadline = decode_collection(record)
            index.set(record[1], value)
            if deadline is not None:
                index.expire_at(record[1], deadline)
        elif record[0] == "EXPIREAT" and len(record) == 3:
            try:
                deadline = float(record[2])
                if not math.isfinite(deadline):
                    raise ValueError("Non-finite expiration")
            except ValueError as error:
                raise ValueError("Invalid expiration") from error
            index.expire_at(record[1], deadline)
        else:
            raise ValueError("Invalid mutation")
