"""Firmware übers Netz (ota.py): Prüfregeln und kompletter Ablauf gegen einen Ersatz-Knoten."""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from trainings_installer import flash, ota  # noqa: E402
from trainings_installer.paths import Paths  # noqa: E402
from trainings_installer.report import Reporter  # noqa: E402

BUILD = "v0.27-alpha-b-266-g5494b8ae"


def info(target="esp32s31", rev="0.0", board=None, version="v0.27-alpha-b-241-gb84a360e-dir",
         partition="ota_0") -> dict:
    app = {"project": "Application", "version": version, "partition": partition}
    if board is not None:
        app["board"] = board
    return {"app": app, "chip": {"target": target, "model": target.upper(), "revision": rev}}


class RulesTest(unittest.TestCase):
    def test_chip_board_revision(self):
        self.assertIsNone(ota.check_device("ESP32S31_Trainer20", info()))
        self.assertIn("für esp32s3", ota.check_device("ESP32S3_dual_can", info()))
        self.assertIsNone(ota.check_device("ESP32S3_dual_can", info("esp32s3", board="ESP32S3_dual_can")))
        self.assertIn("ESP32S3_deca_out wählen",
                      ota.check_device("ESP32S3_dual_can", info("esp32s3", board="ESP32S3_deca_out")))
        self.assertIsNone(ota.check_device("ESP32S3_dual_can", info("esp32s3", board="default")))
        self.assertIn("ohne _V3", ota.check_device("ESP32P4_NodeISO20_V3", info("esp32p4", "1.3")))
        self.assertIsNone(ota.check_device("ESP32P4_NodeISO20_V3", info("esp32p4", "3.1")))

    def test_current_and_board(self):
        self.assertTrue(ota.is_current(info(version=BUILD + "-dir"), BUILD))
        self.assertFalse(ota.is_current(info(), BUILD))
        self.assertIsNone(ota.board(info(board="default")))
        self.assertEqual(ota.revision(info(rev="3.1")), (3, 1))

    def test_only_internal_hosts(self):
        self.assertTrue(ota.is_internal("192.168.4.17"))
        self.assertTrue(ota.is_internal("fe80::1"))
        self.assertFalse(ota.is_internal("8.8.8.8"))
        with mock.patch("socket.getaddrinfo", return_value=[(0, 0, 0, "", ("140.82.121.4", 80))]):
            with self.assertRaisesRegex(flash.FlashError, "kein Gerät im internen Netz"):
                ota.resolve("github.com")


