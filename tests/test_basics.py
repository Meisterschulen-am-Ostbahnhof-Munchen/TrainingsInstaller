"""Tests ohne Netz und ohne Änderungen am System: python -m unittest discover -s tests"""
from __future__ import annotations

import copy
import hashlib
import json
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from trainings_installer import download, manifest, shortcuts, winsys  # noqa: E402
from trainings_installer.paths import Paths  # noqa: E402
from trainings_installer.report import Reporter  # noqa: E402


def real_manifest() -> dict:
    return json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))


class ManifestTest(unittest.TestCase):
    def test_real_manifest_is_valid(self):
        self.assertEqual(manifest.validate(real_manifest()), [])

    def test_all_repos_same_tag_as_training1(self):
        m = real_manifest()
        fw = {"training1": m["repos"]["4diac_training1"]["ref"], "targets": {"x": {}}}
        self.assertEqual(manifest.check_firmware_sync(m, fw), [])

    def test_sync_detects_mismatch(self):
        m = real_manifest()
        m["repos"]["4diac_template"]["ref"] = "v0.1"
        fw = {"training1": "v0.0", "targets": {"x": {}}}
        self.assertEqual(len(manifest.check_firmware_sync(m, fw)), 2)

    def test_bad_sha_and_template_count(self):
        m = copy.deepcopy(real_manifest())
        m["git"]["sha256"] = "ABC"
        m["repos"]["4diac_template"]["template_for_new_projects"] = True
        problems = manifest.validate(m)
        self.assertTrue(any("git.sha256" in p for p in problems))
        self.assertTrue(any("template_for_new_projects" in p for p in problems))

    def test_url_filename(self):
        self.assertEqual(manifest.url_filename("https://x/a/b/python-3.15.2-amd64.zip"),
                         "python-3.15.2-amd64.zip")


