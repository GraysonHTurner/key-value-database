"""Counters and clearing remain durable and obey transaction boundaries."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from database import Database
from values import CounterError, WrongTypeError


class CounterFlushTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "data.db"
        self.db = Database(self.path)

    def test_counters_start_at_zero_and_persist_as_strings(self):
        self.assertEqual(self.db.incr("up"), 1)
        self.assertEqual(self.db.incr("up"), 2)
        self.assertEqual(self.db.decr("up"), 1)
        self.assertEqual(self.db.decr("down"), -1)
        self.db.set("signed", "+009")
        self.assertEqual(self.db.incr("signed"), 10)
        self.assertEqual(
            Database(self.path).mget(["up", "down", "signed"]), ["1", "-1", "10"]
        )

    def test_invalid_counters_do_not_change_memory_or_disk(self):
        for value in ("", "hello", "1.5", "1_000", " 1", "1 ", "\u0661"):
            with self.subTest(value=value):
                self.db.set("key", value)
                before = self.path.read_bytes()
                with self.assertRaises(CounterError):
                    self.db.incr("key")
                self.assertEqual(self.db.get("key"), value)
                self.assertEqual(self.path.read_bytes(), before)
        self.db.hset("hash", "field", "value")
        self.db.lpush("list", "value")
        for key in ("hash", "list"):
            with self.assertRaises(WrongTypeError):
                self.db.decr(key)

    def test_counter_preserves_ttl_and_expired_counter_starts_fresh(self):
        with patch("time.time", return_value=1000.0) as clock:
            self.db.set("key", "20")
            self.db.expire("key", 10)
            clock.return_value = 1004.0
            self.assertEqual(self.db.incr("key"), 21)
            restored = Database(self.path)
            self.assertEqual(restored.ttl("key"), 6)
            self.assertEqual(restored.get("key"), "21")
            clock.return_value = 1010.0
            self.assertEqual(self.db.decr("key"), -1)
            restored = Database(self.path)
            self.assertEqual(restored.get("key"), "-1")
            self.assertEqual(restored.ttl("key"), -1)

    def test_flush_is_append_only_clears_every_type_and_allows_new_writes(self):
        self.db.set("string", "value")
        self.db.hset("hash", "field", "value")
        self.db.lpush("list", "value")
        self.db.incr("counter")
        self.db.expire("string", 60)
        before = self.path.read_bytes()
        self.db.flushdb()
        self.assertTrue(self.path.read_bytes().startswith(before))
        self.assertEqual(self.db.range_keys("", ""), [])
        self.assertEqual(Database(self.path).range_keys("", ""), [])
        self.db.set("new", "kept")
        self.assertEqual(Database(self.path).range_keys("", ""), ["new"])
        self.db.flushdb()
        self.db.flushdb()
        self.assertEqual(Database(self.path).range_keys("", ""), [])

    def test_counter_and_flush_abort_and_commit(self):
        self.db.set("counter", "10")
        self.db.hset("hash", "field", "original")
        before = self.path.read_bytes()
        self.db.begin()
        self.db.incr("counter")
        self.db.flushdb()
        self.assertEqual(self.db.incr("new"), 1)
        self.assertEqual(self.path.read_bytes(), before)
        self.db.abort()
        self.assertEqual(self.db.get("counter"), "10")
        self.assertEqual(self.db.hget("hash", "field"), "original")
        self.assertFalse(self.db.exists("new"))
        self.db.begin()
        self.db.flushdb()
        self.db.decr("new")
        self.db.commit()
        restored = Database(self.path)
        self.assertEqual(restored.range_keys("", ""), ["new"])
        self.assertEqual(restored.get("new"), "-1")

    def test_failed_counter_and_flush_writes_preserve_state(self):
        self.db.set("counter", "5")
        before = self.path.read_bytes()
        for method, operation in (
            ("append_counter", lambda: self.db.incr("counter")),
            ("append_flush", self.db.flushdb),
        ):
            with self.subTest(method=method):
                with patch(
                    f"storage.Storage.{method}", side_effect=OSError("disk full")
                ):
                    with self.assertRaises(OSError):
                        operation()
                self.assertEqual(self.db.get("counter"), "5")
                self.assertEqual(self.path.read_bytes(), before)

    def test_malformed_counter_and_flush_records_fail_recovery(self):
        for contents in (
            '["COUNTER", "key", "1.5", ""]\n',
            '["COUNTER", "key", "1", "NaN"]\n',
            '["COUNTER", "key", "1", "bad"]\n',
            '["COUNTER", "key", "1"]\n',
            '["FLUSHDB", "extra"]\n',
        ):
            with self.subTest(contents=contents):
                self.path.write_text(contents, encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "line 1"):
                    Database(self.path)
