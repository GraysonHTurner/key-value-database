"""Immutable collection values keep transaction snapshots independent."""

import json
import math
import re
from dataclasses import dataclass


class WrongTypeError(ValueError):
    """A command was used with the wrong kind of stored value."""


class CounterError(ValueError):
    """A stored string cannot be used as an integer counter."""


def counter_integer(value: str) -> int:
    if re.fullmatch(r"[+-]?[0-9]+", value) is None:
        raise CounterError("Counter value must be an integer")
    try:
        return int(value)
    except ValueError as error:
        raise CounterError("Counter value is too large") from error


@dataclass(frozen=True)
class HashValue:
    fields: tuple[tuple[str, str], ...] = ()

    def get(self, field: str) -> str | None:
        for stored_field, value in self.fields:
            if stored_field == field:
                return value
        return None

    def updated(self, field: str, value: str):
        fields = list(self.fields)
        for position, (stored_field, _) in enumerate(fields):
            if stored_field == field:
                fields[position] = (field, value)
                return HashValue(tuple(fields))
        fields.append((field, value))
        return HashValue(tuple(fields))


@dataclass(frozen=True)
class ListValue:
    items: tuple[str, ...] = ()


def collection_record(key: str, value, deadline: float | None) -> list[str]:
    kind = "HASH" if isinstance(value, HashValue) else "LIST"
    contents = value.fields if kind == "HASH" else value.items
    return [kind, key, json.dumps(contents), "" if deadline is None else str(deadline)]


def decode_collection(record: list[str]):
    contents = json.loads(record[2])
    if not isinstance(contents, list):
        raise ValueError("Invalid collection")
    if record[0] == "HASH":
        if not all(
            isinstance(pair, list)
            and len(pair) == 2
            and all(isinstance(item, str) for item in pair)
            for pair in contents
        ):
            raise ValueError("Invalid hash")
        value = HashValue(tuple(tuple(pair) for pair in contents))
    else:
        if not all(isinstance(item, str) for item in contents):
            raise ValueError("Invalid list")
        value = ListValue(tuple(contents))
    deadline = None if record[3] == "" else float(record[3])
    if deadline is not None and not math.isfinite(deadline):
        raise ValueError("Invalid expiration")
    return value, deadline
