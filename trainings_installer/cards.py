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


def _write_owned(d: Path, names: set[str]) -> None:
    (d / FILES_LIST).write_text("".join(f"{n}\n" for n in sorted(names)), encoding="utf-8")


def install(paths: Paths, m: dict, rep: Reporter) -> None:
    c = m["task_cards"]
    d = folder(paths, m)
    owned = _owned(d)
    wanted = {url_filename(e["url"]) for e in c["files"]}
    todo = missing(paths, m)
    if not todo and owned == wanted:
        rep.skip(f"Aufgabenkarten {c['version']}")
        return
    d.mkdir(parents=True, exist_ok=True)
    changed = False
    for e in c["files"]:
        name = url_filename(e["url"])
        f = d / name
        if name not in todo:
            owned.add(name)   # vorhanden und richtig (auch eine gleiche fremde Kopie)
            continue
        if f.exists() and name not in owned:
            rep.warn(f"{f} gehört nicht zum Installer und wird nicht überschrieben – "
                     "bitte umbenennen, dann erneut „Installieren / Reparieren“")
            continue
        rep.info(f"Lade {name} …")
        fetch(e["url"], f, e["sha256"], rep.progress)
        owned.add(name)
        _write_owned(d, owned)   # sofort merken: auch bei Abbruch später noch als eigene erkennbar
        changed = True
    for old in sorted(owned - wanted):   # nur eigene Dateien einer älteren Version
        (d / old).unlink(missing_ok=True)
        owned.discard(old)
        rep.info(f"Alte Karten gelöscht: {old}")
        changed = True
    _write_owned(d, owned)
    if changed:
        rep.done(f"Aufgabenkarten {c['version']} abgelegt in {d}")
    else:
        rep.skip(f"Aufgabenkarten {c['version']}")
