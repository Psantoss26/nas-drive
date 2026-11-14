import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from nasdrive import conflicts


class ParseTest(unittest.TestCase):
    def test_simple_extension(self):
        c = conflicts.parse("informe.sync-conflict-20261114-101530-ABCDEF1.odt")
        self.assertEqual(c["original"], "informe.odt")
        self.assertEqual(c["device"], "ABCDEF1")
        self.assertEqual(c["date"], datetime(2026, 11, 14, 10, 15, 30))

    def test_double_extension_keeps_inner_part(self):
        c = conflicts.parse("copia.tar.sync-conflict-20261114-101530-ABCDEF1.gz")
        self.assertEqual(c["original"], "copia.tar.gz")

    def test_no_extension(self):
        c = conflicts.parse("Makefile.sync-conflict-20261114-101530-ABCDEF1")
        self.assertEqual(c["original"], "Makefile")

    def test_not_a_conflict(self):
        self.assertIsNone(conflicts.parse("informe.odt"))
        self.assertIsNone(conflicts.parse("sync-conflict.txt"))


class FindTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "docs").mkdir()
        (self.root / "docs/a.txt").write_text("mío")
        (self.root / "docs/a.sync-conflict-20261114-101530-PORTATI.txt").write_text("suyo")
        (self.root / ".stversions").mkdir()
        (self.root / ".stversions/b.sync-conflict-20261114-101530-PORTATI.txt").write_text("viejo")

    def tearDown(self):
        self.tmp.cleanup()

    def test_finds_conflicts_with_device_name_and_skips_versions(self):
        found = conflicts.find(self.root, {"PORTATI": "portatil"})
        self.assertEqual(len(found), 1)
        c = found[0]
        self.assertEqual(c["path"], "docs/a.sync-conflict-20261114-101530-PORTATI.txt")
        self.assertEqual(c["original"], "docs/a.txt")
        self.assertEqual(c["device_name"], "portatil")
        self.assertEqual(c["label"], "docs/a.txt (conflicto con portatil)")

    def test_unknown_device_uses_short_id(self):
        found = conflicts.find(self.root, {})
        self.assertEqual(found[0]["device_name"], "PORTATI")


class ResolveTest(FindTest):
    NOW = datetime(2026, 11, 14, 12, 0, 0)
    COPY = "docs/a.sync-conflict-20261114-101530-PORTATI.txt"

    def test_keep_copy_replaces_original_and_backs_it_up(self):
        backup = conflicts.resolve(self.root, self.COPY, "copia", now=self.NOW)
        self.assertEqual((self.root / "docs/a.txt").read_text(), "suyo")
        self.assertFalse((self.root / self.COPY).exists())
        self.assertEqual(backup, self.root / ".stversions/docs/a~20261114-120000.txt")
        self.assertEqual(backup.read_text(), "mío")

    def test_keep_original_moves_copy_to_versions(self):
        backup = conflicts.resolve(self.root, self.COPY, "original", now=self.NOW)
        self.assertEqual((self.root / "docs/a.txt").read_text(), "mío")
        self.assertFalse((self.root / self.COPY).exists())
        self.assertEqual(backup.read_text(), "suyo")
        self.assertTrue(str(backup).startswith(str(self.root / ".stversions/docs/")))

    def test_keep_copy_when_original_was_deleted(self):
        os.remove(self.root / "docs/a.txt")
        self.assertIsNone(conflicts.resolve(self.root, self.COPY, "copia", now=self.NOW))
        self.assertEqual((self.root / "docs/a.txt").read_text(), "suyo")

    def test_rejects_paths_outside_folder(self):
        with self.assertRaises(ValueError):
            conflicts.resolve(self.root, "../fuera.sync-conflict-20261114-101530-PORTATI.txt", "copia")

    def test_rejects_non_conflict_file(self):
        with self.assertRaises(ValueError):
            conflicts.resolve(self.root, "docs/a.txt", "copia")


if __name__ == "__main__":
    unittest.main()
