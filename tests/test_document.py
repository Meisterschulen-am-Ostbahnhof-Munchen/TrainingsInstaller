"""Projekt-Dokumentation (document.py): Manifest-Prüfung, Projektsuche, Ablageort."""
from __future__ import annotations

import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from trainings_installer import cleanup, document, manifest  # noqa: E402
from trainings_installer.paths import Paths  # noqa: E402


def real_manifest() -> dict:
    return json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))


class WheelTest(unittest.TestCase):
    def test_wheel_fits(self):
        ok = manifest.wheel_fits
        self.assertTrue(ok("lxml-6.2.0-cp315-cp315-win_amd64.whl", "3.15.2"))
        self.assertTrue(ok("reportlab-5.1.2-py3-none-any.whl", "3.15.2"))
        self.assertTrue(ok("x-1.0-cp312-abi3-win_amd64.whl", "3.15.2") is False)   # cp312 ≠ cp315
        self.assertFalse(ok("lxml-6.2.0-cp315-cp315-win_amd64.whl", "3.16.0"))
        self.assertFalse(ok("lxml-6.2.0-cp315-cp315-manylinux_2_28_x86_64.whl", "3.15.2"))
        self.assertFalse(ok("lxml-6.2.0.tar.gz", "3.15.2"))

    def test_real_manifest(self):
        m = real_manifest()
        self.assertIn("document_project", m)
        self.assertEqual(manifest.validate(m), [])

    def test_python_bump_needs_new_wheels(self):
        m = copy.deepcopy(real_manifest())
        m["python"]["version"] = "3.16.0"
        problems = manifest.validate(m)
        self.assertTrue(any("passt nicht zu Python 3.16.0" in p for p in problems))

    def test_bad_entries(self):
        m = copy.deepcopy(real_manifest())
        m["document_project"]["svg_tool"]["ref"] = ""
        m["document_project"]["packages"][0]["url"] = "https://example.org/x-1-py3-none-any.whl"
        problems = manifest.validate(m)
        self.assertTrue(any("svg_tool.ref" in p for p in problems))
        self.assertTrue(any(p.startswith("'document_project.packages[0].url' muss von") for p in problems))
        m["document_project"] = None
        self.assertTrue(any("document_project" in p for p in manifest.validate(m)))
        del m["document_project"]
        self.assertEqual(manifest.validate(m), [])

    def test_cleanup_keeps_wheels(self):
        m = real_manifest()
        with tempfile.TemporaryDirectory() as d:
            paths = Paths(Path(d))
            paths.ensure()
            wheel = manifest.url_filename(m["document_project"]["packages"][0]["url"])
            (paths.downloads / wheel).write_bytes(b"x")
            (paths.downloads / "alt-1.0-py3-none-any.whl").write_bytes(b"x")
            names = [f.name for f in cleanup.unused_downloads(paths, m)]
            self.assertNotIn(wheel, names)
            self.assertIn("alt-1.0-py3-none-any.whl", names)


class ProjectsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.paths = Paths(Path(self.tmp.name))
        self.paths.ensure()
        self.m = real_manifest()
        for repo in ("4diac_training1", "4diac_template"):
            ws = self.paths.prj / repo / self.m["repos"][repo]["workspace"]
            for proj in ("test_B", "test_AX" if repo == "4diac_training1" else "Vorlage"):
                (ws / proj).mkdir(parents=True)
                (ws / proj / ".project").write_text("<projectDescription/>")
            (ws / ".lib").mkdir()
            (ws / "scratch").mkdir()   # ohne .project: kein Projekt

    def tearDown(self):
        self.tmp.cleanup()

    def test_projects_and_find(self):
        labels = [label for label, _ in document.projects(self.paths, self.m)]
        self.assertEqual(labels, ["4diac_training1/test_AX", "4diac_training1/test_B",
                                  "4diac_template/test_B", "4diac_template/Vorlage"])
        self.assertEqual(document.find_project(self.paths, self.m, "test_AX").name, "test_AX")
        p = document.find_project(self.paths, self.m, "4diac_template/test_B")
        self.assertEqual(p.relative_to(self.paths.prj).parts[0], "4diac_template")
        with self.assertRaises(document.DocumentError) as cm:
            document.find_project(self.paths, self.m, "test_B")   # in zwei Repos
        self.assertIn("nicht eindeutig", str(cm.exception))
        with self.assertRaises(document.DocumentError):
            document.find_project(self.paths, self.m, "gibtsnicht")

    def test_pdf_path_outside_repo(self):
        p = document.find_project(self.paths, self.m, "test_AX")
        self.assertEqual(document.pdf_path(self.paths, p),
                         self.paths.root / "dokumentation" / "4diac_training1_test_AX_Dokumentation.pdf")

    def test_not_ready_without_install(self):
        self.assertEqual(len(document.ready(self.paths, self.m)), 3)


if __name__ == "__main__":
    unittest.main()
