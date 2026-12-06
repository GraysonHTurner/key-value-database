"""Exercise storage using real files isolated from the project's data.db."""

import tempfile
import unittest
from pathlib import Path

from index import Index
from storage import Storage


class StorageTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "data.db"

    def test_creates_empty_database(self):
        storage = Storage(self.path)
        self.assertTrue(self.path.is_file())
        index = Index()
        storage.replay(index)
        self.assertIsNone(index.get("missing"))

    def test_restart_restores_latest_values(self):
        storage = Storage(self.path)
        storage.append_set("name", "Ada")
        storage.append_set("language", "Python")
        storage.append_set("name", "Grace")

        restored = Index()
        Storage(self.path).replay(restored)
        self.assertEqual(restored.get("name"), "Grace")
        self.assertEqual(restored.get("language"), "Python")

    def test_writes_append_without_replacing_existing_bytes(self):
        storage = Storage(self.path)
        storage.append_set("first", "one")
        original = self.path.read_bytes()
        storage.append_set("second", "two")
        updated = self.path.read_bytes()
        self.assertTrue(updated.startswith(original))
        self.assertGreater(len(updated), len(original))

    def test_round_trip_special_characters_and_empty_strings(self):
        storage = Storage(self.path)
        key = 'spaces tabs\tand\nnewlines " \\ \u2603'
        value = 'another\nline\t"quoted" \\ \u00e9'
        storage.append_set(key, value)
        storage.append_set("", "")
        restored = Index()
        Storage(self.path).replay(restored)
        self.assertEqual(restored.get(key), value)
        self.assertEqual(restored.get(""), "")

    def test_rejects_damaged_or_unsupported_records(self):
        for contents in (
            "not json\n",
            '["SET", "key", "truncated',
            '["SET", "key", "value"]',
            '["DEL", "key", "extra"]\n',
            '["MSET", "key", "value", "unpaired"]\n',
            '["MSET"]\n',
            '["SET", "key", 42]\n',
            "{}\n",
        ):
            with self.subTest(contents=contents):
                self.path.write_text(contents, encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "line 1"):
                    Storage(self.path).replay(Index())

    def test_rejects_non_string_writes_without_changing_file(self):
        storage = Storage(self.path)
        with self.assertRaises(TypeError):
            storage.append_set("key", 42)
        self.assertEqual(self.path.read_bytes(), b"")

    def test_invalid_batch_does_not_append_partial_data(self):
        storage = Storage(self.path)
        with self.assertRaises(TypeError):
            storage.append_mset([("valid", "value"), ("invalid", 42)])
        with self.assertRaises(ValueError):
            storage.append_mset([])
        self.assertEqual(self.path.read_bytes(), b"")

    def test_delete_is_append_only_and_replay_allows_recreation(self):
        storage = Storage(self.path)
        storage.append_set("key", "first")
        before = self.path.read_bytes()
        storage.append_delete("key")
        self.assertTrue(self.path.read_bytes().startswith(before))
        restored = Index()
        storage.replay(restored)
        self.assertIsNone(restored.get("key"))
        storage.append_set("key", "second")
        restored = Index()
        storage.replay(restored)
        self.assertEqual(restored.get("key"), "second")


if __name__ == "__main__":
    unittest.main()
