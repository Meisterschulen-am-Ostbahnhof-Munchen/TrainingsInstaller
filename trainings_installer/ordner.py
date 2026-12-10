"""Ordner robust ersetzen und löschen (KONZEPT.md 2.11).

Unter Windows halten Virenscanner, Indexdienst oder ein offenes Explorer-Fenster oft kurz
oder dauerhaft Dateien offen; Löschen/Umbenennen scheitert dann mit „Zugriff verweigert“
(WinError 5) oder „wird von einem anderen Prozess verwendet“ (WinError 32).

- replace(neu, ziel): das alte Ziel erst zur Seite umbenennen (<ziel>.alt), dann neu an
  seine Stelle, dann <ziel>.alt löschen. Der alte Stand wird nie halb gelöscht: Scheitert
  ein Schritt, bleibt er vollständig (oder wird zurückbenannt).
- remove(p): löschen, schreibgeschützte Dateien inklusive.
- Beides mit einigen Wiederholungen für kurze Sperren. Bleibt die Sperre: LockedError mit
  einem Hinweis, was zu tun ist.
"""
from __future__ import annotations

import os
import shutil
import stat
import time
from pathlib import Path

TRIES = 6
DELAY = 0.25          # Sekunden, wächst linear: 0,25 + 0,5 + … ≈ 4 s insgesamt
LOCK_WINERRORS = {5, 32, 145}   # Zugriff verweigert, Datei in Benutzung, Ordner nicht leer
ALT = ".alt"


class LockedError(OSError):
    pass


def _transient(e: OSError) -> bool:
    return isinstance(e, PermissionError) or getattr(e, "winerror", None) in LOCK_WINERRORS


def _retry(fn):
    for i in range(TRIES):
        try:
            return fn()
        except FileNotFoundError:
            raise
        except OSError as e:
            if i == TRIES - 1 or not _transient(e):
                raise
            time.sleep(DELAY * (i + 1))
    return None


def hint(p: Path, e: OSError) -> str:
    return (f"{p} ist gesperrt ({e.strerror or e}) – ein Explorer-Fenster oder Programm, das "
            "darin etwas geöffnet hat, schließen und „Installieren / Reparieren“ erneut starten")


def _onexc(func, path, exc) -> None:
    if isinstance(exc, FileNotFoundError):
        return
    try:
        os.chmod(path, stat.S_IWRITE)   # z. B. Git-Objekte sind schreibgeschützt
    except OSError:
        pass
    try:
        _retry(lambda: func(path))
    except FileNotFoundError:
        pass


def remove(p: Path) -> None:
    """Ordner (oder Datei) löschen. LockedError, wenn er gesperrt bleibt."""
    if not os.path.lexists(p):
        return
    try:
        if p.is_dir() and not p.is_symlink():
            _retry(lambda: shutil.rmtree(p, onexc=_onexc))
        else:
            _onexc(os.unlink, str(p), PermissionError())
    except FileNotFoundError:
        return
    except OSError as e:
        raise LockedError(hint(p, e)) from e


def remove_quiet(p: Path) -> bool:
    try:
        remove(p)
        return True
    except OSError:
        return False


def leftovers(target: Path) -> list[Path]:
    """Reste früherer Tauschvorgänge: <ziel>.alt, <ziel>.alt2 …"""
    return sorted(target.parent.glob(target.name + ALT + "*"))


def _aside_name(target: Path) -> Path:
    for p in leftovers(target):
        remove_quiet(p)
    i = 1
    while True:
        cand = target.with_name(target.name + ALT + (str(i) if i > 1 else ""))
        if not os.path.lexists(cand):
            return cand
        i += 1


def replace(neu: Path, target: Path) -> None:
    """neu → target. Der alte Inhalt von target bleibt bei jedem Fehler vollständig erhalten."""
    old = None
    if os.path.lexists(target):
        old = _aside_name(target)
        try:
            _retry(lambda: target.rename(old))
        except OSError as e:
            raise LockedError(hint(target, e) + "; der bisherige Stand bleibt") from e
    try:
        _retry(lambda: neu.rename(target))
    except OSError as e:
        if old is not None:
            try:
                old.rename(target)
            except OSError:
                pass
        raise LockedError(hint(target, e) + "; der bisherige Stand bleibt") from e
    if old is not None:
        remove_quiet(old)   # gesperrt? Dann beim nächsten Mal (leftovers) – stört nicht
