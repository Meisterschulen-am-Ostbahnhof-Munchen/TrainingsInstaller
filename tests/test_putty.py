"""PuTTY (KONZEPT.md 2.13) – ohne Netz: der Download liegt schon im Cache."""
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

from trainings_installer import cleanup, manifest, shortcuts, tools  # noqa: E402
from trainings_installer.paths import Paths  # noqa: E402
from trainings_installer.report import Reporter  # noqa: E402


def real_manifest() -> dict:
    return json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))


class PuttyManifestTest(unittest.TestCase):
    def test_real_manifest_has_putty(self):
        e = real_manifest()["putty"]
        self.assertEqual(e["url"], manifest.putty_url(e["version"]))

    def test_url_must_match_version(self):
        m = copy.deepcopy(real_manifest())
        m["putty"]["url"] = "https://the.earth.li/~sgtatham/putty/latest/w64/putty.exe"
        self.assertTrue(any("putty.url" in p for p in manifest.validate(m)))

    def test_bad_sha(self):
        m = copy.deepcopy(real_manifest())
        m["putty"]["sha256"] = "ABC"
        self.assertTrue(any("putty.sha256" in p for p in manifest.validate(m)))

    def test_optional(self):
        m = copy.deepcopy(real_manifest())
        del m["putty"]
        self.assertEqual(manifest.validate(m), [])


class PuttyInstallTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.paths = Paths(Path(self.tmp.name) / "sl")
        self.paths.ensure()
        self.exe = b"MZ putty"
        self.m = {"putty": {"version": "0.85", "url": manifest.putty_url("0.85"),
                            "sha256": hashlib.sha256(self.exe).hexdigest()}}
        (self.paths.downloads / "putty.exe").write_bytes(self.exe)   # Cache → kein Netz

    def tearDown(self):
        self.tmp.cleanup()

    def test_install_then_skip(self):
        rep = Reporter()
        tools.install_putty(self.paths, self.m, rep)
        self.assertEqual(self.paths.putty_exe.read_bytes(), self.exe)
        self.assertEqual(tools.installed_version(self.paths.putty), "0.85")
        self.assertTrue(rep.report.done)
        rep = Reporter()
        tools.install_putty(self.paths, self.m, rep)
        self.assertEqual(rep.report.skipped, ["PuTTY 0.85"])
        self.assertFalse((self.paths.tools / "putty.neu").exists())

    def test_download_kept_by_cleanup(self):
        m = copy.deepcopy(real_manifest())
        (self.paths.downloads / manifest.url_filename(m["putty"]["url"])).write_bytes(b"x")
        (self.paths.downloads / "alt.zip").write_bytes(b"x")
        self.assertEqual([f.name for f in cleanup.unused_downloads(self.paths, m)], ["alt.zip"])

    def test_shortcut_only_when_installed(self):
        m = real_manifest()
        names = [s.name for s in shortcuts.plan(self.paths, m)]
        self.assertNotIn(shortcuts.PUTTY_SHORTCUT, names)
        tools.install_putty(self.paths, self.m, Reporter())
        planned = {s.name: s for s in shortcuts.plan(self.paths, m)}
        self.assertEqual(planned[shortcuts.PUTTY_SHORTCUT].target, str(self.paths.putty_exe))


if __name__ == "__main__":
    unittest.main()
