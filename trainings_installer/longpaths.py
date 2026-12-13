"""Lange Pfade (über 260 Zeichen) in Windows einschalten (KONZEPT.md 2.12).

Der Schalter LongPathsEnabled liegt unter HKLM und braucht Admin-Rechte. Der Installer läuft
selbst immer ohne erhöhte Rechte, daher:
- schon eingeschaltet → nichts tun,
- Benutzer ist Administrator (Schüler-Notebook) → EINE UAC-Abfrage nur für diesen einen
  Registry-Wert (reg.exe per „Als Administrator ausführen“),
- sonst (Lehrer-Notebook) → nur ein Hinweis, keine Abfrage.
Abgelehnte UAC oder Fehler sind nur ein Hinweis – die Installation läuft weiter.
"""
from __future__ import annotations

import ctypes
import os
from pathlib import Path

from . import winsys
from .report import Reporter

KEY = r"SYSTEM\CurrentControlSet\Control\FileSystem"
VALUE = "LongPathsEnabled"
ADMINS_SID = "S-1-5-32-544"   # VORDEFINIERT\Administratoren, sprachunabhängig
UAC_CANCELLED = 1223          # ERROR_CANCELLED

TITLE = "Lange Pfade (über 260 Zeichen)"
HINT_NO_ADMIN = (f"{TITLE} sind in Windows ausgeschaltet; ohne Administratorrechte kann der "
                 "Installer das nicht ändern. Manche Python-Pakete lassen sich dann nicht "
                 r"installieren. Abhilfe (Admin): HKLM\SYSTEM\CurrentControlSet\Control\FileSystem, "
                 "LongPathsEnabled = 1 (DWORD), danach neu starten")


def enabled() -> bool | None:
    """True/False; None, wenn der Wert nicht lesbar ist."""
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, KEY) as key:
            value, _typ = winreg.QueryValueEx(key, VALUE)
    except FileNotFoundError:
        return False
    except OSError:
        return None
    return value == 1


def elevated() -> bool:
    """Läuft dieser Prozess bereits mit Administratorrechten?"""
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except (AttributeError, OSError):
        return False


def is_admin() -> bool:
    """Ist der Benutzer Administrator – auch wenn UAC die Rechte gerade filtert?

    Mit gefiltertem Token führt whoami die Gruppe als „nur zum Verweigern“, aber mit SID.
    """
    if elevated():
        return True
    try:
        r = winsys.run(["whoami", "/groups", "/fo", "csv", "/nh"])
    except OSError:
        return False
    return r.returncode == 0 and ADMINS_SID in r.stdout


def _write_direct() -> None:
    import winreg
    with winreg.CreateKeyEx(winreg.HKEY_LOCAL_MACHINE, KEY, 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, VALUE, 0, winreg.REG_DWORD, 1)


def enable_via_uac() -> int:
    """reg.exe mit „Als Administrator ausführen“ – Windows zeigt die UAC-Abfrage.

    Rückgabe: Exit-Code von reg.exe (0 = gesetzt), UAC_CANCELLED bei abgelehnter Abfrage.
    """
    reg = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "reg.exe"
    args = rf'add "HKLM\{KEY}" /v {VALUE} /t REG_DWORD /d 1 /f'
    script = (f"try {{ $p = Start-Process -FilePath '{reg}' -ArgumentList '{args}' -Verb RunAs "
              f"-WindowStyle Hidden -Wait -PassThru -ErrorAction Stop; exit $p.ExitCode }} "
              f"catch {{ exit {UAC_CANCELLED} }}")
    return winsys.powershell(script).returncode


def ensure(rep: Reporter) -> None:
    """Einschalten, wenn nötig und möglich (Schritt beim Installieren)."""
    state = enabled()
    if state:
        rep.skip(f"{TITLE}: eingeschaltet")
        return
    if state is None:
        rep.warn(f"{TITLE}: Einstellung nicht lesbar")
        return
    if elevated():
        try:
            _write_direct()
        except OSError as e:
            rep.warn(f"{TITLE}: konnte nicht eingeschaltet werden ({e})")
            return
    elif is_admin():
        rep.info(f"{TITLE} einschalten – Windows fragt dazu einmal nach Administratorrechten")
        code = enable_via_uac()
        if code == UAC_CANCELLED:
            rep.warn(f"{TITLE}: Abfrage abgelehnt – bleibt ausgeschaltet "
                     "(der nächste Lauf fragt erneut)")
            return
        if code != 0:
            rep.warn(f"{TITLE}: konnte nicht eingeschaltet werden (reg.exe Code {code})")
            return
    else:
        rep.warn(HINT_NO_ADMIN)
        return
    if enabled():
        rep.done(f"{TITLE} eingeschaltet – sicher wirksam nach dem nächsten Neustart")
    else:
        rep.warn(f"{TITLE}: Wert gesetzt, aber nicht wirksam (Gruppenrichtlinie?)")


def check(rep: Reporter) -> None:
    """Nur melden (--check)."""
    state = enabled()
    if state:
        rep.skip(f"{TITLE}: eingeschaltet")
    elif state is None:
        rep.warn(f"{TITLE}: Einstellung nicht lesbar")
    else:
        rep.warn(f"{TITLE}: ausgeschaltet – „Installieren / Reparieren“ schaltet sie ein "
                 "(nur mit Administratorrechten)")
