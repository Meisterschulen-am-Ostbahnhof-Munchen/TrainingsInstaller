"""Projekt dokumentieren: PDF im Schaltplan-Stil mit DocumentTheProject (KONZEPT.md 2.9).

Installiert werden
  - DocumentTheProject (Tag aus dem Manifest) nach tools\\DocumentTheProject
  - IEC61499_FunctionBlock_SVG nur als dessen Abhängigkeit (Grafiken, TGL-Schrift)
  - die Python-Pakete (reportlab, svglib, Pillow + Abhängigkeiten) als feste Wheel-Dateien mit
    SHA256, ohne Paket-Index: pip install --no-index --no-deps
Die PDFs landen in C:\\ms\\sl\\dokumentation, nie in den Git-Repos der Projekte.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from . import repos, winsys
from .download import fetch
from .manifest import url_filename
from .paths import Paths
from .report import Reporter

PACKAGES_MARKER = ".ms-sl-packages"
IMPORT_PROBE = "import reportlab, svglib, PIL, lxml"


class DocumentError(Exception):
    pass


def repo_name(url: str) -> str:
    name = url.rstrip("/").rsplit("/", 1)[-1]
    return name[:-4] if name.endswith(".git") else name


def tool_dir(paths: Paths, m: dict) -> Path:
    return paths.tools / repo_name(m["document_project"]["url"])


def svg_dir(paths: Paths, m: dict) -> Path:
    return paths.tools / repo_name(m["document_project"]["svg_tool"]["url"])


def output_dir(paths: Paths) -> Path:
    return paths.root / "dokumentation"


# ------------------------------------------------------------------------ Installation

def _packages_key(d: dict) -> str:
    return "\n".join(sorted(p["sha256"] for p in d["packages"])) + "\n"


def packages_ok(paths: Paths, m: dict) -> bool:
    f = paths.python / PACKAGES_MARKER
    return f.is_file() and f.read_text(encoding="ascii") == _packages_key(m["document_project"])


def repo_ok(paths: Paths, d: Path, ref: str) -> bool:
    if not (d / ".git").exists():
        return False
    try:
        return (repos.git(paths, "rev-parse", "HEAD", cwd=d)
                == repos.git(paths, "rev-parse", f"refs/tags/{ref}^{{commit}}", cwd=d))
    except repos.GitError:
        return False


def _repo(paths: Paths, e: dict, rep: Reporter) -> None:
    """Werkzeug-Repo auf den Tag bringen. Hier liegt keine Schülerarbeit – es wird hart gesetzt."""
    d = paths.tools / repo_name(e["url"])
    if repo_ok(paths, d, e["ref"]):
        rep.skip(f"{d.name} ({e['ref']})")
        return
    if (d / ".git").exists():
        repos.git(paths, "fetch", "--force", "origin", f"+refs/tags/{e['ref']}:refs/tags/{e['ref']}", cwd=d)
        repos.git(paths, "checkout", "--force", "--detach", f"refs/tags/{e['ref']}", cwd=d)
        repos.git(paths, "clean", "-ffdx", cwd=d)
        rep.done(f"{d.name} auf {e['ref']} gebracht")
        return
    neu = d.with_name(d.name + ".neu")
    for p in (neu, d):
        if p.exists():
            shutil.rmtree(p, onerror=_force_remove)
    rep.info(f"Klone {d.name} ({e['ref']}) …")
    repos.git(paths, "-c", "advice.detachedHead=false", "clone", "--branch", e["ref"], e["url"], str(neu))
    neu.rename(d)
    rep.done(f"{d.name} ({e['ref']}) geklont")


def _force_remove(func, path, _exc) -> None:
    os.chmod(path, 0o666)   # Git-Objekte sind schreibgeschützt
    func(path)


def _packages(paths: Paths, m: dict, rep: Reporter) -> None:
    d = m["document_project"]
    if packages_ok(paths, m):
        rep.skip(f"Python-Pakete für die Dokumentation ({len(d['packages'])})")
        return
    files = []
    for p in d["packages"]:
        dest = paths.downloads / url_filename(p["url"])
        if fetch(p["url"], dest, p["sha256"], rep.progress):
            rep.info(f"{dest.name} geladen, SHA256 geprüft")
        files.append(str(dest))
    py = str(paths.python / "python.exe")
    r = winsys.run([py, "-m", "pip", "install", "--no-index", "--no-deps", "--disable-pip-version-check",
                    "--no-warn-script-location", "--force-reinstall", *files])
    if r.returncode != 0:
        raise DocumentError(f"pip install fehlgeschlagen: {(r.stderr or r.stdout).strip()[-500:]}")
    r = winsys.run([py, "-c", IMPORT_PROBE])
    if r.returncode != 0:
        raise DocumentError(f"Funktionsprobe fehlgeschlagen: {(r.stderr or r.stdout).strip()[-500:]}")
    (paths.python / PACKAGES_MARKER).write_text(_packages_key(d), encoding="ascii")
    rep.done(f"Python-Pakete für die Dokumentation installiert ({len(files)})")


def install(paths: Paths, m: dict, rep: Reporter) -> None:
    d = m["document_project"]
    _repo(paths, d["svg_tool"], rep)   # nur als Abhängigkeit von DocumentTheProject
    _repo(paths, d, rep)
    _packages(paths, m, rep)


def ready(paths: Paths, m: dict) -> list[str]:
    """Was zum Dokumentieren fehlt (leer = bereit)."""
    d = m["document_project"]
    out = []
    for e in (d, d["svg_tool"]):
        if not repo_ok(paths, paths.tools / repo_name(e["url"]), e["ref"]):
            out.append(f"{repo_name(e['url'])} {e['ref']}")
    if not packages_ok(paths, m):
        out.append("Python-Pakete")
    return out


# ------------------------------------------------------------------------ Dokumentieren

def projects(paths: Paths, m: dict) -> list[tuple[str, Path]]:
    """Alle 4diac-Projekte in allen Workspaces als („Repo/Projekt“, Ordner)."""
    out = []
    for ws in repos.all_workspaces(paths, m):
        repo = ws.relative_to(paths.prj).parts[0]
        for p in sorted(ws.iterdir()):
            if p.is_dir() and not p.name.startswith(".") and (p / ".project").is_file():
                out.append((f"{repo}/{p.name}", p))
    return out


def find_project(paths: Paths, m: dict, spec: str) -> Path:
    p = Path(spec)
    if p.is_dir():
        return p.resolve()
    found = projects(paths, m)
    hits = [d for label, d in found if label.lower() == spec.replace("\\", "/").lower()]
    if not hits:   # nur der Projektname, wenn er eindeutig ist
        hits = [d for _, d in found if d.name.lower() == spec.lower()]
    if len(hits) == 1:
        return hits[0]
    names = ", ".join(label for label, d in found if d.name.lower() == spec.lower()) or \
        ", ".join(label for label, _ in found)
    raise DocumentError(f"Projekt „{spec}“ {'nicht eindeutig' if hits else 'nicht gefunden'} – "
                        f"bitte als Repo/Projekt angeben: {names}")


def pdf_path(paths: Paths, project: Path) -> Path:
    try:
        repo = project.resolve().relative_to(paths.prj.resolve()).parts[0]
        name = f"{repo}_{project.name}"
    except ValueError:
        name = project.name
    return output_dir(paths) / f"{name}_Dokumentation.pdf"


def document(rep: Reporter, paths: Paths | None = None, spec: str = "") -> bool:
    """--document: PDF eines Projekts erzeugen. spec = Ordner, „Repo/Projekt“ oder Projektname."""
    from . import core   # Zyklus vermeiden

    paths = paths or Paths.default()
    rep.info(f"Trainings-Installer {core.installer_version()} – Projekt dokumentieren")
    m = core.load_manifest()
    rep.step("Projekt dokumentieren")
    missing = ready(paths, m)
    if missing:
        rep.error("Dokumentation nicht installiert (" + ", ".join(missing)
                  + ") – bitte zuerst „Installieren / Reparieren“")
        return False
    try:
        project = find_project(paths, m, spec)
    except DocumentError as e:
        rep.error(str(e))
        return False
    out = pdf_path(paths, project)
    out.parent.mkdir(parents=True, exist_ok=True)
    rep.info(f"Projekt: {project}")
    rep.info("Das dauert bei großen Projekten ein bis zwei Minuten …")
    cmd = [str(paths.python / "python.exe"), str(tool_dir(paths, m) / "document_project.py"),
           str(project), "--svg-tool", str(svg_dir(paths, m)), "-o", str(out)]
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                          text=True, encoding="utf-8", errors="replace", env=env,
                          creationflags=winsys.CREATE_NO_WINDOW) as proc:
        for line in proc.stdout:
            if line.strip():
                rep.info(line.rstrip())
    if proc.returncode != 0 or not out.is_file():
        rep.error(f"DocumentTheProject ist mit Exit {proc.returncode} abgebrochen (Details oben)")
        return False
    rep.done(f"PDF erstellt: {out}")
    return rep.report.ok
