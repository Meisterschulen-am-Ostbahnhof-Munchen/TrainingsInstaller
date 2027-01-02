"""Pool Maker (KONZEPT.md 2.14) – ohne Netz, ohne pip."""
from __future__ import annotations

import copy
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from trainings_installer import cleanup, document, manifest, pool_maker, shortcuts  # noqa: E402
from trainings_installer.paths import Paths  # noqa: E402
from trainings_installer.report import Reporter  # noqa: E402

PYPI = "https://files.pythonhosted.org/packages/00/00/00/"


def with_pool_maker() -> dict:
    m = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    pillow = next(p for p in m["document_project"]["packages"] if "pillow" in p["url"])
    m["pool_maker"] = {
        "url": "https://github.com/Meisterschulen-am-Ostbahnhof-Munchen/pool-maker.git", "ref": "v0.1.0",
        "packages": [{"url": PYPI + "pyside6_essentials-6.12.1-cp310-abi3-win_amd64.whl", "sha256": "a" * 64},
                     copy.deepcopy(pillow)]}
    return m


class PoolMakerManifestTest(unittest.TestCase):
    def test_valid_and_optional(self):
        m = with_pool_maker()
        self.assertEqual(manifest.validate(m), [])
        del m["pool_maker"]
        self.assertEqual(manifest.validate(m), [])

    def test_bad_entries(self):
        m = with_pool_maker()
        m["pool_maker"].update(ref="", packages=[])
        problems = manifest.validate(m)
        self.assertIn("'pool_maker.ref' fehlt", problems)
        self.assertIn("'pool_maker.packages' fehlt oder ist leer", problems)
        m["pool_maker"] = None
        self.assertIn("'pool_maker' muss ein Objekt sein", manifest.validate(m))

    def test_two_versions_of_shared_package(self):
        m = with_pool_maker()
        m["pool_maker"]["packages"][1]["url"] = PYPI + "pillow-12.0.0-cp315-cp315-win_amd64.whl"
        self.assertTrue(any("Paket pillow in zwei Fassungen" in p for p in manifest.validate(m)))

    def test_shared_package_name_normalized(self):
        m = with_pool_maker()
        m["document_project"]["packages"].append({"url": PYPI + "demo.pkg-1.0-py3-none-any.whl", "sha256": "c" * 64})
        m["pool_maker"]["packages"].append({"url": PYPI + "demo_pkg-2.0-py3-none-any.whl", "sha256": "d" * 64})
        self.assertTrue(any("Paket demo-pkg in zwei Fassungen" in p for p in manifest.validate(m)))

    def test_missing_python_version_is_reported(self):
        for version in (None, "", "3", "x.y", 3.15, 3):
            m = with_pool_maker()
            m["python"]["version"] = version
            self.assertTrue(manifest.validate(m), version)
        m = with_pool_maker()
        del m["python"]["version"]
        self.assertTrue(manifest.validate(m))


class PackageMarkerTest(unittest.TestCase):
    """Ein abgebrochenes pip darf keinen Merker stehen lassen (gemeinsames Pillow)."""

    def run_install(self, returncode):
        with tempfile.TemporaryDirectory() as d:
            paths = Paths(Path(d))
            paths.python.mkdir(parents=True)
            other = paths.python / document.PACKAGES_MARKER
            other.write_text("doku", encoding="ascii")
            own = paths.python / pool_maker.PACKAGES_MARKER
            own.write_text("alter Satz", encoding="ascii")   # muss bei einem Abbruch verschwinden
            r = mock.Mock(returncode=returncode, stdout="", stderr="kaputt")
            with mock.patch.object(document, "fetch", return_value=False), \
                    mock.patch("trainings_installer.winsys.run", return_value=r):
                try:
                    document.install_packages(paths, with_pool_maker()["pool_maker"]["packages"],
                                              pool_maker.PACKAGES_MARKER, "", "x", Reporter())
                except document.DocumentError:
                    pass
            return own.exists(), other.read_text(encoding="ascii") if other.exists() else None

    def test_markers(self):
        self.assertEqual(self.run_install(0), (True, "doku"))
        self.assertEqual(self.run_install(1), (False, None))


