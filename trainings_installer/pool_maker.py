"""Pool Maker: ISOBUS Object Pools bauen, prüfen und bearbeiten (KONZEPT.md 2.14).

Wie DocumentTheProject: Repo auf dem Tag aus dem Manifest nach tools\\pool-maker, die
Python-Pakete (PySide6, Pillow) als feste Wheels mit SHA256 in unser Python. PoolMaker.bat
wird nicht benutzt – es würde eine eigene .venv mit den jeweils neuesten Paketen anlegen.

Die Verknüpfung startet in prj, nicht im Programmordner: Pool Maker schlägt beim ersten Öffnen
das Arbeitsverzeichnis vor, und tools\\pool-maker wird beim Aktualisieren hart zurückgesetzt –
dort darf keine Schülerarbeit landen. Python findet das Programm deshalb über eine .pth-Datei.
"""
from __future__ import annotations

from pathlib import Path

from . import document
from .paths import Paths
from .report import Reporter

SHORTCUT = "Pool Maker"
MODULE = "poolmaker.gui"
PACKAGES_MARKER = ".ms-sl-packages-pool-maker"
IMPORT_PROBE = "import PIL; from PySide6 import QtWidgets, QtSvg"


def folder(paths: Paths, m: dict) -> Path:
    return paths.tools / document.repo_name(m["pool_maker"]["url"])


def icon(paths: Paths, m: dict) -> Path:
    return folder(paths, m) / "poolmaker" / "icon.ico"


def _pth(paths: Paths) -> Path:
    return paths.python / "Lib" / "site-packages" / "ms-sl-pool-maker.pth"


def _pth_ok(paths: Paths, m: dict) -> bool:
    f = _pth(paths)
    return f.is_file() and f.read_text(encoding="utf-8").strip() == str(folder(paths, m))


def install(paths: Paths, m: dict, rep: Reporter) -> None:
    e = m["pool_maker"]
    document.install_repo(paths, e, rep)
    document.install_packages(paths, e["packages"], PACKAGES_MARKER, IMPORT_PROBE, "Pool Maker", rep)
    if not _pth_ok(paths, m):
        _pth(paths).write_text(f"{folder(paths, m)}\n", encoding="utf-8")


def ready(paths: Paths, m: dict) -> list[str]:
    """Was fehlt (leer = bereit)."""
    e = m["pool_maker"]
    out = []
    if not document.repo_ok(paths, folder(paths, m), e["ref"]):
        out.append(f"{folder(paths, m).name} {e['ref']}")
    if not document.packages_installed(paths, e["packages"], PACKAGES_MARKER):
        out.append("Python-Pakete")
    if not _pth_ok(paths, m):
        out.append(_pth(paths).name)
    return out


def installed(paths: Paths, m: dict) -> bool:
    """Für die Verknüpfung: Programm und Pakete sind da (ohne Git-Aufruf)."""
    return ("pool_maker" in m and (folder(paths, m) / "poolmaker" / "gui.py").is_file()
            and _pth_ok(paths, m)
            and document.packages_installed(paths, m["pool_maker"]["packages"], PACKAGES_MARKER))
