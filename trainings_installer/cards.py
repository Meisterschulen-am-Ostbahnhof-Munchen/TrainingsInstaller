"""Aufgabenkarten zu Training 1 (KONZEPT.md 2.8).

Aus training1_cards kommen nur die Release-Dateien (fertige PDFs), kein Klon. Sie liegen in
C:\\ms\\sl\\karten. Welche Dateien von uns stammen, steht in .ms-sl-files – nur diese werden
bei einer neuen Version ersetzt bzw. gelöscht, fremde Dateien im Ordner bleiben.

Optional `archives`: ZIPs mit Einzelkarten (z. B. karten-test_AX-single.zip), entpackt nach
karten/<folder>/. Eigene Ordner stehen als „<folder>/“ in .ms-sl-files; im Ordner merkt
sich .ms-sl-archive die SHA256 des ZIPs (= aktuell). Ein fremder Ordner gleichen Namens
bleibt unangetastet. Entpackt wird nur unter <folder>/, Pfade nach außen werden abgelehnt.
"""
from __future__ import annotations

import shutil
import zipfile
from pathlib import Path

from .download import fetch, sha256_file
from .manifest import url_filename
from .paths import Paths
from .report import Reporter

FILES_LIST = ".ms-sl-files"
ARCHIVE_MARK = ".ms-sl-archive"


class CardsError(Exception):
    pass


def folder(paths: Paths, m: dict) -> Path:
    return paths.root / m["task_cards"]["target"]


def _owned(d: Path) -> set[str]:
    f = d / FILES_LIST
    return set(f.read_text(encoding="utf-8").split()) if f.is_file() else set()


def _archive_ok(d: Path, a: dict) -> bool:
    mark = d / a["folder"] / ARCHIVE_MARK
    return mark.is_file() and mark.read_text(encoding="ascii").strip() == a["sha256"]


def missing(paths: Paths, m: dict) -> list[str]:
    """Dateien bzw. Einzelkarten-Ordner, die fehlen oder nicht zur SHA256 im Manifest passen."""
    d = folder(paths, m)
    out = []
    for e in m["task_cards"]["files"]:
        f = d / url_filename(e["url"])
        if not f.is_file() or sha256_file(f) != e["sha256"]:
            out.append(f.name)
    out += [a["folder"] + "/" for a in m["task_cards"].get("archives", []) if not _archive_ok(d, a)]
    return out


def _extract(zip_path: Path, dest: Path, top: str) -> int:
    """Nur Einträge unter <top>/ nach dest/<top>/ entpacken. Gibt die Anzahl Dateien zurück."""
    base = dest.resolve()
    n = 0
    with zipfile.ZipFile(zip_path) as z:
        for info in z.infolist():
            parts = info.filename.split("/")
            if parts[0] != top or ".." in parts or "\\" in info.filename or ":" in info.filename:
                raise CardsError(f"Unerwarteter Eintrag in {zip_path.name}: {info.filename!r}")
            target = (dest / info.filename).resolve()
            if base not in target.parents:
                raise CardsError(f"Unerwarteter Eintrag in {zip_path.name}: {info.filename!r}")
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with z.open(info) as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out)
            n += 1
    return n


def _install_archive(paths: Paths, d: Path, a: dict, owned: set[str], rep: Reporter) -> bool:
    """Einen Einzelkarten-Ordner aktuell machen. True = geändert."""
    top = a["folder"]
    key = top + "/"
    if _archive_ok(d, a):
        owned.add(key)
        return False
    if (d / top).exists() and key not in owned:
        rep.warn(f"{d / top} gehört nicht zum Installer und wird nicht überschrieben – "
                 "bitte umbenennen, dann erneut „Installieren / Reparieren“")
        return False
    archive = paths.downloads / url_filename(a["url"])
    rep.info(f"Lade {archive.name} …")
    fetch(a["url"], archive, a["sha256"], rep.progress)
    tmp = d / (".neu-" + top)
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    try:
        count = _extract(archive, tmp, top)
        (tmp / top / ARCHIVE_MARK).write_text(a["sha256"], encoding="ascii")
        owned.add(key)
        _write_owned(d, owned)   # vor dem Tausch merken: auch bei Abbruch als eigen erkennbar
        shutil.rmtree(d / top, ignore_errors=True)
        (tmp / top).rename(d / top)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    rep.info(f"{count} Einzelkarten nach {d / top} entpackt")
    return True


def _write_owned(d: Path, names: set[str]) -> None:
    (d / FILES_LIST).write_text("".join(f"{n}\n" for n in sorted(names)), encoding="utf-8")


def install(paths: Paths, m: dict, rep: Reporter) -> None:
    c = m["task_cards"]
    d = folder(paths, m)
    owned = _owned(d)
    wanted = {url_filename(e["url"]) for e in c["files"]}
    wanted |= {a["folder"] + "/" for a in c.get("archives", [])}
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
    for a in c.get("archives", []):
        changed |= _install_archive(paths, d, a, owned, rep)
    for old in sorted(owned - wanted):   # nur eigene Dateien/Ordner einer älteren Version
        if old.endswith("/"):
            shutil.rmtree(d / old.rstrip("/"), ignore_errors=True)
        else:
            (d / old).unlink(missing_ok=True)
        owned.discard(old)
        rep.info(f"Alte Karten gelöscht: {old}")
        changed = True
    _write_owned(d, owned)
    if changed:
        rep.done(f"Aufgabenkarten {c['version']} abgelegt in {d}")
    else:
        rep.skip(f"Aufgabenkarten {c['version']}")
