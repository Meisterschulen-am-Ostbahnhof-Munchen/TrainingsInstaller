"""Aufgabenkarten zu Training 1 (KONZEPT.md 2.8).

Aus training1_cards kommen nur die Release-Dateien (fertige PDFs), kein Klon. Sie liegen in
C:\\ms\\sl\\karten. Welche Dateien von uns stammen, steht in .ms-sl-files – nur diese werden
bei einer neuen Version ersetzt bzw. gelöscht, fremde Dateien im Ordner bleiben.
"""
from __future__ import annotations

from pathlib import Path

from .download import fetch, sha256_file
from .manifest import url_filename
from .paths import Paths
from .report import Reporter

FILES_LIST = ".ms-sl-files"


def folder(paths: Paths, m: dict) -> Path:
    return paths.root / m["task_cards"]["target"]


def _owned(d: Path) -> set[str]:
    f = d / FILES_LIST
    return set(f.read_text(encoding="utf-8").split()) if f.is_file() else set()


def missing(paths: Paths, m: dict) -> list[str]:
    """Dateien, die fehlen oder nicht zur SHA256 im Manifest passen."""
    d = folder(paths, m)
    out = []
    for e in m["task_cards"]["files"]:
        f = d / url_filename(e["url"])
        if not f.is_file() or sha256_file(f) != e["sha256"]:
            out.append(f.name)
    return out


def install(paths: Paths, m: dict, rep: Reporter) -> None:
    c = m["task_cards"]
    d = folder(paths, m)
    todo = missing(paths, m)
    if not todo:
        rep.skip(f"Aufgabenkarten {c['version']}")
        return
    d.mkdir(parents=True, exist_ok=True)
    wanted = set()
    for e in c["files"]:
        name = url_filename(e["url"])
        wanted.add(name)
        if name in todo:
            rep.info(f"Lade {name} …")
            fetch(e["url"], d / name, e["sha256"], rep.progress)
    for old in sorted(_owned(d) - wanted):   # nur eigene Dateien einer älteren Version
        (d / old).unlink(missing_ok=True)
        rep.info(f"Alte Karten gelöscht: {old}")
    (d / FILES_LIST).write_text("\n".join(sorted(wanted)) + "\n", encoding="utf-8")
    rep.done(f"Aufgabenkarten {c['version']} abgelegt in {d}")
