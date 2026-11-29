"""HTTPS-Prüfung über den Windows-Zertifikatspeicher (trust.py, _vendor/truststore)."""
from __future__ import annotations

import ssl
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from trainings_installer import trust  # noqa: E402


class TrustTest(unittest.TestCase):
    def test_vendored_truststore_importable(self):
        from trainings_installer._vendor import truststore
        self.assertTrue(hasattr(truststore, "inject_into_ssl"))
        self.assertTrue((ROOT / "trainings_installer" / "_vendor" / "truststore" / "LICENSE").is_file())

    @unittest.skipUnless(sys.platform == "win32", "nur unter Windows")
    def test_injected_and_still_verifying(self):
        self.assertTrue(trust.use_windows_store())
        self.assertTrue(trust.use_windows_store())   # zweiter Aufruf schadet nicht
        ctx = ssl.create_default_context()
        self.assertEqual(ctx.verify_mode, ssl.CERT_REQUIRED)   # Prüfung bleibt an
        self.assertTrue(ctx.check_hostname)

    def test_main_activates_first(self):
        src = (ROOT / "trainings_installer" / "__main__.py").read_text(encoding="utf-8")
        self.assertLess(src.index("use_windows_store()"), src.index("from .cli"))


if __name__ == "__main__":
    unittest.main()
