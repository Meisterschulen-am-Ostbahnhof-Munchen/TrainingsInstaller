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
        self.assertTrue(ok("x-1.0-cp312-abi3-win_amd64.whl", "3.15.2"))   # abi3: auch neuere Versionen
        self.assertFalse(ok("x-1.0-cp316-abi3-win_amd64.whl", "3.15.2"))
        self.assertFalse(ok("x-1.0-cp312-cp312-win_amd64.whl", "3.15.2"))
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
        missing = document.ready(self.paths, self.m)
        self.assertEqual(len(missing), 4 if "vt_render" in self.m["document_project"] else 3)
        self.assertEqual("vt_render" in self.m["document_project"], "vt-render" in missing)


class PoolTest(unittest.TestCase):
    """Bedienoberfläche: welcher ISO-Designer-Pool zu welchem Projekt gehört."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ventil = Path(self.tmp.name) / "repo" / "Ventilsteuerung"
        self.project = self.ventil / "4diacIDE-workspace" / "test_B"
        self.project.mkdir(parents=True)
        (self.project / ".project").write_text("<x/>", encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def pool(self, ws: str, translated: bool = True) -> Path:
        d = self.ventil / "ISO-DesignerProjects" / ws / "DefaultPool"
        (d / "Output").mkdir(parents=True)
        (d / "DefaultPool.jop").write_text("<x/>", encoding="utf-8")
        if translated:
            (d / "Output" / "DefaultPool.iop").write_bytes(b"iop")
        return d

    def test_single_pool_is_automatic(self):
        d = self.pool("Workspace")
        self.pool("Workspace_Halb", translated=False)   # ohne .iop zählt nicht
        choices, default = document.pool_choices(self.project)
        self.assertEqual([c[0] for c in choices], ["Workspace/DefaultPool"])
        self.assertEqual(default, d)

    def test_several_pools_without_json_no_default(self):
        self.pool("Workspace")
        self.pool("Workspace_Joystick")
        choices, default = document.pool_choices(self.project)
        self.assertEqual(len(choices), 2)
        self.assertIsNone(default)

    def test_pools_json_filters_and_defaults(self):
        self.pool("Workspace")
        joy = self.pool("Workspace_Joystick")
        self.pool("Workspace_AI")
        (self.ventil / "pools.json").write_text(json.dumps({"version": 1, "pools": [
            {"pool": "ISO-DesignerProjects/Workspace/DefaultPool", "projects": ["test_AX"], "default": True},
            {"pool": "ISO-DesignerProjects/Workspace_Joystick/DefaultPool", "title": "Joystick",
             "projects": ["test_B"], "default": True},
            {"pool": "ISO-DesignerProjects/Workspace_AI/DefaultPool", "projects": ["test_B"]},
            {"pool": "ISO-DesignerProjects/Gibts_nicht/DefaultPool", "projects": ["test_B"]}]}),
            encoding="utf-8")
        choices, default = document.pool_choices(self.project)
        self.assertEqual([c[0] for c in choices],
                         ["Workspace_Joystick/DefaultPool – Joystick", "Workspace_AI/DefaultPool"])
        self.assertEqual(default, joy.resolve())

    def test_vt_args(self):
        from trainings_installer.report import Reporter
        d = self.pool("Workspace")
        scripts = self.ventil / "scripts_central"
        scripts.mkdir()
        (scripts / "list_mask_objects.py").write_text("", encoding="utf-8")
        paths = Paths(Path(self.tmp.name) / "sl")
        rep = Reporter()
        args = document._vt_args(paths, {"repos": {}}, self.project, None, rep)
        self.assertEqual(args, ["--vt-pool", str(d), "--pool-scripts", str(scripts)])
        self.assertTrue(any("vt-render fehlt" in w for w in rep.report.warnings))
        exe = document.vt_render_exe(paths)
        exe.parent.mkdir(parents=True)
        exe.write_bytes(b"exe")
        self.assertEqual(document._vt_args(paths, {"repos": {}}, self.project, None, Reporter())[-2:],
                         ["--vt-render", str(exe)])
        self.assertEqual(document._vt_args(paths, {"repos": {}}, self.project, "", Reporter()), [])
        with self.assertRaises(document.DocumentError):
            document._vt_args(paths, {"repos": {}}, self.project, "Workspace_X/DefaultPool", Reporter())

    def test_vt_render_install(self):
        import hashlib
        import zipfile
        from trainings_installer.report import Reporter
        z = Path(self.tmp.name) / "vt-render-vt-render-v1.0.0-windows-x64.zip"
        with zipfile.ZipFile(z, "w") as f:
            f.writestr("vt-render-vt-render-v1.0.0-windows-x64/vt-render.exe", b"MZ")
            f.writestr("vt-render-vt-render-v1.0.0-windows-x64/LICENSE", b"MIT")
            f.writestr("vt-render-vt-render-v1.0.0-windows-x64/../boese.exe", b"x")
        sha = hashlib.sha256(z.read_bytes()).hexdigest()
        m = {"document_project": {"vt_render": {"version": "vt-render-v1.0.0", "url": z.as_uri(), "sha256": sha}}}
        paths = Paths(Path(self.tmp.name) / "sl")
        paths.ensure()
        self.assertFalse(document.vt_render_ok(paths, m))
        document._vt_render(paths, m, Reporter())
        self.assertEqual(document.vt_render_exe(paths).read_bytes(), b"MZ")
        self.assertTrue(document.vt_render_ok(paths, m))
        self.assertFalse((paths.tools / "boese.exe").exists())

    def test_vt_render_install_plain_exe(self):
        """Offizielles Release ab 1.8.0: vt-render-<Version>-Windows.exe ohne ZIP."""
        import hashlib
        from trainings_installer.report import Reporter
        exe = Path(self.tmp.name) / "vt-render-1.8.0-Windows.exe"
        exe.write_bytes(b"MZ-upstream")
        sha = hashlib.sha256(exe.read_bytes()).hexdigest()
        m = {"document_project": {"vt_render": {"version": "1.8.0", "url": exe.as_uri(), "sha256": sha}}}
        paths = Paths(Path(self.tmp.name) / "sl")
        paths.ensure()
        document._vt_render(paths, m, Reporter())
        self.assertEqual(document.vt_render_exe(paths).read_bytes(), b"MZ-upstream")
        self.assertTrue(document.vt_render_ok(paths, m))

    def test_manifest_vt_render_upstream_url(self):
        m = copy.deepcopy(real_manifest())
        base = "https://github.com/Open-Agriculture/AgIsoVirtualTerminal/releases/download/"
        ok = {"version": "1.8.0", "sha256": "a" * 64, "url": base + "1.8.0/vt-render-1.8.0-Windows.exe"}
        m["document_project"]["vt_render"] = ok
        self.assertEqual(manifest.validate(m), [])
        for bad in (base + "1.8.0/vt-render-1.7.0-Windows.exe",          # Version passt nicht
                    base + "1.8.0/AgISOVirtualTerminal-1.8.0-win64.exe",  # falsches Asset
                    "https://github.com/someone/AgIsoVirtualTerminal/releases/download/"
                    "1.8.0/vt-render-1.8.0-Windows.exe"):
            m["document_project"]["vt_render"] = dict(ok, url=bad)
            self.assertTrue(any("vt_render.url" in p for p in manifest.validate(m)), bad)

    def test_manifest_vt_render_checked(self):
        m = copy.deepcopy(real_manifest())
        ok = {"version": "vt-render-v1.0.0", "sha256": "a" * 64,
              "url": "https://github.com/Meisterschulen-am-Ostbahnhof-Munchen/AgIsoVirtualTerminal/"
                     "releases/download/vt-render-v1.0.0/vt-render-vt-render-v1.0.0-windows-x64.zip"}
        m["document_project"]["vt_render"] = ok
        self.assertEqual(manifest.validate(m), [])
        m["document_project"]["vt_render"] = dict(ok, url="https://example.com/vt-render.zip")
        self.assertTrue(any("vt_render.url" in p for p in manifest.validate(m)))

    def test_vt_render_exe_preferred(self):
        """Ab 0.1.12: vt_render_exe (offiziell) vor vt_render (Fork-ZIP für alte Installer)."""
        d = real_manifest()["document_project"]
        self.assertIs(manifest.vt_render_entry(d), d["vt_render_exe"])
        self.assertIs(manifest.vt_render_entry({"vt_render": d["vt_render"]}), d["vt_render"])
        self.assertIsNone(manifest.vt_render_entry({}))
        m = copy.deepcopy(real_manifest())
        m["document_project"]["vt_render_exe"]["url"] = "https://example.com/vt-render.exe"
        self.assertTrue(any("vt_render_exe.url" in p for p in manifest.validate(m)))

    def test_manifest_accepted_by_old_installers(self):
        """Selbst-Update: Installer bis 0.1.10 prüfen das neue Manifest mit ihrer alten Regel –
        'vt_render' muss das Fork-ZIP bleiben (KONZEPT.md 2.9)."""
        url = real_manifest()["document_project"]["vt_render"]["url"]
        self.assertTrue(url.startswith("https://github.com/Meisterschulen-am-Ostbahnhof-Munchen/"
                                       "AgIsoVirtualTerminal/releases/download/vt-render-v"), url)
        self.assertTrue(url.endswith("-windows-x64.zip"), url)


if __name__ == "__main__":
    unittest.main()
