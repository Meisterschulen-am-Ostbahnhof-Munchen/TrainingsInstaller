"""manifest.json laden und prüfen (KONZEPT.md 3.2)."""
from __future__ import annotations

import json
import re
from pathlib import Path
from urllib.parse import unquote, urlparse

SHA_RE = re.compile(r"^[0-9a-f]{64}$")
TOOLS = ("git", "python", "fordiac_ide", "fordiac_autoimport")
RESERVED_DIRS = {"prj", "tools", "firmware", "downloads", "logs", "installer", "dokumentation"}


class ManifestError(Exception):
    pass


def url_filename(url: str) -> str:
    return unquote(Path(urlparse(url).path).name)


def load(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise ManifestError(f"{path} nicht lesbar: {e}") from e
    problems = validate(data)
    if problems:
        raise ManifestError("manifest.json ungültig:\n  " + "\n  ".join(problems))
    return data


def validate(m: dict) -> list[str]:
    p: list[str] = []
    for key in TOOLS + ("firmware",):
        e = m.get(key)
        if not isinstance(e, dict):
            p.append(f"'{key}' fehlt")
            continue
        for f in ("url", "sha256"):
            if not isinstance(e.get(f), str) or not e[f]:
                p.append(f"'{key}.{f}' fehlt")
        if isinstance(e.get("sha256"), str) and not SHA_RE.match(e["sha256"]):
            p.append(f"'{key}.sha256' ist keine SHA256 (64 Hex-Zeichen, klein)")
        if isinstance(e.get("url"), str) and not e["url"].startswith("https://"):
            p.append(f"'{key}.url' muss https:// sein")
        if key in TOOLS and not e.get("version"):
            p.append(f"'{key}.version' fehlt")
    if "esptool" in m:   # optional (Firmware aufspielen, KONZEPT.md 2.10)
        p += _validate_esptool(m["esptool"])
    if "putty" in m:   # optional (Terminal für COM-Port und SSH, KONZEPT.md 2.13)
        p += _validate_putty(m["putty"])
    if "task_cards" in m:   # fehlt = in Ordnung; vorhanden (auch null) = vollständig
        p += _validate_cards(m["task_cards"])
    if "document_project" in m:
        p += _validate_document(m["document_project"], (m.get("python") or {}).get("version", ""))
    if "pool_maker" in m:   # optional (ISOBUS Object Pools, KONZEPT.md 2.14)
        p += _validate_pool_maker(m["pool_maker"], (m.get("python") or {}).get("version", ""))
        p += _package_conflicts(m)
    repos = m.get("repos")
    if not isinstance(repos, dict) or not repos:
        p.append("'repos' fehlt oder ist leer")
        return p
    templates = 0
    for name, r in repos.items():
        if not re.match(r"^[A-Za-z0-9_.-]+$", name):
            p.append(f"Repo-Name ungültig: {name!r}")
        for f in ("url", "ref", "workspace", "shortcut"):
            if not isinstance(r.get(f), str) or not r[f]:
                p.append(f"'repos.{name}.{f}' fehlt")
        if r.get("template_for_new_projects"):
            templates += 1
        for t in r.get("tool_shortcuts", []):
            for f in ("name", "script", "workdir"):
                if not t.get(f):
                    p.append(f"'repos.{name}.tool_shortcuts[].{f}' fehlt")
    if templates != 1:
        p.append(f"genau ein Repo braucht 'template_for_new_projects' (gefunden: {templates})")
    if "4diac_training1" not in repos:
        p.append("'repos.4diac_training1' fehlt (Bezug für die Firmware)")
    return p


def _validate_esptool(e) -> list[str]:
    if not isinstance(e, dict):
        return ["'esptool' muss ein Objekt sein"]
    p = [f"'esptool.{f}' fehlt" for f in ("version", "url", "sha256")
         if not isinstance(e.get(f), str) or not e[f]]
    if isinstance(e.get("sha256"), str) and not SHA_RE.match(e["sha256"]):
        p.append("'esptool.sha256' ist keine SHA256 (64 Hex-Zeichen, klein)")
    url = e.get("url")
    if isinstance(url, str) and not (url.startswith("https://github.com/espressif/esptool/releases/download/")
                                     and url.endswith("-windows-amd64.zip")):
        p.append("'esptool.url' muss das Windows-Release von espressif/esptool sein")
    return p


PUTTY_BASE = "https://the.earth.li/~sgtatham/putty/"


def putty_url(version: str) -> str:
    """Offizielle 64-Bit-putty.exe ohne Installation (fester Versionsordner, nicht latest)."""
    return f"{PUTTY_BASE}{version}/w64/putty.exe"


def _validate_putty(e) -> list[str]:
    if not isinstance(e, dict):
        return ["'putty' muss ein Objekt sein"]
    p = [f"'putty.{f}' fehlt" for f in ("version", "url", "sha256")
         if not isinstance(e.get(f), str) or not e[f]]
    if isinstance(e.get("sha256"), str) and not SHA_RE.match(e["sha256"]):
        p.append("'putty.sha256' ist keine SHA256 (64 Hex-Zeichen, klein)")
    if isinstance(e.get("version"), str) and isinstance(e.get("url"), str) \
            and e["url"] != putty_url(e["version"]):
        p.append(f"'putty.url' muss {putty_url(e['version'])} sein")
    return p


def _validate_cards(c) -> list[str]:
    """task_cards ist optional; wenn vorhanden, vollständig (KONZEPT.md 2.8)."""
    if not isinstance(c, dict):
        return ["'task_cards' muss ein Objekt sein"]
    p = [f"'task_cards.{f}' fehlt" for f in ("version", "target", "shortcut")
         if not isinstance(c.get(f), str) or not c[f]]
    if isinstance(c.get("target"), str) and not re.match(r"^[A-Za-z0-9_-]+$", c["target"]):
        p.append("'task_cards.target' muss ein einfacher Ordnername sein")
    elif isinstance(c.get("target"), str) and c["target"].lower() in RESERVED_DIRS:
        # der Ordner wird bei --uninstall gelöscht – nie einen, den der Installer anders nutzt
        p.append(f"'task_cards.target' darf nicht {c['target']!r} sein (Ordner des Installers)")
    files = c.get("files")
    if not isinstance(files, list) or not files:
        return p + ["'task_cards.files' fehlt oder ist leer"]
    names = set()
    for i, e in enumerate(files):
        url, sha = (e.get("url"), e.get("sha256")) if isinstance(e, dict) else (None, None)
        if not isinstance(url, str) or not url.startswith("https://"):
            p.append(f"'task_cards.files[{i}].url' fehlt oder ist nicht https://")
            continue
        if not isinstance(sha, str) or not SHA_RE.match(sha):
            p.append(f"'task_cards.files[{i}].sha256' ist keine SHA256")
        name = url_filename(url)
        if name in names or not re.match(r"^[A-Za-z0-9_.-]+$", name):
            p.append(f"'task_cards.files[{i}]': Dateiname {name!r} doppelt oder ungültig")
        names.add(name)
    archives = c.get("archives", [])
    if not isinstance(archives, list):
        return p + ["'task_cards.archives' muss eine Liste sein"]
    folders = set()
    for i, a in enumerate(archives):
        a = a if isinstance(a, dict) else {}
        url, sha, folder = a.get("url"), a.get("sha256"), a.get("folder")
        if not isinstance(url, str) or not url.startswith("https://") or not url.endswith(".zip"):
            p.append(f"'task_cards.archives[{i}].url' fehlt oder ist kein https://…zip")
        if not isinstance(sha, str) or not SHA_RE.match(sha):
            p.append(f"'task_cards.archives[{i}].sha256' ist keine SHA256")
        if not isinstance(folder, str) or not re.match(r"^[A-Za-z0-9_-]+$", folder) or folder in folders:
            p.append(f"'task_cards.archives[{i}].folder' fehlt, doppelt oder ist kein einfacher Ordnername")
        else:
            folders.add(folder)
    return p


def wheel_fits(filename: str, python_version: str) -> bool:
    """Passt die Wheel-Datei zu CPython <python_version> unter Windows x64?"""
    parts = filename[:-4].split("-") if filename.endswith(".whl") else []
    if len(parts) not in (5, 6):
        return False
    py, abi, plat = parts[-3:]
    mm = python_version.split(".")[:2] if isinstance(python_version, str) else []
    if len(mm) != 2 or not all(x.isdigit() for x in mm):
        return False   # Version fehlt oder ist ungültig – das meldet validate() selbst
    cp = "cp" + "".join(mm)
    # abi3 läuft auf der genannten und jeder neueren Python-Version (cp310-abi3 → auch 3.15)
    older = [t for t in py.split(".") if re.match(r"^cp3\d+$", t) and "abi3" in abi.split(".")
             and int(t[3:]) <= int(mm[1])]
    return ((older or any(t in ("py3", cp) for t in py.split(".")))
            and any(t in ("none", "abi3", cp) for t in abi.split("."))
            and any(t in ("any", "win_amd64") for t in plat.split(".")))


def _validate_packages(key: str, pk, python_version: str) -> list[str]:
    if not isinstance(pk, list) or not pk:
        return [f"'{key}.packages' fehlt oder ist leer"]
    p = []
    for i, e in enumerate(pk):
        url, sha = (e.get("url"), e.get("sha256")) if isinstance(e, dict) else (None, None)
        if not isinstance(url, str) or not url.startswith("https://files.pythonhosted.org/"):
            p.append(f"'{key}.packages[{i}].url' muss von files.pythonhosted.org sein")
            continue
        if not isinstance(sha, str) or not SHA_RE.match(sha):
            p.append(f"'{key}.packages[{i}].sha256' ist keine SHA256")
        if not wheel_fits(url_filename(url), python_version):
            p.append(f"'{key}.packages[{i}]': {url_filename(url)} passt nicht zu "
                     f"Python {python_version} (Windows x64)")
    return p


def _validate_pool_maker(e, python_version: str) -> list[str]:
    if not isinstance(e, dict):
        return ["'pool_maker' muss ein Objekt sein"]
    p = []
    if not isinstance(e.get("url"), str) or not re.match(r"^https://\S+\.git$", e["url"]):
        p.append("'pool_maker.url' fehlt oder ist keine https://…git-URL")
    if not isinstance(e.get("ref"), str) or not e["ref"]:
        p.append("'pool_maker.ref' fehlt")
    return p + _validate_packages("pool_maker", e.get("packages"), python_version)


def _package_conflicts(m: dict) -> list[str]:
    """Beide Paketlisten landen im selben Python: ein Paket darf nicht in zwei Fassungen vorkommen."""
    seen: dict[str, str] = {}
    p = []
    for key in ("document_project", "pool_maker"):
        section = m.get(key)
        packages = section.get("packages") if isinstance(section, dict) else None
        for e in packages if isinstance(packages, list) else []:
            if not isinstance(e, dict) or not isinstance(e.get("url"), str):
                continue
            file = url_filename(e["url"])
            name = re.sub(r"[-_.]+", "-", file.split("-")[0]).lower()   # wie pip (PEP 503), 2.14
            if seen.setdefault(name, file) != file:
                p.append(f"Paket {name} in zwei Fassungen: {seen[name]} und {file}")
    return p


def _validate_document(d, python_version: str) -> list[str]:
    """document_project ist optional; wenn vorhanden, vollständig (KONZEPT.md 2.9)."""
    if not isinstance(d, dict):
        return ["'document_project' muss ein Objekt sein"]
    p = []
    for key, e in (("document_project", d), ("document_project.svg_tool", d.get("svg_tool"))):
        if not isinstance(e, dict):
            p.append(f"'{key}' fehlt")
            continue
        if not isinstance(e.get("url"), str) or not re.match(r"^https://\S+\.git$", e["url"]):
            p.append(f"'{key}.url' fehlt oder ist keine https://…git-URL")
        if not isinstance(e.get("ref"), str) or not e["ref"]:
            p.append(f"'{key}.ref' fehlt")
    pk = d.get("packages")
    p += _validate_packages("document_project", pk, python_version)
    if not isinstance(pk, list) or not pk:
        return p
    for key in VT_RENDER_KEYS:   # optional: Bilder der Bedienoberfläche
        if key not in d:
            continue
        v = d[key]
        if not isinstance(v, dict):
            p.append(f"'document_project.{key}' muss ein Objekt sein")
            continue
        p += [f"'document_project.{key}.{f}' fehlt" for f in ("version", "url", "sha256")
              if not isinstance(v.get(f), str) or not v[f]]
        if isinstance(v.get("sha256"), str) and not SHA_RE.match(v["sha256"]):
            p.append(f"'document_project.{key}.sha256' ist keine SHA256")
        url = v.get("url")
        if isinstance(url, str) and not vt_render_url_ok(url):
            p.append(f"'document_project.{key}.url' muss vt-render-<Version>-Windows.exe aus einem "
                     "Release von Open-Agriculture/AgIsoVirtualTerminal sein (oder vt-render-v… aus dem Fork)")
    return p


# Installer bis 0.1.10 prüfen beim Selbst-Update das NEUE Manifest mit ihrer alten Regel:
# 'vt_render' muss dort das Fork-ZIP sein. Ab 0.1.12 gilt 'vt_render_exe' (offizielles
# Release), 'vt_render' bleibt nur für diese Prüfung stehen (KONZEPT.md 2.9).
VT_RENDER_KEYS = ("vt_render_exe", "vt_render")


def vt_render_entry(d: dict) -> dict | None:
    """Der vt-render-Eintrag, den dieser Installer benutzt: vt_render_exe vor vt_render."""
    for key in VT_RENDER_KEYS:
        if d.get(key):
            return d[key]
    return None


VT_RENDER_UPSTREAM = "https://github.com/Open-Agriculture/AgIsoVirtualTerminal/releases/download/"
VT_RENDER_FORK = ("https://github.com/Meisterschulen-am-Ostbahnhof-Munchen/AgIsoVirtualTerminal"
                  "/releases/download/vt-render-v")


def vt_render_url_ok(url: str) -> bool:
    """Offizielles Release (…/download/<Version>/vt-render-<Version>-Windows.exe, ab 1.8.0)
    oder das frühere Fork-Release (…/vt-render-v…-windows-x64.zip)."""
    if url.startswith(VT_RENDER_UPSTREAM):
        parts = url[len(VT_RENDER_UPSTREAM):].split("/")
        return len(parts) == 2 and parts[1] == f"vt-render-{parts[0]}-Windows.exe"
    return url.startswith(VT_RENDER_FORK) and url.endswith("-windows-x64.zip")


def check_firmware_sync(m: dict, firmware_json: dict) -> list[str]:
    """Synchron-Prüfung (KONZEPT.md 2.7): Firmware und alle Repos auf demselben Tag."""
    p: list[str] = []
    t1 = m["repos"]["4diac_training1"]["ref"]
    if firmware_json.get("training1") != t1:
        p.append(f"firmware.json gehört zu {firmware_json.get('training1')!r}, "
                 f"4diac_training1 steht im Manifest auf {t1!r}")
    for name, r in m["repos"].items():
        if r["ref"] != t1:
            p.append(f"{name} steht auf {r['ref']!r}, nicht auf dem training1-Tag {t1!r}")
    if not isinstance(firmware_json.get("targets"), dict) or not firmware_json["targets"]:
        p.append("firmware.json enthält keine Targets")
    return p
