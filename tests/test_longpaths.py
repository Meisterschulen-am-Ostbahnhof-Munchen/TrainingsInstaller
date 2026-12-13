"""Lange Pfade (KONZEPT.md 2.12) – ohne Registry-Änderung, alles gemockt."""
from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from trainings_installer import longpaths  # noqa: E402
from trainings_installer.report import Reporter  # noqa: E402

P = "trainings_installer.longpaths."


class LongPathsTest(unittest.TestCase):
    def run_ensure(self, states, elevated=False, admin=False, uac=0):
        rep = Reporter()
        with mock.patch(P + "enabled", side_effect=states), \
                mock.patch(P + "elevated", return_value=elevated), \
                mock.patch(P + "is_admin", return_value=admin), \
                mock.patch(P + "_write_direct") as direct, \
                mock.patch(P + "enable_via_uac", return_value=uac) as uac_call:
            longpaths.ensure(rep)
        return rep.report, direct, uac_call

    def test_already_enabled(self):
        r, direct, uac = self.run_ensure([True], admin=True)
        self.assertTrue(r.skipped)
        direct.assert_not_called()
        uac.assert_not_called()

    def test_admin_gets_uac(self):
        r, direct, uac = self.run_ensure([False, True], admin=True)
        uac.assert_called_once()
        direct.assert_not_called()
        self.assertTrue(r.done)
        self.assertTrue(r.ok)

    def test_no_admin_only_hint(self):
        r, direct, uac = self.run_ensure([False], admin=False)
        uac.assert_not_called()
        direct.assert_not_called()
        self.assertEqual(r.warnings, [longpaths.HINT_NO_ADMIN])
        self.assertTrue(r.ok)   # nur Hinweis, kein Fehler

    def test_uac_declined_is_warning(self):
        r, _d, _u = self.run_ensure([False], admin=True, uac=longpaths.UAC_CANCELLED)
        self.assertIn("abgelehnt", r.warnings[0])
        self.assertTrue(r.ok)

    def test_elevated_writes_directly(self):
        r, direct, uac = self.run_ensure([False, True], elevated=True, admin=True)
        direct.assert_called_once()
        uac.assert_not_called()
        self.assertTrue(r.done)

    def test_set_but_not_effective(self):
        r, _d, _u = self.run_ensure([False, False], admin=True)
        self.assertFalse(r.done)
        self.assertTrue(r.warnings)

    def test_unreadable(self):
        r, direct, uac = self.run_ensure([None], admin=True)
        uac.assert_not_called()
        self.assertTrue(r.warnings)

    def test_is_admin_by_sid_even_when_filtered(self):
        out = '"VORDEFINIERT\\Administratoren","Alias","S-1-5-32-544","Gruppe nur zum Verweigern"\r\n'
        done = subprocess.CompletedProcess([], 0, stdout=out, stderr="")
        with mock.patch(P + "elevated", return_value=False), \
                mock.patch("trainings_installer.winsys.run", return_value=done):
            self.assertTrue(longpaths.is_admin())
        user = subprocess.CompletedProcess([], 0, stdout='"VORDEFINIERT\\Benutzer","Alias","S-1-5-32-545",""', stderr="")
        with mock.patch(P + "elevated", return_value=False), \
                mock.patch("trainings_installer.winsys.run", return_value=user):
            self.assertFalse(longpaths.is_admin())

    def test_uac_script_uses_runas_and_reg(self):
        done = subprocess.CompletedProcess([], 0, stdout="", stderr="")
        with mock.patch("trainings_installer.winsys.powershell", return_value=done) as ps:
            self.assertEqual(longpaths.enable_via_uac(), 0)
        script = ps.call_args[0][0]
        self.assertIn("-Verb RunAs", script)
        self.assertIn("reg.exe", script)
        self.assertIn(r'"HKLM\SYSTEM\CurrentControlSet\Control\FileSystem" /v LongPathsEnabled', script)

    @unittest.skipUnless(sys.platform == "win32", "nur Windows")
    def test_enabled_reads_registry(self):
        self.assertIn(longpaths.enabled(), (True, False, None))   # nur lesen


if __name__ == "__main__":
    unittest.main()
