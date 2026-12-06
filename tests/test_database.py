"""Verify database recovery and the boundary between disk and memory."""

from pathlib import Path
import tempfile
import unittest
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
