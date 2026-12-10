"""USB-Seriell-Treiber für die Geräte (KONZEPT.md 2.10): Silabs CP210x und FTDI.

Silabs und FTDI sperren automatische Downloads (HTTP 403 für alles außer Browsern), und die
Silabs-Lizenz erlaubt keine Weitergabe unveränderter Pakete. Deshalb lädt der BROWSER:
- beim ersten Installieren öffnet der Installer die beiden Download-Links im Standard-Browser
  (die ZIPs landen im Downloads-Ordner),
- C:\\ms\\sl\\USB-Treiber.html mit Links und Anleitung, im Ordner „SL“ als „USB-Treiber
  herunterladen“.
Installieren braucht Admin-Rechte – das macht die Lehrkraft (pnputil oder Rechtsklick auf
die .inf → Installieren). Meist holt Windows Update die Treiber ohnehin selbst.
"""
from __future__ import annotations

import html
import os
from pathlib import Path

from .paths import Paths
from .report import Reporter

PAGE = "USB-Treiber.html"
MARKER = "usb-treiber.geoeffnet"
SHORTCUT = "USB-Treiber herunterladen"

DRIVERS = (
    {"name": "Silicon Labs CP210x Universal Windows Driver", "version": "11.6.0",
     "chips": "CP2102, CP2102N, CP2104 …",
     "url": "https://www.silabs.com/documents/public/software/CP210x_Universal_Windows_Driver.zip",
     "page": "https://www.silabs.com/software-and-tools/usb-to-uart-bridge-vcp-drivers",
     "inf": "silabser.inf"},
    {"name": "FTDI VCP-Treiber (Windows Desktop, WHQL)", "version": "2.12.36.20",
     "chips": "FT232R, FT2232H, FT231X …",
     "url": "https://ftdichip.com/wp-content/uploads/2025/03/CDM-v2.12.36.20-WHQL-Certified.zip",
     "page": "https://ftdichip.com/drivers/vcp-drivers/",
     "inf": "ftdibus.inf und ftdiport.inf"},
)


def page_path(paths: Paths) -> Path:
    return paths.root / PAGE


def page_html() -> str:
    rows = "\n".join(
        f'<li><b>{html.escape(d["name"])}</b> {html.escape(d["version"])} '
        f'({html.escape(d["chips"])})<br>'
        f'<a href="{html.escape(d["url"])}">ZIP herunterladen</a> · '
        f'<a href="{html.escape(d["page"])}">Herstellerseite</a> – enthält '
        f'<code>{html.escape(d["inf"])}</code></li>'
        for d in DRIVERS)
    return f"""<!DOCTYPE html>
<html lang="de"><head><meta charset="utf-8"><title>USB-Treiber – 4diac-Trainings</title>
<style>body{{font-family:Segoe UI,Arial,sans-serif;max-width:52em;margin:2em auto;line-height:1.5}}
code{{background:#eee;padding:0 .3em}}li{{margin-bottom:.8em}}</style></head><body>
<h1>USB-Treiber für die logiBUS-Geräte</h1>
<p>Die Geräte melden sich über einen USB-Seriell-Wandler als COM-Port. Meist installiert
Windows Update den passenden Treiber beim ersten Einstecken selbst. Nur wenn im
Geräte-Manager kein COM-Port erscheint:</p>
<ol>
<li>Beide ZIPs herunterladen:
<ul>
{rows}
</ul></li>
<li>Die ZIPs entpacken (Rechtsklick → Alle extrahieren).</li>
<li><b>Mit Administratorrechten</b> installieren: im entpackten Ordner Rechtsklick auf die
<code>.inf</code>-Datei → Installieren, oder in einer Eingabeaufforderung als Administrator:<br>
<code>pnputil /add-driver "&lt;entpackter Ordner&gt;\\*.inf" /install</code></li>
<li>Gerät aus- und wieder einstecken; im Geräte-Manager erscheint der COM-Port.</li>
</ol>
</body></html>
"""


def _open(target: str) -> None:
    os.startfile(target)   # noqa: S606 – Standard-Browser bzw. -Programm


def install(paths: Paths, rep: Reporter, opener=_open) -> None:
    """Seite schreiben; beim ersten Mal die Downloads im Browser starten."""
    p = page_path(paths)
    text = page_html()
    if not p.is_file() or p.read_text(encoding="utf-8") != text:
        p.write_text(text, encoding="utf-8")
    marker = paths.root / MARKER
    if marker.exists():
        rep.skip(f"USB-Treiber (Anleitung: {p})")
        return
    if os.name != "nt" and opener is _open:
        return
    for d in DRIVERS:
        opener(d["url"])
    marker.write_text("\n".join(d["url"] for d in DRIVERS) + "\n", encoding="utf-8")
    rep.done(f"USB-Treiber: Downloads im Browser gestartet (Silabs CP210x, FTDI) – installieren "
             f"mit Admin-Rechten, Anleitung: {p}")
