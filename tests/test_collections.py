"""Collection behavior, durability, transaction isolation, and expiration."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from database import Database
from values import WrongTypeError


class CollectionTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "data.db"
        self.db = Database(self.path)

    def test_hash_fields_overwrite_without_duplicate_fields(self):
        self.assertIsNone(self.db.hget("missing", "field"))
        self.assertEqual(self.db.hgetall("missing"), [])
        self.assertEqual(self.db.hset("hash", "field", "first"), 1)
        self.assertEqual(self.db.hset("hash", "field", "last"), 0)
        self.assertEqual(self.db.hset("hash", "empty", ""), 1)
        self.assertEqual(self.db.hset("hash", "empty", "new"), 0)
        self.assertEqual(
            Database(self.path).hgetall("hash"), [("field", "last"), ("empty", "new")]
        )

    def test_list_order_ranges_and_pop_persist(self):
        self.assertEqual(self.db.lrange("missing", 0, -1), [])
        self.assertIsNone(self.db.lpop("missing"))
        self.assertEqual(self.db.lpush("list", "one"), 1)
        self.assertEqual(self.db.rpush("list", "two"), 2)
        self.assertEqual(self.db.lpush("list", "three"), 3)
        for start, stop, expected in (
            (0, -1, ["three", "one", "two"]),
            (1, 1, ["one"]),
            (-2, -1, ["one", "two"]),
            (-99, 99, ["three", "one", "two"]),
            (0, -99, []),
            (3, 9, []),
            (2, 1, []),
        ):
            self.assertEqual(self.db.lrange("list", start, stop), expected)
        self.assertEqual(self.db.lpop("list"), "three")
        self.assertEqual(Database(self.path).lrange("list", 0, -1), ["one", "two"])
        self.db.lpop("list")
        self.db.lpop("list")
        self.assertFalse(Database(self.path).exists("list"))

    def test_wrong_types_and_string_overwrite(self):
        self.db.set("string", "value")
        self.db.hset("hash", "field", "value")
        self.db.lpush("list", "value")
        for operation in (
            lambda: self.db.hset("string", "field", "value"),
            lambda: self.db.lpush("hash", "value"),
            lambda: self.db.hget("list", "field"),
            lambda: self.db.get("hash"),
            lambda: self.db.mget(["string", "list"]),
        ):
            with self.assertRaises(WrongTypeError):
                operation()
        self.db.set("hash", "now a string")
        self.assertEqual(Database(self.path).get("hash"), "now a string")

    def test_abort_and_commit_do_not_share_mutable_values(self):
        self.db.hset("hash", "field", "old")
        self.db.lpush("list", "old")
        before = self.path.read_bytes()
        self.db.begin()
        self.db.hset("hash", "field", "pending")
        self.db.rpush("list", "pending")
        self.db.lpop("list")
        self.assertEqual(self.db.lrange("list", 0, -1), ["pending"])
        self.assertEqual(self.path.read_bytes(), before)
        self.db.abort()
        self.assertEqual(self.db.hget("hash", "field"), "old")
        self.assertEqual(self.db.lrange("list", 0, -1), ["old"])
        self.db.begin()
        self.db.hset("hash", "field", "committed")
        self.db.rpush("list", "committed")
        self.db.commit()
        restored = Database(self.path)
        self.assertEqual(restored.hget("hash", "field"), "committed")
        self.assertEqual(restored.lrange("list", 0, -1), ["old", "committed"])

    def test_collection_writes_preserve_deadlines_and_recreate_expired_keys(self):
        with patch("time.time", return_value=1000.0) as clock:
            self.db.hset("hash", "field", "value")
            self.db.lpush("list", "value")
            self.db.expire("hash", 10)
            self.db.expire("list", 10)
            clock.return_value = 1005.0
            self.db.hset("hash", "new", "value")
            self.db.rpush("list", "new")
            restored = Database(self.path)
            self.assertEqual(restored.ttl("hash"), 5)
            self.assertEqual(restored.ttl("list"), 5)
            clock.return_value = 1010.0
            self.assertIsNone(restored.hget("hash", "field"))
            self.assertEqual(restored.lrange("list", 0, -1), [])
            self.db.hset("hash", "fresh", "value")
            self.db.lpush("list", "fresh")
            restored = Database(self.path)
            self.assertEqual(restored.hgetall("hash"), [("fresh", "value")])
            self.assertEqual(restored.lrange("list", 0, -1), ["fresh"])
            self.assertEqual(restored.ttl("hash"), -1)

    def test_failed_collection_write_keeps_old_memory_and_disk(self):
        self.db.hset("hash", "field", "old")
        self.db.lpush("list", "old")
        with patch(
            "storage.Storage.append_collection", side_effect=OSError("disk full")
        ):
            for operation in (
                lambda: self.db.hset("hash", "field", "new"),
                lambda: self.db.rpush("list", "new"),
            ):
                with self.assertRaises(OSError):
                    operation()
        self.assertEqual(self.db.hget("hash", "field"), "old")
        self.assertEqual(self.db.lrange("list", 0, -1), ["old"])
        self.assertEqual(Database(self.path).hget("hash", "field"), "old")

    def test_malformed_collection_records_fail_recovery(self):
        import json

        for record in (
            ["HASH", "key", '[ ["field", 42] ]', ""],
            ["LIST", "key", "[42]", ""],
            ["LIST", "key", "{}", ""],
            ["LIST", "key", '["value"]', "NaN"],
            ["HASH", "key", "not json", ""],
        ):
            with self.subTest(record=record):
                self.path.write_text(json.dumps(record) + "\n", encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "line 1"):
                    Database(self.path)
