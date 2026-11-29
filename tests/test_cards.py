"""Aufgabenkarten (cards.py): laden, Cache, Versionswechsel, fremde Dateien bleiben."""
from __future__ import annotations

import copy
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from trainings_installer import cards, manifest  # noqa: E402
from trainings_installer.paths import Paths  # noqa: E402
from trainings_installer.report import Reporter  # noqa: E402


def real_manifest() -> dict:
    return json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))


class CardsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.paths = Paths(self.base / "root")
        self.paths.ensure()
        self.src = self.base / "release"
        self.src.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def entry(self, name: str, data: bytes) -> dict:
        f = self.src / name
        f.write_bytes(data)
        return {"url": f.as_uri(), "sha256": hashlib.sha256(data).hexdigest()}

    def manifest(self, version: str, files: list[dict]) -> dict:
        return {"task_cards": {"version": version, "target": "karten",
                               "shortcut": "4diac Aufgabenkarten", "files": files}}

    def test_install_cache_and_version_change(self):
        a = self.entry("a.pdf", b"A1")
        m1 = self.manifest("v1", [a, self.entry("b.pdf", b"B1")])
        cards.install(self.paths, m1, Reporter())
        d = self.paths.root / "karten"
        self.assertEqual((d / "a.pdf").read_bytes(), b"A1")
        self.assertEqual(cards.missing(self.paths, m1), [])
        (d / "eigene_notiz.txt").write_text("bleibt")

        rep = Reporter()
        cards.install(self.paths, m1, rep)   # zweiter Lauf: nichts zu tun
        self.assertIn("Aufgabenkarten v1", rep.report.text())

        m2 = self.manifest("v2", [a, self.entry("c.pdf", b"C2")])
        self.assertEqual(cards.missing(self.paths, m2), ["c.pdf"])
        cards.install(self.paths, m2, Reporter())
        self.assertFalse((d / "b.pdf").exists())          # eigene alte Datei weg
        self.assertTrue((d / "c.pdf").is_file())
        self.assertTrue((d / "eigene_notiz.txt").is_file())   # fremde Datei bleibt

    def test_dropped_file_removed_without_download(self):
        a = self.entry("a.pdf", b"A1")
        cards.install(self.paths, self.manifest("v1", [a, self.entry("b.pdf", b"B1")]), Reporter())
        m2 = self.manifest("v2", [a])   # nur a, unverändert: nichts zu laden
        self.assertEqual(cards.missing(self.paths, m2), [])
        cards.install(self.paths, m2, Reporter())
        d = self.paths.root / "karten"
        self.assertFalse((d / "b.pdf").exists())
        self.assertEqual((d / cards.FILES_LIST).read_text(encoding="utf-8").split(), ["a.pdf"])

    def test_foreign_file_with_same_name_is_kept(self):
        d = self.paths.root / "karten"
        d.mkdir()
        (d / "a.pdf").write_bytes(b"eigene Version")
        m = self.manifest("v1", [self.entry("a.pdf", b"A1"), self.entry("b.pdf", b"B1")])
        rep = Reporter()
        cards.install(self.paths, m, rep)
        self.assertEqual((d / "a.pdf").read_bytes(), b"eigene Version")   # nicht überschrieben
        self.assertTrue((d / "b.pdf").is_file())
        self.assertNotIn("a.pdf", (d / cards.FILES_LIST).read_text(encoding="utf-8").split())
        self.assertIn("gehört nicht zum Installer", rep.report.text())
        cards.install(self.paths, self.manifest("v2", [self.entry("c.pdf", b"C")]), Reporter())
        self.assertTrue((d / "a.pdf").is_file())   # auch beim Versionswechsel nicht gelöscht

    def test_damaged_file_is_reloaded(self):
        m = self.manifest("v1", [self.entry("a.pdf", b"A1")])
        cards.install(self.paths, m, Reporter())
        (self.paths.root / "karten" / "a.pdf").write_bytes(b"kaputt")
        self.assertEqual(cards.missing(self.paths, m), ["a.pdf"])
        cards.install(self.paths, m, Reporter())
        self.assertEqual((self.paths.root / "karten" / "a.pdf").read_bytes(), b"A1")


class CardsManifestTest(unittest.TestCase):
    def test_real_manifest_has_valid_cards(self):
        m = real_manifest()
        self.assertIn("task_cards", m)
        self.assertEqual(manifest.validate(m), [])

    def test_cards_optional_and_checked(self):
        m = copy.deepcopy(real_manifest())
        del m["task_cards"]
        self.assertEqual(manifest.validate(m), [])
        m = copy.deepcopy(real_manifest())
        m["task_cards"]["target"] = "..\\prj"
        m["task_cards"]["files"][0]["sha256"] = "x"
        m["task_cards"]["files"].append(dict(m["task_cards"]["files"][1]))
        problems = manifest.validate(m)
        self.assertTrue(any("target" in p for p in problems))
        self.assertTrue(any("sha256" in p for p in problems))
        self.assertTrue(any("doppelt" in p for p in problems))

    def test_null_and_reserved_target_rejected(self):
        m = copy.deepcopy(real_manifest())
        m["task_cards"] = None
        self.assertTrue(any("task_cards" in p for p in manifest.validate(m)))
        for target in ("prj", "PRJ", "tools", "dokumentation"):
            m = copy.deepcopy(real_manifest())
            m["task_cards"]["target"] = target
            self.assertTrue(any("Ordner des Installers" in p for p in manifest.validate(m)), target)


if __name__ == "__main__":
    unittest.main()
