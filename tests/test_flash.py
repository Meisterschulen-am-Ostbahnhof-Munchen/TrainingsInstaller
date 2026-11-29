"""Firmware aufspielen (KONZEPT 2.10): Chip/Target-Regeln, Port-Wahl, Ablauf mit Ersatz-esptool."""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from trainings_installer import flash, manifest  # noqa: E402
from trainings_installer.paths import Paths  # noqa: E402
from trainings_installer.report import Reporter  # noqa: E402

USB = flash.Port("COM5", r"\Device\USBSER000")
BRIDGE = flash.Port("COM7", r"\Device\Silabser0")
BUILTIN = flash.Port("COM1", r"\Device\Serial0")


class RulesTest(unittest.TestCase):
    def test_chip_for(self):
        self.assertEqual(flash.chip_for("ESP32P4_NodeISO20_V3"), "esp32p4")
        self.assertEqual(flash.chip_for("ESP32S31_Trainer20"), "esp32s31")
        self.assertEqual(flash.chip_for("ESP32S3_dual_can"), "esp32s3")
        self.assertEqual(flash.chip_for("HutschienenmopedXL"), "esp32s3")
        self.assertEqual(flash.chip_for("M5_CoreS3_1ETH"), "esp32s3")

    def test_p4_revision(self):
        self.assertIsNone(flash.check_revision("ESP32P4_NodeISO20_V3", "esp32p4", (3, 1)))
        self.assertIsNone(flash.check_revision("ESP32P4_NodeISO20", "esp32p4", (1, 3)))
        self.assertIn("ESP32P4_NodeISO20 wählen",
                      flash.check_revision("ESP32P4_NodeISO20_V3", "esp32p4", (1, 3)))
        self.assertIn("ESP32P4_NodeISO20_V3 wählen",
                      flash.check_revision("ESP32P4_NodeISO20", "esp32p4", (3, 0)))
        self.assertIn("nicht lesbar", flash.check_revision("ESP32P4_NodeISO20", "esp32p4", None))
        self.assertIsNone(flash.check_revision("ESP32S3_dual_can", "esp32s3", None))

    def test_pick_port(self):
        self.assertEqual(flash.pick_port([USB], None), "COM5")
        self.assertEqual(flash.pick_port([BUILTIN, USB], None), "COM5")   # eingebauter COM1 zählt nicht
        self.assertEqual(flash.pick_port([USB, BRIDGE], "COM7"), "COM7")
        with self.assertRaisesRegex(flash.FlashError, "Kein Gerät"):
            flash.pick_port([], None)
        with self.assertRaisesRegex(flash.FlashError, "Mehrere"):
            flash.pick_port([USB, BRIDGE], None)
        self.assertEqual(BRIDGE.label(), "COM7 (USB-UART-Brücke)")

    def test_manifest_entry(self):
        m = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest.validate(m), [])
        bad = dict(m, esptool={**m["esptool"], "url": "https://example.com/esptool.zip"})
        self.assertTrue(any("espressif" in p for p in manifest.validate(bad)))
        self.assertTrue(manifest.validate(dict(m, esptool=None)))


FAKE = r'''
import sys
args = sys.argv[1:]
rev = "{rev}"
if "chip-id" in args:
    print("esptool v5.7.0")
    print("Connected to ESP32-P4 on " + args[args.index("-p") + 1] + ":")
    print("Chip type:          ESP32-P4 (revision " + rev + ")")
    print("Chip ID: 0x0000")
    sys.exit(0)
if "write-flash" in args:
    open(sys.argv[0] + ".called", "w").write(" ".join(args))
    for done in (0, 1000, 2000):
        sys.stdout.write("Writing at 0x%08x [====] %d%% %d/2000 bytes...\r" % (done, done // 20, done))
    print("\nHash of data verified.")
    print("Hard resetting via RTS pin...")
    sys.exit(0)
sys.exit(3)
'''


class FlashRunTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.paths = Paths(self.tmp / "sl")
        fw = self.paths.firmware
        (fw / "ESP32P4_NodeISO20_V3").mkdir(parents=True)
        (fw / "ESP32P4_NodeISO20_V3" / "merged-flash_ESP32P4_NodeISO20_V3.bin").write_bytes(b"x" * 2000)
        (fw / "firmware.json").write_text(json.dumps({"build": "b-254", "targets": {
            "ESP32P4_NodeISO20_V3": {"merged_flash": {"file": "merged-flash_ESP32P4_NodeISO20_V3.bin"}},
            "ESP32P4_NodeISO20": {"merged_flash": {"file": "merged-flash_ESP32P4_NodeISO20.bin"}}}}),
            encoding="utf-8")
        self.script = self.tmp / "fake_esptool.py"
        self.progress = []
        self.rep = Reporter(on_progress=lambda *a: self.progress.append(a))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_flash(self, rev: str, target: str = "ESP32P4_NodeISO20_V3") -> bool:
        self.script.write_text(FAKE.replace("{rev}", rev), encoding="utf-8")
        real_run = flash._run

        def run(cmd, rep, label="", size=0):   # esptool.exe → python fake_esptool.py
            return real_run([sys.executable, str(self.script)] + cmd[1:], rep, label, size)

        with mock.patch.object(flash, "ensure_esptool", return_value=Path("esptool.exe")), \
                mock.patch.object(flash, "ports", return_value=[USB]), \
                mock.patch.object(flash, "_run", side_effect=run):
            return flash.flash(self.rep, self.paths, target, m={})

    def test_targets(self):
        self.assertEqual(flash.targets(self.paths), ["ESP32P4_NodeISO20", "ESP32P4_NodeISO20_V3"])

    def test_flash_ok(self):
        self.assertTrue(self.run_flash("v3.1"), self.rep.report.text())
        called = Path(str(self.script) + ".called").read_text()
        self.assertIn("--chip esp32p4 -b 921600 -p COM5 write-flash 0x0", called)
        self.assertTrue(called.endswith("merged-flash_ESP32P4_NodeISO20_V3.bin"))
        self.assertEqual(self.progress[-1][:2], (2000, 2000))
        self.assertIn("aufgespielt", self.rep.report.text())

    def test_wrong_revision_does_not_write(self):
        self.assertFalse(self.run_flash("v1.3"))
        self.assertFalse(Path(str(self.script) + ".called").exists())
        self.assertIn("ESP32P4_NodeISO20 wählen", self.rep.report.text())

    def test_missing_image(self):
        self.assertFalse(self.run_flash("v1.3", "ESP32P4_NodeISO20"))
        self.assertIn("fehlt", self.rep.report.text())


if __name__ == "__main__":
    unittest.main()
