"""HTTPS-Zertifikate über Windows prüfen statt über OpenSSL.

Python bringt eine eigene TLS-Prüfung (OpenSSL) mit. Die kennt nicht alles, dem Windows
vertraut: Netze mit HTTPS-Prüfung (Firewall/Proxy mit eigenem Stammzertifikat, in Schulen
und Firmen üblich), per Gruppenrichtlinie verteilte Stammzertifikate, nachzuladende
Zwischenzertifikate. Dann scheitert jeder Download mit CERTIFICATE_VERIFY_FAILED, obwohl
Browser und PowerShell (der Bootstrap) dieselbe Adresse problemlos erreichen.

truststore (mitgeliefert in _vendor) lässt Windows selbst prüfen – wie Browser, PowerShell
und pip. Die Prüfung wird damit nicht abgeschaltet, sondern an Windows übergeben.
"""
from __future__ import annotations

import sys

active = False


def use_windows_store() -> bool:
    """Einmal ganz am Anfang aufrufen, vor dem ersten Download."""
    global active
    if active or sys.platform != "win32":
        return active
    try:
        from ._vendor import truststore
        truststore.inject_into_ssl()
        active = True
    except Exception:   # noqa: BLE001 – dann eben OpenSSL wie bisher
        active = False
    return active
