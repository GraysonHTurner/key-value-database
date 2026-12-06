"""Transactions isolate pending changes and append one durable snapshot."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from database import Database
from index import Index
from storage import Storage


class TransactionTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "data.db"
        self.db = Database(self.path)

    def test_abort_restores_overwrites_deletions_and_insertions(self):
        self.db.mset([("old", "original"), ("deleted", "kept")])
        before = self.path.read_bytes()
        self.db.begin()
        self.db.set("old", "changed")
        self.db.delete("deleted")
        self.db.mset([("new", "value")])
        self.assertEqual(
            self.db.mget(["old", "deleted", "new"]), ["changed", None, "value"]
        )
        self.assertEqual(self.db.range_keys("", ""), ["new", "old"])
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(Database(self.path).get("old"), "original")
        self.db.abort()
        self.assertEqual(
            self.db.mget(["old", "deleted", "new"]), ["original", "kept", None]
        )
        self.assertEqual(self.path.read_bytes(), before)

    def test_commit_appends_one_record_and_restores_complete_state(self):
        self.db.mset([("kept", "value"), ("deleted", "old")])
        before = self.path.read_bytes()
        self.db.begin()
        self.db.delete("deleted")
        self.db.set("new", "first")
        self.db.set("new", "last")
        self.db.commit()
        after = self.path.read_bytes()
        self.assertTrue(after.startswith(before))
        self.assertEqual(len(after.splitlines()), len(before.splitlines()) + 1)
        restored = Database(self.path)
        self.assertEqual(
            restored.mget(["kept", "deleted", "new"]), ["value", None, "last"]
        )
        self.db.set("later", "normal")
        self.assertEqual(Database(self.path).get("later"), "normal")

    def test_failed_commit_can_be_aborted(self):
        self.db.set("key", "old")
        self.db.begin()
        self.db.set("key", "new")
        with patch(
            "storage.Storage.append_transaction", side_effect=OSError("disk full")
        ):
            with self.assertRaises(OSError):
                self.db.commit()
        self.assertEqual(Database(self.path).get("key"), "old")
        self.db.abort()
        self.assertEqual(self.db.get("key"), "old")

    def test_empty_commit_and_invalid_state_transitions(self):
        for operation in (self.db.commit, self.db.abort):
            with self.assertRaisesRegex(ValueError, "No active transaction"):
                operation()
        self.db.begin()
        self.db.set("key", "value")
        with self.assertRaisesRegex(ValueError, "already active"):
            self.db.begin()
        self.db.abort()
        self.db.begin()
        self.db.commit()
        self.assertIsNone(Database(self.path).get("key"))

    def test_expiration_continues_during_transaction_and_abort(self):
        with patch("time.time", return_value=1000.0) as clock:
            self.db.set("original", "value")
            self.db.expire("original", 5)
            self.db.begin()
            self.db.expire("original", 30)
            clock.return_value = 1006.0
            self.assertEqual(self.db.ttl("original"), 24)
            self.db.abort()
            self.assertIsNone(self.db.get("original"))

    def test_commit_preserves_absolute_deadlines_and_expired_deletions(self):
        with patch("time.time", return_value=1000.0) as clock:
            self.db.set("expired", "value")
            self.db.expire("expired", 1)
            self.db.begin()
            self.db.set("new", "value")
            self.db.expire("new", 10)
            clock.return_value = 1002.0
            self.assertIsNone(self.db.get("expired"))
            self.db.commit()
            restored = Database(self.path)
            self.assertIsNone(restored.get("expired"))
            self.assertEqual(restored.ttl("new"), 8)

    def test_bad_transaction_does_not_partially_apply(self):
        index = Index()
        index.set("existing", "value")
        for contents in (
            '["TRANSACTION", [["SET", "new", "value"], ["UNKNOWN"]]]\n',
            '["TRANSACTION", [["SET", "new", "value"]]]',
            '["TRANSACTION", [["SET", "new", "value"]',
        ):
            with self.subTest(contents=contents):
                self.path.write_text(contents, encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "line 1"):
                    Storage(self.path).replay(index)
                self.assertEqual(index.get("existing"), "value")
                self.assertIsNone(index.get("new"))