@unittest.skipUnless(shutil.which("git"), "git fehlt")
class RepoOkTest(unittest.TestCase):
    """Echtes Git: fehlende Programmdateien gelten nicht als installiert."""

    def test_deleted_files(self):
        def git(paths, *args, cwd=None):
            r = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.org",
                                "-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false", *args],
                               cwd=cwd, capture_output=True, text=True)
            if r.returncode:
                raise document.repos.GitError(r.stderr)
            return r.stdout.strip()

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(document.repos, "git", git):
            d = Path(tmp)
            git(None, "init", "-q", cwd=d)
            (d / "gui.py").write_text("x")
            git(None, "add", ".", cwd=d)
            git(None, "commit", "-q", "-m", "x", cwd=d)
            git(None, "tag", "v1", cwd=d)
            self.assertTrue(document.repo_ok(None, d, "v1"))
            (d / "gui.py").unlink()
            self.assertFalse(document.repo_ok(None, d, "v1"))
            git(None, "checkout", "--force", "--detach", "refs/tags/v1", cwd=d)
            self.assertTrue(document.repo_ok(None, d, "v1"))
            git(None, "rm", "-q", "gui.py", cwd=d)   # vorgemerkt
            self.assertFalse(document.repo_ok(None, d, "v1"))
            git(None, "checkout", "--force", "--detach", "refs/tags/v1", cwd=d)
            self.assertTrue(document.repo_ok(None, d, "v1"))


class PoolMakerInstallTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.paths = Paths(Path(self.tmp.name) / "sl")
        self.paths.ensure()
        (self.paths.python / "Lib" / "site-packages").mkdir(parents=True)
        self.m = with_pool_maker()
        self.dir = pool_maker.folder(self.paths, self.m)

    def tearDown(self):
        self.tmp.cleanup()

    def install(self):
        def repo(paths, e, rep):
            (self.dir / "poolmaker").mkdir(parents=True, exist_ok=True)
            (self.dir / "poolmaker" / "gui.py").write_text("")

        def packages(paths, pk, marker, probe, label, rep):
            (paths.python / marker).write_text(document._packages_key(pk), encoding="ascii")

        with mock.patch.object(document, "install_repo", side_effect=repo), \
                mock.patch.object(document, "install_packages", side_effect=packages):
            pool_maker.install(self.paths, self.m, Reporter())

    def shortcut(self):
        return {s.name: s for s in shortcuts.plan(self.paths, self.m)}.get(pool_maker.SHORTCUT)

    def test_shortcut_starts_in_projects_not_in_tool_folder(self):
        self.assertIsNone(self.shortcut())
        self.install()
        s = self.shortcut()
        self.assertEqual((s.args, s.workdir, s.icon), ("-m poolmaker.gui", str(self.paths.prj), ""))
        (self.dir / "poolmaker" / "icon.ico").write_bytes(b"x")
        self.assertTrue(self.shortcut().icon.endswith("icon.ico"))

    def test_ready(self):
        self.assertEqual(len(pool_maker.ready(self.paths, self.m)), 3)
        self.install()
        with mock.patch.object(document, "repo_ok", return_value=True):
            self.assertEqual(pool_maker.ready(self.paths, self.m), [])
            self.m["pool_maker"]["packages"][0]["sha256"] = "b" * 64
            self.assertEqual(pool_maker.ready(self.paths, self.m), ["Python-Pakete"])

    def test_wheels_kept_by_cleanup(self):
        for name in ("pyside6_essentials-6.12.1-cp310-abi3-win_amd64.whl", "alt.whl"):
            (self.paths.downloads / name).write_bytes(b"x")
        self.assertEqual([f.name for f in cleanup.unused_downloads(self.paths, self.m)], ["alt.whl"])


if __name__ == "__main__":
    unittest.main()
