"""Verknüpfungen und Workspace-Liste (KONZEPT.md 2.5).

Keine doppelten Verknüpfungen: Jede Verknüpfung hat einen festen Namen; eigene stehen in
C:\\ms\\sl\\shortcuts.json und werden überschrieben. Eine fremde gleichen Namens bleibt
unangetastet, dann heißt unsere „<Name> (Schule)“.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from . import pool_maker, repos, usbtreiber, winsys
from .paths import Paths
from .report import Reporter

INSTALLER_SHORTCUT = "4diac Trainings-Installer"
LOGIBUS_SHORTCUT = "logiBUS Gerät"
PUTTY_SHORTCUT = "PuTTY"
LOGIBUS_URL = "http://logibus.local/"   # Weboberfläche des Geräts (wie ota.DEFAULT_HOST)
SL_ICON = "sl.ico"   # Zeichen der Meisterschulen am Ostbahnhof, Farben laut Gestaltungsrichtlinien


@dataclass
class Shortcut:
    name: str
    target: str
    args: str
    workdir: str
    desktop: bool = True
    start_menu: bool = True
    icon: str = ""
    description: str = ""


def _ide_args(paths: Paths, data: str) -> str:
    return f'-data "{data}" -pluginCustomization "{paths.ide_customization}"'


def plan(paths: Paths, m: dict, rep: Reporter | None = None) -> list[Shortcut]:
    ide = str(paths.ide_exe)
    out = [
        Shortcut("4diac Projekte", str(paths.prj), "", str(paths.prj),
                 description="Ordner mit allen 4diac-Trainings"),
        Shortcut("4diac IDE", ide, _ide_args(paths, "@noDefault"), str(paths.prj),
                 description="4diac IDE mit Workspace-Auswahl"),
    ]
    for name, e in m["repos"].items():
        ws = repos.workspace(paths, name, e)
        if ws.is_dir():
            out.append(Shortcut(e["shortcut"], ide, _ide_args(paths, str(ws)), str(paths.ide)))
        for t in e.get("tool_shortcuts", []):
            script = repos.repo_dir(paths, name) / t["script"]
            if not script.is_file():
                # noch nicht geklont: kein Hinweis (der Klon-Fehler steht schon im Bericht)
                if rep and (repos.repo_dir(paths, name) / ".git").exists():
                    rep.warn(f"Verknüpfung „{t['name']}“ fehlt: {t['script']} ist im Tag "
                             f"{e['ref']} nicht enthalten")
                continue
            out.append(Shortcut(t["name"], str(paths.python / "pythonw.exe"), script.name,
                                str(repos.repo_dir(paths, name) / t["workdir"])))
    c = m.get("task_cards")
    if c and (paths.root / c["target"]).is_dir():
        d = str(paths.root / c["target"])
        out.append(Shortcut(c["shortcut"], d, "", d,
                            description="Aufgabenkarten zu Training 1 (PDF zum Drucken)"))
    tpl = next(e for e in m["repos"].values() if e.get("template_for_new_projects"))
    for proj in repos.own_projects(paths, m):
        out.append(Shortcut(f"4diac – {proj.name}", ide,
                            _ide_args(paths, str(proj / tpl["workspace"])), str(paths.ide)))
    page = usbtreiber.page_path(paths)
    if page.is_file():
        out.append(Shortcut(usbtreiber.SHORTCUT, str(page), "", str(paths.root),
                            description="Silabs CP210x und FTDI: Download-Links und Anleitung"))
    if pool_maker.installed(paths, m):
        out.append(Shortcut(pool_maker.SHORTCUT, str(paths.python / "pythonw.exe"),
                            f"-m {pool_maker.MODULE}", str(paths.prj),
                            icon=str(ico) if (ico := pool_maker.icon(paths, m)).is_file() else "",
                            description="ISOBUS Object Pools bauen, prüfen und bearbeiten"))
    if paths.putty_exe.is_file():
        out.append(Shortcut(PUTTY_SHORTCUT, str(paths.putty_exe), "", str(paths.root),
                            description="Terminal für serielle Schnittstelle (COM-Port) und SSH"))
    out.append(Shortcut(LOGIBUS_SHORTCUT, "explorer.exe", LOGIBUS_URL, str(paths.root),
                        description="Weboberfläche des logiBUS-Geräts im Browser"))
    out.append(Shortcut(
        INSTALLER_SHORTCUT, "powershell.exe",
        f'-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "{paths.installer / "install.ps1"}"',
        str(paths.installer), description="Installieren, Trainings aktualisieren, Neues Projekt …"))
    return out


def _load_owned(paths: Paths) -> set[str]:
    try:
        return set(json.loads(paths.shortcuts_json.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return set()


def resolve(planned: list[Shortcut], locations: dict[str, Path], owned: set[str]
            ) -> tuple[list[dict], list[str], list[str]]:
    """Ermittelt die .lnk-Pfade. Gibt (anzulegen, neue Eigentumsliste, Warnungen) zurück."""
    items: list[dict] = []
    keep: list[str] = []
    warnings: list[str] = []
    for s in planned:
        for loc, folder in locations.items():
            if (loc == "desktop" and not s.desktop) or (loc == "start" and not s.start_menu):
                continue
            path = None
            for candidate in (f"{s.name}.lnk", f"{s.name} (Schule).lnk"):
                p = folder / candidate
                if not p.exists() or str(p) in owned:
                    path = p
                    break
            if path is None:
                warnings.append(f"Verknüpfung „{s.name}“ nicht angelegt: fremde Verknüpfungen "
                                f"gleichen Namens in {folder}")
                continue
            keep.append(str(path))
            items.append({"path": str(path), "target": s.target, "args": s.args,
                          "workdir": s.workdir, "icon": s.icon, "description": s.description})
    return items, keep, warnings


def apply(paths: Paths, m: dict, rep: Reporter) -> None:
    folder = winsys.desktop_folder()
    locations = {"desktop": folder, "start": winsys.start_menu_dir()}
    owned = _load_owned(paths)
    items, keep, warnings = resolve(plan(paths, m, rep), locations, owned)
    for w in warnings:
        rep.warn(w)
    winsys.create_shortcuts(items)
    icon = folder_icon(paths)
    if icon:
        try:
            winsys.set_folder_icon(folder, icon, "Meisterschulen am Ostbahnhof – 4diac-Trainings: "
                                                 "IDE, Projekte, Karten, Installer")
        except OSError as e:
            rep.warn(f"Ordnersymbol für „{folder.name}“ nicht gesetzt: {e}")
    left = cleanup(owned - set(keep), rep)
    paths.shortcuts_json.write_text(json.dumps(sorted(set(keep) | left), ensure_ascii=False, indent=1),
                                    encoding="utf-8")
    rep.done(f"{len(items)} Verknüpfungen (Desktop-Ordner „{folder.name}“ + Startmenü)")


def folder_icon(paths: Paths) -> Path | None:
    """Symbol für den Ordner „SL“: das Zeichen der Meisterschulen (assets/sl.ico) aus der
    Installer-Kopie unter C:\\ms\\sl\\installer – nicht aus „Downloads“, das darf weg –,
    sonst das 4diac-Symbol der IDE."""
    for p in (paths.installer / "trainings_installer" / "assets" / SL_ICON, paths.ide_exe):
        if p.is_file():
            return p
    return None


def cleanup(old: set[str], rep: Reporter) -> set[str]:
    """Löscht eigene Verknüpfungen, die nicht mehr gebraucht werden – zu Trainings, die es
    nicht mehr gibt, und die einzelnen auf dem Desktop von vor dem Ordner „SL“. Gibt die
    zurück, die sich nicht löschen ließen (bleiben im Eigentum für den nächsten Lauf)."""
    left: set[str] = set()
    n = 0
    for p in map(Path, sorted(old)):
        try:
            if p.exists():
                p.unlink()
                n += 1
        except OSError as e:
            left.add(str(p))
            rep.warn(f"Alte Verknüpfung nicht gelöscht: {p} ({e})")
    if n:
        rep.info(f"{n} alte Verknüpfungen aufgeräumt")
    return left


# ------------------------------------------------------- Workspace-Liste der IDE

def _escape(path: str) -> str:
    return path.replace("\\", "\\\\").replace(":", "\\:")


def recent_workspaces_prefs(workspaces: list[Path]) -> str:
    entries = "\\n".join(_escape(str(w)) for w in workspaces)
    return ("eclipse.preferences.version=1\n"
            f"MAX_RECENT_WORKSPACES={max(10, len(workspaces))}\n"
            f"RECENT_WORKSPACES={entries}\n"
            "RECENT_WORKSPACES_PROTOCOL=3\n"
            "SHOW_RECENT_WORKSPACES=true\n"
            "SHOW_WORKSPACE_SELECTION_DIALOG=true\n")


def write_workspace_list(paths: Paths, m: dict, rep: Reporter) -> None:
    if not paths.ide.is_dir():
        return
    if winsys.running_ides(paths.tools):
        rep.warn("Workspace-Liste nicht geschrieben, weil die 4diac IDE läuft – "
                 "wird beim nächsten Start des Installers nachgeholt")
        return
    f = paths.ide / "configuration" / ".settings" / "org.eclipse.ui.ide.prefs"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(recent_workspaces_prefs(repos.all_workspaces(paths, m)), encoding="latin-1")
    rep.info("Workspace-Liste der IDE geschrieben")