class FakeNode:
    """Knoten mit /deviceinfo/, /space/, /upload/, /update/, /delete/ wie file_server."""

    def __init__(self, state: dict):
        self.state = state
        node = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, body=b"", ctype="text/plain"):
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if self.path == "/deviceinfo/":
                    self._send(200, json.dumps(node.state["info"]).encode(), "application/json")
                elif self.path == "/space/?json":
                    self._send(200, json.dumps({"used": 100, "total": node.state["total"]}).encode())
                else:
                    self._send(200, b"index")

            def do_POST(self):
                if self.path.startswith("/ota/") and node.state.get("ota_close_early"):
                    # wie der P4 (b-276) bei falschem ?board=: 409 ohne den Inhalt zu lesen, Verbindung zu
                    node.state["ota_path"] = self.path
                    self._send(409, b"image for board X, this board is Y")
                    self.close_connection = True
                    self.connection.shutdown(2)
                    return
                n = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(n) if n else b""
                name = self.path.split("/", 2)[-1]
                if self.path.startswith("/upload/"):
                    node.state["files"][name] = body
                    self._send(303)
                elif self.path.startswith("/update/"):
                    if name not in node.state["files"]:
                        self._send(404, b"File does not exist")
                        return
                    node.state["updated"] = node.state["files"][name]
                    node.state["info"]["app"].update(version=node.state["new_version"], partition="ota_1")
                    self._send(200, b"File uploaded successfully, OTA Update done, Rebooting...")
                elif self.path.startswith("/ota/"):
                    node.state["ota_path"] = self.path
                    if node.state.get("ota_reject"):
                        self._send(409, node.state["ota_reject"].encode())
                        return
                    node.state["streamed"] = body
                    node.state["info"]["app"].update(version=node.state["new_version"], partition="ota_1")
                    self._send(200, b"OTA Update done, Rebooting...")
                elif self.path.startswith("/delete/"):
                    node.state["files"].pop(name, None)
                    self._send(303)
                else:
                    self._send(404)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.host = f"127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class OtaRunTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.paths = Paths(self.tmp / "sl")
        fw = self.paths.firmware
        (fw / "ESP32S31_Trainer20").mkdir(parents=True)
        self.image = fw / "ESP32S31_Trainer20" / "Application_ESP32S31_Trainer20.bin"
        self.image.write_bytes(b"\xe9" + b"x" * 200_000)
        (fw / "ESP32S3_dual_can").mkdir()
        (fw / "ESP32S3_dual_can" / "Application_ESP32S3_dual_can.bin").write_bytes(b"s3")
        (fw / "firmware.json").write_text(json.dumps({"build": BUILD, "targets": {
            "ESP32S31_Trainer20": {"application": {"file": self.image.name}},
            "ESP32S3_dual_can": {"application": {"file": "Application_ESP32S3_dual_can.bin"}}}}),
            encoding="utf-8")
        self.state = {"info": info(), "files": {}, "total": 10_000_000, "new_version": BUILD}
        self.node = FakeNode(self.state)
        self.progress = []
        self.rep = Reporter(on_progress=lambda *a: self.progress.append(a))

    def tearDown(self):
        self.node.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_ota(self, target="ESP32S31_Trainer20") -> bool:
        with mock.patch.object(ota, "resolve", return_value=self.node.host), \
                mock.patch.object(ota.time, "sleep"):
            return ota.ota(self.rep, self.paths, target, "logibus.local")

    def test_full_update(self):
        self.assertTrue(self.run_ota(), self.rep.report.text())
        self.assertEqual(self.state["updated"], self.image.read_bytes())
        self.assertEqual(self.state["files"], {})   # .bin danach gelöscht
        self.assertEqual(self.progress[-1][:2], (self.image.stat().st_size,) * 2)
        self.assertTrue(any("Board nicht" in w for w in self.rep.report.warnings))
        self.assertIn("läuft auf logibus.local", self.rep.report.text())

    def test_stream_without_data_space(self):
        self.state["info"] = info(board="ESP32S31_Trainer20")
        self.state["info"]["ota"] = {"stream": True}
        self.state["total"] = 1000   # /data voll – mit /ota/ egal
        self.assertTrue(self.run_ota(), self.rep.report.text())
        self.assertEqual(self.state["streamed"], self.image.read_bytes())
        self.assertEqual(self.state["ota_path"], "/ota/?board=ESP32S31_Trainer20")
        self.assertEqual(self.state["files"], {})
        self.assertEqual(self.rep.report.warnings, [])   # Board gemeldet: kein Hinweis

    def test_stream_rejected_and_too_big(self):
        self.state["info"] = info(board="ESP32S31_Trainer20")
        self.state["info"]["ota"] = {"stream": True, "max_size": 4_194_304}
        self.state["ota_reject"] = "image for board X, this board is Y"
        self.assertFalse(self.run_ota())
        self.assertIn("HTTP 409): image for board X", self.rep.report.text())
        self.assertNotIn("streamed", self.state)
        self.state["info"]["ota"]["max_size"] = 1000
        self.state.pop("ota_path")
        self.assertFalse(self.run_ota())
        self.assertIn("zu groß", self.rep.report.text())
        self.assertNotIn("ota_path", self.state)   # gar nicht erst gesendet

    def test_stream_rejected_mid_transfer_is_an_error(self):
        self.state["info"] = info(board="ESP32S31_Trainer20")
        self.state["info"]["ota"] = {"stream": True}
        self.state["ota_close_early"] = True
        self.image.write_bytes(bytes([0xE9]) + b"x" * 8_000_000)   # größer als die Socket-Puffer
        with mock.patch.object(ota, "wait_for_reboot") as wait:
            self.assertFalse(self.run_ota())
        wait.assert_not_called()   # kein Warten auf einen Neustart, den es nicht gibt
        self.assertIn("abgebrochen", self.rep.report.text())
        self.assertNotIn("streamed", self.state)

    def test_wrong_chip_uploads_nothing(self):
        self.state["info"] = info("esp32p4", "1.3")
        self.assertFalse(self.run_ota())
        self.assertEqual(self.state["files"], {})
        self.assertNotIn("updated", self.state)

    def test_wrong_board_uploads_nothing(self):
        self.state["info"] = info("esp32s3", board="ESP32S3_deca_out")
        self.assertFalse(self.run_ota("ESP32S3_dual_can"))
        self.assertIn("ESP32S3_deca_out wählen", self.rep.report.text())
        self.assertEqual(self.state["files"], {})

    def test_already_current(self):
        self.state["info"] = info(version=BUILD, board="ESP32S31_Trainer20")
        self.assertTrue(self.run_ota())
        self.assertNotIn("updated", self.state)
        self.assertIn("läuft schon", self.rep.report.text())

    def test_no_space(self):
        self.state["total"] = 1000
        self.assertFalse(self.run_ota())
        self.assertIn("Zu wenig Platz", self.rep.report.text())
        self.assertEqual(self.state["files"], {})

    def test_wrong_version_after_reboot(self):
        self.state["new_version"] = "v0.27-alpha-b-200-gaaaaaaa"
        self.assertFalse(self.run_ota())
        self.assertIn("erwartet " + BUILD, self.rep.report.text())
        self.assertEqual(self.state["files"], {})   # auch dann aufgeräumt


if __name__ == "__main__":
    unittest.main()
