"""USB-Treiber (usbtreiber.py): Browser lädt, Installer legt Anleitung und Verknüpfung an."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from trainings_installer import shortcuts, usbtreiber  # noqa: E402
from trainings_installer.paths import Paths  # noqa: E402
from trainings_installer.report import Reporter  # noqa: E402


class UsbTreiberTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.paths = Paths(Path(self.tmp.name))
        self.paths.ensure()

    def tearDown(self):
        self.tmp.cleanup()

    def test_opens_downloads_only_once(self):
        opened: list[str] = []
        usbtreiber.install(self.paths, Reporter(), opener=opened.append)
        self.assertEqual(opened, [d["url"] for d in usbtreiber.DRIVERS])
        usbtreiber.install(self.paths, Reporter(), opener=opened.append)   # Reparieren
        self.assertEqual(len(opened), 2)
        self.assertTrue(usbtreiber.page_path(self.paths).is_file())

    def test_page_links_and_instructions(self):
        text = usbtreiber.page_html()
        for d in usbtreiber.DRIVERS:
            self.assertIn(f'href="{d["url"]}"', text)
            self.assertTrue(d["url"].startswith("https://"))
        self.assertIn("pnputil /add-driver", text)
        self.assertIn("Administrator", text)

    def test_shortcut_after_install(self):
        m = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
        names = [s.name for s in shortcuts.plan(self.paths, m)]
        self.assertNotIn(usbtreiber.SHORTCUT, names)
        usbtreiber.install(self.paths, Reporter(), opener=lambda _u: None)
        s = next(s for s in shortcuts.plan(self.paths, m) if s.name == usbtreiber.SHORTCUT)
        self.assertEqual(Path(s.target), usbtreiber.page_path(self.paths))


if __name__ == "__main__":
    unittest.main()
