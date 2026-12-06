"""Verify database recovery and the boundary between disk and memory."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from database import Database


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "data.db"

    def test_values_are_available_immediately_and_after_reopening(self):
        database = Database(self.path)
        self.assertIsNone(database.get("missing"))
        database.set("name", "Ada")
        database.set("name", "Grace")
        self.assertEqual(database.get("name"), "Grace")
        self.assertEqual(Database(self.path).get("name"), "Grace")

    def test_failed_write_does_not_update_index(self):
        database = Database(self.path)
        database.set("name", "Ada")
        with patch("database.Storage.append_set", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                database.set("name", "Grace")
        self.assertEqual(database.get("name"), "Ada")
        self.assertEqual(Database(self.path).get("name"), "Ada")

    def test_failed_delete_or_batch_preserves_memory_and_disk(self):
        database = Database(self.path)
        database.set("name", "Ada")
        for method, operation in (
            ("append_delete", lambda: database.delete("name")),
            (
                "append_mset",
                lambda: database.mset([("name", "Grace"), ("new", "value")]),
            ),
        ):
            with self.subTest(method=method):
                with patch(
                    f"database.Storage.{method}", side_effect=OSError("disk full")
                ):
                    with self.assertRaises(OSError):
                        operation()
                self.assertEqual(database.get("name"), "Ada")
                self.assertIsNone(database.get("new"))
                self.assertEqual(Database(self.path).get("name"), "Ada")

    def test_empty_values_exist_and_range_is_case_sensitive(self):
        database = Database(self.path)
        database.mset([("a", ""), ("A", "upper"), ("b", "last")])
        self.assertTrue(database.exists("a"))
        self.assertEqual(database.range_keys("", ""), ["A", "a", "b"])
        self.assertEqual(database.range_keys("a", "a"), ["a"])
        self.assertTrue(database.delete("a"))
        self.assertFalse(database.exists("a"))
        self.assertFalse(Database(self.path).exists("a"))
