"""Tests for the first implementation milestone."""

import unittest

from index import Index


class IndexTests(unittest.TestCase):
    def test_missing_key(self):
        self.assertIsNone(Index().get("missing"))

    def test_stores_independent_keys(self):
        index = Index()
        index.set("name", "Ada")
        index.set("language", "Python")
        self.assertEqual(index.get("name"), "Ada")
        self.assertEqual(index.get("language"), "Python")

    def test_latest_write_wins(self):
        index = Index()
        index.set("name", "Ada")
        index.set("name", "Grace")
        self.assertEqual(index.get("name"), "Grace")

    def test_empty_value_is_distinct_from_missing(self):
        index = Index()
        index.set("empty", "")
        self.assertEqual(index.get("empty"), "")
        self.assertIsNone(index.get("missing"))


if __name__ == "__main__":
    unittest.main()
