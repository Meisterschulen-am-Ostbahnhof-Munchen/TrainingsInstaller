"""Projekt dokumentieren: PDF im Schaltplan-Stil mit DocumentTheProject (KONZEPT.md 2.9).

Installiert werden
  - DocumentTheProject (Tag aus dem Manifest) nach tools\\DocumentTheProject
  - IEC61499_FunctionBlock_SVG nur als dessen Abhängigkeit (Grafiken, TGL-Schrift)
  - die Python-Pakete (reportlab, svglib, Pillow + Abhängigkeiten) als feste Wheel-Dateien mit
    SHA256, ohne Paket-Index: pip install --no-index --no-deps
Die PDFs landen in C:\\ms\\sl\\dokumentation, nie in den Git-Repos der Projekte.

Bedienoberfläche (ISOBUS-Objektpool mit Masken und Icons, --vt-pool): Die ISO-Designer-Pools
liegen in den Repos (Ventilsteuerung/ISO-DesignerProjects/<Workspace>/<Pool>/ mit .jop und
Output/<Pool>.iop) – ISO-Designer selbst braucht es dafür nicht. Welcher Pool zu welchem
Projekt gehört, steht in Ventilsteuerung/pools.json; fehlt sie, gilt ein einziger Pool im
Repo automatisch. vt-render (Bilder der Masken) bringt der Installer als festes Release mit
(document_project.vt_render im Manifest).
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import zipfile
from pathlib import Path

from . import ordner, repos, winsys
from .download import fetch
from .manifest import url_filename, vt_render_entry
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


def vt_render_dir(paths: Paths) -> Path:
    return paths.tools / "vt-render"


def vt_render_exe(paths: Paths) -> Path:
    return vt_render_dir(paths) / "vt-render.exe"


def output_dir(paths: Paths) -> Path:
    return paths.root / "dokumentation"


# ------------------------------------------------------------------------ Installation

def _packages_key(packages: list[dict]) -> str:
    return "\n".join(sorted(p["sha256"] for p in packages)) + "\n"


def packages_installed(paths: Paths, packages: list[dict], marker: str) -> bool:
    f = paths.python / marker
    return f.is_file() and f.read_text(encoding="ascii") == _packages_key(packages)


def packages_ok(paths: Paths, m: dict) -> bool:
    return packages_installed(paths, m["document_project"]["packages"], PACKAGES_MARKER)


def repo_ok(paths: Paths, d: Path, ref: str) -> bool:
    if not (d / ".git").exists():
        return False
    try:
        return (repos.git(paths, "rev-parse", "HEAD", cwd=d)
                == repos.git(paths, "rev-parse", f"refs/tags/{ref}^{{commit}}", cwd=d)
                # gelöschte Dateien, auch mit „git rm“ vorgemerkte → reparieren (KONZEPT.md 2.9)
                and not repos.git(paths, "diff", "--name-only", "--no-renames", "--diff-filter=D",
                                  "HEAD", cwd=d))
    except repos.GitError:
        return False


def install_repo(paths: Paths, e: dict, rep: Reporter) -> None:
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
        ordner.remove(p)
    rep.info(f"Klone {d.name} ({e['ref']}) …")
    repos.git(paths, "-c", "advice.detachedHead=false", "clone", "--branch", e["ref"], e["url"], str(neu))
    ordner.replace(neu, d)
    rep.done(f"{d.name} ({e['ref']}) geklont")


def install_packages(paths: Paths, packages: list[dict], marker: str, probe: str, label: str,
                     rep: Reporter) -> None:
    """Feste Wheels (SHA256) ohne Paket-Index in unser Python; marker merkt sich den Satz."""
    if packages_installed(paths, packages, marker):
        rep.skip(f"Python-Pakete für {label} ({len(packages)})")
        return
    files = []
    for p in packages:
        dest = paths.downloads / url_filename(p["url"])
        if fetch(p["url"], dest, p["sha256"], rep.progress):
            rep.info(f"{dest.name} geladen, SHA256 geprüft")
        files.append(str(dest))
    py = str(paths.python / "python.exe")
    # Pakete wie Pillow teilen sich mehrere Sätze: bricht pip mittendrin ab, darf kein Merker
    # mehr „installiert“ sagen. Nach Erfolg kommen die der anderen Sätze zurück (2.14).
    others = {f: f.read_text(encoding="ascii") for f in paths.python.glob(".ms-sl-packages*")
              if f.name != marker}
    for f in (paths.python / marker, *others):
        f.unlink(missing_ok=True)
    r = winsys.run([py, "-m", "pip", "install", "--no-index", "--no-deps", "--disable-pip-version-check",
                    "--no-warn-script-location", "--force-reinstall", *files])
    if r.returncode != 0:
        raise DocumentError(f"pip install fehlgeschlagen: {(r.stderr or r.stdout).strip()[-500:]}")
    r = winsys.run([py, "-c", probe])
    if r.returncode != 0:
        raise DocumentError(f"Funktionsprobe fehlgeschlagen: {(r.stderr or r.stdout).strip()[-500:]}")
    for f, text in others.items():
        f.write_text(text, encoding="ascii")
    (paths.python / marker).write_text(_packages_key(packages), encoding="ascii")
    rep.done(f"Python-Pakete für {label} installiert ({len(files)})")


def vt_render_ok(paths: Paths, m: dict) -> bool:
    e = vt_render_entry(m["document_project"])
    if not e:
        return True
    f = vt_render_dir(paths) / "VERSION.ms-sl"
    return vt_render_exe(paths).is_file() and f.is_file() and f.read_text(encoding="ascii") == e["sha256"]


def _vt_render(paths: Paths, m: dict, rep: Reporter) -> None:
    """vt-render.exe nach tools/vt-render: offizielles AgIsoVirtualTerminal-Release (nackte .exe)
    oder früheres Fork-Release (ZIP)."""
    e = vt_render_entry(m["document_project"])
    if not e:
        return
    if vt_render_ok(paths, m):
        rep.skip(f"vt-render {e['version']}")
        return
    archive = paths.downloads / url_filename(e["url"])
    if fetch(e["url"], archive, e["sha256"], rep.progress):
        rep.info(f"{archive.name} geladen, SHA256 geprüft")
    neu = paths.tools / "vt-render.neu"
    ordner.remove(neu)
    neu.mkdir(parents=True)
    if archive.suffix.lower() == ".exe":
        shutil.copyfile(archive, neu / "vt-render.exe")
    else:
        with zipfile.ZipFile(archive) as z:
            for info in z.infolist():
                name = info.filename.rsplit("/", 1)[-1]
                if not info.is_dir() and name in ("vt-render.exe", "README.md", "LICENSE", "VERSION.txt"):
                    (neu / name).write_bytes(z.read(info))
    if not (neu / "vt-render.exe").is_file():
        ordner.remove_quiet(neu)
        raise DocumentError(f"{archive.name} enthält kein vt-render.exe")
    (neu / "VERSION.ms-sl").write_text(e["sha256"], encoding="ascii")
    ordner.replace(neu, vt_render_dir(paths))
    rep.done(f"vt-render {e['version']} installiert")


def install(paths: Paths, m: dict, rep: Reporter) -> None:
    d = m["document_project"]
    install_repo(paths, d["svg_tool"], rep)   # nur als Abhängigkeit von DocumentTheProject
    install_repo(paths, d, rep)
    install_packages(paths, d["packages"], PACKAGES_MARKER, IMPORT_PROBE, "die Dokumentation", rep)
    _vt_render(paths, m, rep)


def ready(paths: Paths, m: dict) -> list[str]:
    """Was zum Dokumentieren fehlt (leer = bereit)."""
    d = m["document_project"]
    out = []
    for e in (d, d["svg_tool"]):
        if not repo_ok(paths, paths.tools / repo_name(e["url"]), e["ref"]):
            out.append(f"{repo_name(e['url'])} {e['ref']}")
    if not packages_ok(paths, m):
        out.append("Python-Pakete")
    if not vt_render_ok(paths, m):
        out.append("vt-render")
    return out


# ------------------------------------------------------------------------ Bedienoberfläche

POOLS_JSON = "pools.json"


def _ventil(project: Path) -> Path:
    """<Repo>/Ventilsteuerung zu <Repo>/Ventilsteuerung/4diacIDE-workspace/<Projekt>."""
    return project.parent.parent


def pool_dirs(project: Path) -> list[Path]:
    """Alle übersetzten ISO-Designer-Pools des Repos (genau eine .jop und Output/<Pool>.iop)."""
    root = _ventil(project) / "ISO-DesignerProjects"
    out = []
    for d in (sorted(root.glob("*/*")) if root.is_dir() else []):
        jops = list(d.glob("*.jop")) if d.is_dir() else []
        if len(jops) == 1 and (d / "Output" / f"{jops[0].stem}.iop").is_file():
            out.append(d)
    return out


def pool_label(project: Path, pool: Path) -> str:
    return pool.resolve().relative_to((_ventil(project) / "ISO-DesignerProjects").resolve()).as_posix()


def pool_choices(project: Path) -> tuple[list[tuple[str, Path]], Path | None]:
    """(Auswahl [(Anzeige, Ordner)], Vorschlag). pools.json im Repo hat Vorrang; ohne sie wird
    ein einziger Pool automatisch vorgeschlagen, bei mehreren keiner."""
    found = pool_dirs(project)
    known = {d.resolve() for d in found}
    f = _ventil(project) / POOLS_JSON
    if f.is_file():
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
            entries = [e for e in data.get("pools", []) if isinstance(e, dict)]
        except (ValueError, AttributeError):
            entries = []
        choices: list[tuple[str, Path]] = []
        default = None
        for e in entries:
            d = (_ventil(project) / str(e.get("pool", ""))).resolve()
            if d not in known:
                continue
            wanted = e.get("projects") or []
            if wanted and project.name not in wanted:
                continue
            title = str(e.get("title") or "")
            choices.append((pool_label(project, d) + (f" – {title}" if title else ""), d))
            if e.get("default") and default is None:
                default = d
        if choices:
            return choices, default
    return [(pool_label(project, d), d) for d in found], (found[0] if len(found) == 1 else None)


def pool_scripts(paths: Paths, m: dict, project: Path) -> Path | None:
    """Ordner mit list_mask_objects.py: im eigenen Repo, sonst aus 4diac_training1."""
    candidates = [_ventil(project) / "scripts_central"]
    if "4diac_training1" in m.get("repos", {}):
        candidates.append(repos.repo_dir(paths, "4diac_training1") / "Ventilsteuerung" / "scripts_central")
    return next((c for c in candidates if (c / "list_mask_objects.py").is_file()), None)


def _vt_args(paths: Paths, m: dict, project: Path, pool: Path | str | None, rep: Reporter) -> list[str]:
    if pool == "":
        return []
    choices, default = pool_choices(project)
    if pool is None:
        if default is None:
            if choices:
                rep.info(f"Bedienoberfläche: {len(choices)} Pools im Repo, keiner zugeordnet – ohne "
                         "Bedienoberfläche (Pool im Dialog bzw. mit --pool wählen)")
            return []
        chosen = default
    else:
        chosen = Path(pool)
        if not chosen.is_absolute():
            chosen = _ventil(project) / "ISO-DesignerProjects" / chosen
        if chosen.resolve() not in {d.resolve() for d in pool_dirs(project)}:
            raise DocumentError(f"Pool {pool} gibt es in diesem Repo nicht (vorhanden: "
                                + ", ".join(pool_label(project, d) for d in pool_dirs(project)) + ")")
    scripts = pool_scripts(paths, m, project)
    if scripts is None:
        rep.warn("Bedienoberfläche nicht dokumentiert: list_mask_objects.py (scripts_central) fehlt")
        return []
    args = ["--vt-pool", str(chosen), "--pool-scripts", str(scripts)]
    if vt_render_exe(paths).is_file():
        args += ["--vt-render", str(vt_render_exe(paths))]
    else:
        rep.warn("vt-render fehlt – Bedienoberfläche nur als Tabellen, ohne Bilder der Masken")
    rep.info(f"Bedienoberfläche: {pool_label(project, chosen)}")
    return args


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


def document(rep: Reporter, paths: Paths | None = None, spec: str = "",
             pool: Path | str | None = None) -> bool:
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
    try:
        cmd += _vt_args(paths, m, project, pool, rep)
    except DocumentError as e:
        rep.error(str(e))
        return False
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
