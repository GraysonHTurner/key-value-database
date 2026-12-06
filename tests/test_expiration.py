"""Expiration boundaries and restart behavior with a controlled clock."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from database import Database


class ExpirationTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "data.db"
        clock = patch("time.time", return_value=1000.0)
        self.clock = clock.start()
        self.addCleanup(clock.stop)
        self.database = Database(self.path)

    def test_deadline_and_all_read_operations(self):
        db = self.database
        self.assertEqual(db.ttl("missing"), -2)
        self.assertFalse(db.expire("missing", 10))
        db.set("key", "value")
        self.assertEqual(db.ttl("key"), -1)
        self.assertTrue(db.expire("key", 10))
        self.assertEqual(db.ttl("key"), 10)
        self.clock.return_value = 1009.5
        self.assertEqual(db.ttl("key"), 1)
        self.assertEqual(db.get("key"), "value")
        self.clock.return_value = 1010.0
        self.assertEqual(db.range_keys("", ""), [])
        self.assertEqual(db.mget(["key"]), [None])
        self.assertFalse(db.exists("key"))
        self.assertFalse(db.delete("key"))
        self.assertEqual(db.ttl("key"), -2)

    def test_restart_uses_original_deadline(self):
        self.database.set("key", "value")
        self.database.expire("key", 10)
        self.clock.return_value = 1004.0
        restored = Database(self.path)
        self.assertEqual(restored.ttl("key"), 6)
        self.clock.return_value = 1011.0
        self.assertIsNone(Database(self.path).get("key"))

    def test_replay_keeps_latest_deadline_even_if_earlier_one_has_passed(self):
        self.database.set("key", "value")
        self.database.expire("key", 2)
        self.clock.return_value = 1001.0
        self.database.expire("key", 20)
        self.clock.return_value = 1005.0
        self.assertEqual(Database(self.path).ttl("key"), 16)

    def test_overwrites_clear_expiration_including_after_restart(self):
        for batch in (False, True):
            with self.subTest(batch=batch):
                self.database.set("key", "old")
                self.database.expire("key", 1)
                if batch:
                    self.database.mset([("key", "new")])
                else:
                    self.database.set("key", "new")
                self.clock.return_value += 2
                restored = Database(self.path)
                self.assertEqual(restored.get("key"), "new")
                self.assertEqual(restored.ttl("key"), -1)

    def test_nonpositive_expiration_deletes_durably(self):
        for seconds in (0, -5):
            self.database.set("key", "value")
            self.assertTrue(self.database.expire("key", seconds))
            self.assertIsNone(Database(self.path).get("key"))

    def test_failed_expiration_write_keeps_existing_deadline(self):
        self.database.set("key", "value")
        self.database.expire("key", 10)
        with patch("storage.Storage.append_expire", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                self.database.expire("key", 20)
        self.assertEqual(self.database.ttl("key"), 10)
        self.assertEqual(Database(self.path).ttl("key"), 10)

    def test_corrupt_expiration_records_are_rejected(self):
        for deadline in ("NaN", "Infinity", "not-a-number"):
            self.path.write_text(
                f'["EXPIREAT", "key", "{deadline}"]\n', encoding="utf-8"
            )
            with self.assertRaisesRegex(ValueError, "line 1"):
                Database(self.path)
