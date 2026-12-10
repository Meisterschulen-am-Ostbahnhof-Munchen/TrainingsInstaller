"""Ordner robust ersetzen/löschen (ordner.py): Sperren durch Virenscanner/Explorer."""
from __future__ import annotations

import os
import stat
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from trainings_installer import ordner  # noqa: E402


def make(d: Path, text: str) -> Path:
    d.mkdir(parents=True, exist_ok=True)
    (d / "sub").mkdir(exist_ok=True)
    (d / "sub" / "f.bin").write_text(text, encoding="ascii")
    return d


class OrdnerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.delay = ordner.DELAY
        ordner.DELAY = 0.05

    def tearDown(self):
        ordner.DELAY = self.delay
        for p in self.base.rglob("*"):
            try:
                os.chmod(p, stat.S_IWRITE)
            except OSError:
                pass
        self.tmp.cleanup()

    def test_replace_existing(self):
        target = make(self.base / "firmware", "alt")
        neu = make(self.base / "firmware.neu", "neu")
        ordner.replace(neu, target)
        self.assertEqual((target / "sub" / "f.bin").read_text(encoding="ascii"), "neu")
        self.assertFalse(neu.exists())
        self.assertEqual(ordner.leftovers(target), [])

    def test_replace_new(self):
        neu = make(self.base / "vt-render.neu", "neu")
        ordner.replace(neu, self.base / "vt-render")
        self.assertTrue((self.base / "vt-render" / "sub" / "f.bin").is_file())

    def test_remove_readonly(self):
        d = make(self.base / "repo", "x")
        os.chmod(d / "sub" / "f.bin", stat.S_IREAD)
        ordner.remove(d)
        self.assertFalse(d.exists())
        ordner.remove(d)   # fehlt schon: kein Fehler

    def test_old_leftover_is_cleaned(self):
        target = make(self.base / "firmware", "alt")
        make(self.base / "firmware.alt", "uralt")
        ordner.replace(make(self.base / "firmware.neu", "neu"), target)
        self.assertEqual(ordner.leftovers(target), [])

    @unittest.skipUnless(os.name == "nt", "Windows-Sperren")
    def test_locked_target_stays_complete(self):
        """Datei im alten Ordner offen (wie Explorer/Virenscanner): alter Stand bleibt ganz."""
        target = make(self.base / "firmware", "alt")
        neu = make(self.base / "firmware.neu", "neu")
        with open(target / "sub" / "f.bin", "rb"):
            with self.assertRaises(ordner.LockedError) as cm:
                ordner.replace(neu, target)
        self.assertIn("Explorer-Fenster", str(cm.exception))
        self.assertIn("bisherige Stand bleibt", str(cm.exception))
        self.assertEqual((target / "sub" / "f.bin").read_text(encoding="ascii"), "alt")
        self.assertTrue(neu.is_dir())
        ordner.replace(neu, target)   # Sperre weg: klappt beim nächsten Versuch
        self.assertEqual((target / "sub" / "f.bin").read_text(encoding="ascii"), "neu")

    @unittest.skipUnless(os.name == "nt", "Windows-Sperren")
    def test_short_lock_is_retried(self):
        """Kurze Sperre (Virenscanner prüft die frische .exe): Wiederholung reicht."""
        target = make(self.base / "vt-render", "alt")
        neu = make(self.base / "vt-render.neu", "neu")
        f = open(target / "sub" / "f.bin", "rb")
        threading.Timer(0.2, f.close).start()
        ordner.replace(neu, target)
        self.assertEqual((target / "sub" / "f.bin").read_text(encoding="ascii"), "neu")

    @unittest.skipUnless(os.name == "nt", "Windows-Sperren")
    def test_remove_locked_raises_hint(self):
        d = make(self.base / "vt-render.neu", "x")
        with open(d / "sub" / "f.bin", "rb"):
            with self.assertRaises(ordner.LockedError) as cm:
                ordner.remove(d)
        self.assertIn(str(d), str(cm.exception))


if __name__ == "__main__":
    unittest.main()