class DownloadTest(unittest.TestCase):
    def test_fetch_checks_sha_and_caches(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "src.bin"
            src.write_bytes(b"hallo" * 1000)
            sha = hashlib.sha256(src.read_bytes()).hexdigest()
            dest = Path(d) / "dl" / "file.bin"
            self.assertTrue(download.fetch(src.as_uri(), dest, sha))
            self.assertFalse(download.fetch(src.as_uri(), dest, sha))   # Cache
            with self.assertRaises(download.DownloadError):
                download.fetch(src.as_uri(), Path(d) / "other.bin", "0" * 64)
            self.assertFalse((Path(d) / "other.bin").exists())
            self.assertFalse((Path(d) / "other.bin.tmp").exists())


class PathTest(unittest.TestCase):
    ADD = [r"C:\ms\sl\tools\git\cmd", r"C:\ms\sl\tools\python"]

    def test_prepend_and_keep_rest(self):
        raw = r"%USERPROFILE%\AppData\Local\Microsoft\WindowsApps;C:\other"
        self.assertEqual(winsys.merge_path(raw, self.ADD),
                         ";".join(self.ADD) + r";%USERPROFILE%\AppData\Local\Microsoft\WindowsApps;C:\other")

    def test_idempotent_and_dedup(self):
        raw = r"C:\x;c:\ms\sl\tools\python\;C:\y"
        once = winsys.merge_path(raw, self.ADD)
        self.assertEqual(winsys.merge_path(once, self.ADD), once)
        self.assertEqual(once.lower().count(r"c:\ms\sl\tools\python"), 1)

    def test_empty(self):
        self.assertEqual(winsys.merge_path("", self.ADD), ";".join(self.ADD))

    def test_remove(self):
        self.assertEqual(winsys.remove_from_path(r"C:\ms\sl\tools\python;C:\x", self.ADD), r"C:\x")


class ShortcutTest(unittest.TestCase):
    def test_prefs_escaping(self):
        text = shortcuts.recent_workspaces_prefs([Path(r"C:\ms\sl\prj\a\ws"), Path(r"C:\ms\sl\prj\b\ws")])
        self.assertIn(r"RECENT_WORKSPACES=C\:\\ms\\sl\\prj\\a\\ws\nC\:\\ms\\sl\\prj\\b\\ws", text)
        self.assertIn("MAX_RECENT_WORKSPACES=10", text)

    def test_max_recent_grows(self):
        text = shortcuts.recent_workspaces_prefs([Path(f"C:/w{i}") for i in range(13)])
        self.assertIn("MAX_RECENT_WORKSPACES=13", text)

    def test_resolve_foreign_and_owned(self):
        with tempfile.TemporaryDirectory() as d:
            desk = Path(d)
            (desk / "4diac IDE.lnk").write_text("fremd")
            (desk / "4diac Projekte.lnk").write_text("unsere")
            owned = {str(desk / "4diac Projekte.lnk")}
            planned = [shortcuts.Shortcut("4diac IDE", "t", "", "w"),
                       shortcuts.Shortcut("4diac Projekte", "t", "", "w"),
                       shortcuts.Shortcut("Nur Startmenü", "t", "", "w", desktop=False)]
            items, keep, warnings = shortcuts.resolve(planned, {"desktop": desk}, owned)
            self.assertEqual([Path(i["path"]).name for i in items],
                             ["4diac IDE (Schule).lnk", "4diac Projekte.lnk"])
            self.assertEqual(len(keep), 2)
            self.assertEqual(warnings, [])

    def test_apply_moves_desktop_shortcuts_into_folder(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            paths = Paths(d / "sl")
            paths.root.mkdir()
            desk, start = d / "desk", d / "start"
            desk.mkdir()
            old = desk / "4diac IDE.lnk"            # einzeln, von einer älteren Version
            gone = desk / "4diac – Weg.lnk"         # Training, das es nicht mehr gibt
            foreign = desk / "Fremd.lnk"
            for p in (old, gone, foreign):
                p.write_text("x")
            paths.shortcuts_json.write_text(json.dumps([str(old), str(gone)]), encoding="utf-8")
            made = []

            def create(items):
                for i in items:
                    Path(i["path"]).parent.mkdir(parents=True, exist_ok=True)
                    Path(i["path"]).write_text("neu")
                    made.append(Path(i["path"]))

            with mock.patch("trainings_installer.winsys.desktop_folder", return_value=desk / "SL"), \
                    mock.patch("trainings_installer.winsys.start_menu_dir", return_value=start), \
                    mock.patch("trainings_installer.winsys.create_shortcuts", side_effect=create):
                shortcuts.apply(paths, real_manifest(), Reporter())
            self.assertFalse(old.exists())
            self.assertFalse(gone.exists())
            self.assertTrue(foreign.exists())
            self.assertEqual(sorted(p.name for p in desk.iterdir()), ["Fremd.lnk", "SL"])
            self.assertIn(desk / "SL" / "4diac IDE.lnk", made)
            self.assertIn(desk / "SL" / f"{shortcuts.INSTALLER_SHORTCUT}.lnk", made)
            owned = set(json.loads(paths.shortcuts_json.read_text(encoding="utf-8")))
            self.assertEqual(owned, {str(p) for p in made})

    @unittest.skipUnless(sys.platform == "win32", "Windows-Dateiattribute")
    def test_folder_icon_and_removal(self):
        import ctypes
        attrs = ctypes.windll.kernel32.GetFileAttributesW
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d) / "SL"
            folder.mkdir()
            icon = Path(d) / "4diac-ide.exe"
            self.assertTrue(winsys.set_folder_icon(folder, icon, "Tipp"))
            self.assertFalse(winsys.set_folder_icon(folder, icon, "Tipp"))   # unverändert
            self.assertTrue(winsys.set_folder_icon(folder, icon, "Neu"))      # versteckt überschreiben
            ini = folder / "desktop.ini"
            self.assertIn(f"IconResource={icon},0", ini.read_text(encoding="utf-16"))
            self.assertEqual(attrs(str(ini)) & 0x6, 0x6)       # versteckt + System
            self.assertEqual(attrs(str(folder)) & 0x1, 0x1)    # Ordner schreibgeschützt
            (folder / "Fremd.lnk").write_text("f")
            winsys.remove_folder_if_empty(folder)              # fremde Datei: bleibt
            self.assertTrue(ini.exists())
            (folder / "Fremd.lnk").unlink()
            winsys.remove_folder_if_empty(folder)
            self.assertFalse(folder.exists())

    def test_folder_icon_prefers_school_icon_from_installer_copy(self):
        with tempfile.TemporaryDirectory() as d:
            paths = Paths(Path(d))
            self.assertIsNone(shortcuts.folder_icon(paths))
            paths.ide_exe.parent.mkdir(parents=True)
            paths.ide_exe.write_text("x")
            self.assertEqual(shortcuts.folder_icon(paths), paths.ide_exe)
            ico = paths.installer / "trainings_installer" / "assets" / shortcuts.SL_ICON
            ico.parent.mkdir(parents=True)
            ico.write_bytes((ROOT / "trainings_installer" / "assets" / shortcuts.SL_ICON).read_bytes())
            self.assertEqual(shortcuts.folder_icon(paths), ico)

    def test_school_icon_is_valid_ico(self):
        data = (ROOT / "trainings_installer" / "assets" / shortcuts.SL_ICON).read_bytes()
        self.assertEqual(data[:4], bytes([0, 0, 1, 0]))   # ICONDIR, Typ 1 = Symbol
        self.assertGreaterEqual(int.from_bytes(data[4:6], "little"), 4)   # mehrere Größen

    def test_plan_without_checkouts(self):
        with tempfile.TemporaryDirectory() as d:
            names = [s.name for s in shortcuts.plan(Paths(Path(d)), real_manifest())]
            self.assertEqual(names, ["4diac Projekte", "4diac IDE", shortcuts.LOGIBUS_SHORTCUT,
                                     shortcuts.INSTALLER_SHORTCUT])

    def test_logibus_shortcut_opens_browser(self):
        with tempfile.TemporaryDirectory() as d:
            s = next(s for s in shortcuts.plan(Paths(Path(d)), real_manifest())
                     if s.name == shortcuts.LOGIBUS_SHORTCUT)
            self.assertEqual((s.target, s.args), ("explorer.exe", "http://logibus.local/"))


if __name__ == "__main__":
    unittest.main()
