"""Firmware per USB aufspielen (KONZEPT.md 2.10) – wie flash.sh aus dem Firmware-Build.

- esptool.exe (offizielles Windows-Release von Espressif, im Manifest mit SHA256
  festgenagelt) wird erst beim ersten Aufspielen geladen – wer nie flasht, lädt nichts.
- Chip aus dem Target-Namen: ESP32P4_* → esp32p4, ESP32S31_* → esp32s31, sonst esp32s3.
- Immer merged-flash_<Target>.bin an 0x0 (enthält Bootloader, Partitionstabelle, App).
- Vorher mit dem Gerät sprechen (Chip-Typ und Revision). ESP32-P4: Target *_V3 nur ab
  Revision v3, das Target ohne _V3 nur darunter – sonst startet der Bootloader nicht.
- COM-Port aus der Registry (HARDWARE\\DEVICEMAP\\SERIALCOMM, lesbar ohne Admin).
Danach Updates übers Netz (OTA, Application_<Target>.bin) über die Weboberfläche des Knotens.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import zipfile
from dataclasses import dataclass
from pathlib import Path

from . import tools
from .paths import Paths
from .report import Reporter, log

BAUD = 921600
EXE_IN_ZIP = "esptool.exe"
CREATE_NO_WINDOW = 0x08000000
REVISION_RE = re.compile(r"\(revision v(\d+)\.(\d+)\)")
CHIP_RE = re.compile(r"(?:Chip type:\s*|Chip is |Connected to )(ESP32[-\w]*)")
BYTES_RE = re.compile(r"(\d+)/(\d+) bytes")
PERCENT_RE = re.compile(r"(\d+(?:\.\d+)?) ?%")


class FlashError(Exception):
    pass


@dataclass(frozen=True)
class Port:
    name: str      # COM5
    device: str    # \Device\USBSER000 (mit Hersteller-Treiber z. B. \Device\Serial2)
    usb: str = ""  # Gerätename aus Enum\USB, z. B. „USB-Enhanced-SERIAL CH343 (COM10)“

    @property
    def kind(self) -> str:
        d = self.device.lower()
        if self.usb or "usbser" in d:
            return "USB"
        if "silab" in d or "ch34" in d or "ch91" in d or "ftdi" in d or "vcp" in d or "prolific" in d:
            return "USB-UART-Brücke"
        return ""

    def label(self) -> str:
        desc = re.sub(r"\s*\(COM\d+\)$", "", self.usb) or self.kind
        return f"{self.name} ({desc})" if desc else self.name


def chip_for(target: str) -> str:
    if target.startswith("ESP32P4_"):
        return "esp32p4"
    if target.startswith("ESP32S31_"):
        return "esp32s31"
    return "esp32s3"


def check_revision(target: str, chip: str, revision: tuple[int, int] | None) -> str | None:
    """Fehlertext, wenn das Target nicht zur Chip-Revision passt (nur ESP32-P4)."""
    if chip != "esp32p4":
        return None
    if revision is None:
        return "Chip-Revision des ESP32-P4 nicht lesbar – ohne sie ist das passende Target unklar"
    v3 = target.endswith("_V3")
    if v3 and revision[0] < 3:
        return (f"Das Gerät ist ein ESP32-P4 Revision v{revision[0]}.{revision[1]} – dafür das "
                f"Target {target.removesuffix('_V3')} wählen (ohne _V3)")
    if not v3 and revision[0] >= 3:
        return (f"Das Gerät ist ein ESP32-P4 Revision v{revision[0]}.{revision[1]} – dafür das "
                f"Target {target}_V3 wählen")
    return None


def _usb_names() -> dict[str, str]:
    """COMx → Gerätename aller USB-Geräte mit seriellem Port (Enum\\USB, ohne Admin lesbar).
    Enthält auch abgesteckte Geräte – daher nur zusammen mit SERIALCOMM verwenden."""
    import winreg
    out: dict[str, str] = {}
    try:
        root = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Enum\USB")
    except OSError:
        return out
    with root:
        for dev in _subkeys(root):
            try:
                with winreg.OpenKey(root, dev) as d:
                    for inst in _subkeys(d):
                        try:
                            with winreg.OpenKey(d, inst + r"\Device Parameters") as pk:
                                port = str(winreg.QueryValueEx(pk, "PortName")[0])
                        except OSError:
                            continue
                        try:
                            with winreg.OpenKey(d, inst) as ik:
                                name = str(winreg.QueryValueEx(ik, "FriendlyName")[0])
                        except OSError:
                            name = dev
                        out[port] = name
            except OSError:
                continue
    return out


def _subkeys(key) -> list[str]:
    import winreg
    out, i = [], 0
    while True:
        try:
            out.append(winreg.EnumKey(key, i))
        except OSError:
            return out
        i += 1


def ports() -> list[Port]:
    """Serielle Schnittstellen laut Registry (ohne Bluetooth), USB-Geräte mit Namen."""
    if sys.platform != "win32":
        return []
    import winreg
    usb = _usb_names()
    out = []
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DEVICEMAP\SERIALCOMM") as k:
            i = 0
            while True:
                try:
                    device, name, _ = winreg.EnumValue(k, i)
                except OSError:
                    break
                i += 1
                if "bthmodem" not in device.lower():
                    out.append(Port(str(name), device, usb.get(str(name), "")))
    except OSError:
        return []
    return sorted(out, key=lambda p: (len(p.name), p.name))


def pick_port(found: list[Port], wanted: str | None) -> str:
    if wanted:
        return wanted
    if not found:
        raise FlashError("Kein Gerät gefunden – Gerät per USB anstecken (Datenkabel, kein reines "
                         "Ladekabel) und nochmal versuchen")
    usb = [p for p in found if p.kind] or found
    if len(usb) == 1:
        return usb[0].name
    raise FlashError("Mehrere Schnittstellen gefunden (" + ", ".join(p.label() for p in found)
                     + ") – bitte eine auswählen bzw. mit --port angeben")


# ------------------------------------------------------------------- Firmware-Liste

def targets(paths: Paths) -> list[str]:
    """Targets der abgelegten Firmware (C:\\ms\\sl\\firmware\\firmware.json)."""
    from .firmware import MARKER
    f = paths.firmware / MARKER
    if not f.is_file():
        return []
    data = json.loads(f.read_text(encoding="utf-8"))
    return sorted(t for t, e in data["targets"].items() if "merged_flash" in e)


def image(paths: Paths, target: str) -> tuple[Path, str]:
    from .firmware import MARKER
    f = paths.firmware / MARKER
    if not f.is_file():
        raise FlashError("Keine Firmware abgelegt – zuerst „Installieren / Reparieren“")
    data = json.loads(f.read_text(encoding="utf-8"))
    t = data["targets"].get(target)
    if not t or "merged_flash" not in t:
        raise FlashError(f"Target {target} gibt es in der Firmware {data.get('build', '?')} nicht")
    p = paths.firmware / target / t["merged_flash"]["file"]
    if not p.is_file():
        raise FlashError(f"{p} fehlt – „Installieren / Reparieren“ ausführen")
    return p, str(data.get("build", "?"))


# ------------------------------------------------------------------------ esptool

def exe(paths: Paths) -> Path:
    return paths.tools / "esptool" / EXE_IN_ZIP


def ensure_esptool(paths: Paths, m: dict, rep: Reporter) -> Path:
    e = m.get("esptool")
    if not e:
        raise FlashError("Im Manifest fehlt 'esptool'")
    folder = paths.tools / "esptool"
    if tools.installed_version(folder) == e["version"] and exe(paths).is_file():
        return exe(paths)
    archive = tools._download(paths, e, rep)
    neu = paths.tools / "esptool.neu"
    tools._rmtree(neu)
    neu.mkdir(parents=True)
    with zipfile.ZipFile(archive) as z:
        member = next((i for i in z.infolist() if i.filename.rsplit("/", 1)[-1] == EXE_IN_ZIP), None)
        if member is None:
            raise FlashError(f"{archive.name} enthält kein {EXE_IN_ZIP}")
        (neu / EXE_IN_ZIP).write_bytes(z.read(member))
    (neu / tools.VERSION_FILE).write_text(e["version"], encoding="ascii")
    tools._swap(neu, folder)
    rep.done(f"esptool {e['version']} installiert")
    return exe(paths)


def _run(cmd: list[str], rep: Reporter, label: str = "", size: int = 0) -> tuple[int, str]:
    """esptool ausführen, Ausgabe ins Log; Fortschritt (\\r-Zeilen) in die Aktivitätsanzeige."""
    log.info("Starte: %s", " ".join(cmd))
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            stdin=subprocess.DEVNULL, creationflags=CREATE_NO_WINDOW)
    out, buf, last = [], b"", ""
    assert proc.stdout
    with proc.stdout:
        while chunk := proc.stdout.read1(4096):
            buf += chunk
            *lines, buf = re.split(rb"[\r\n]", buf)
            for raw in lines:
                line = raw.decode("utf-8", "replace").strip()
                if not line:
                    continue
                out.append(line)
                m = BYTES_RE.search(line)
                pct = PERCENT_RE.search(line)
                if line.startswith("Writing at") and (m or pct):
                    if m:
                        rep.progress(int(m.group(1)), int(m.group(2)), label)
                    elif size:
                        rep.progress(int(float(pct.group(1)) * size / 100), size, label)
                    continue
                if line != last:
                    rep.info(line)
                    last = line
    if buf.strip():
        out.append(buf.decode("utf-8", "replace").strip())
        rep.info(out[-1])
    return proc.wait(), "\n".join(out)


def probe(esptool: Path, chip: str, port: str, rep: Reporter) -> tuple[str, tuple[int, int] | None]:
    """Mit dem Gerät sprechen: (Chip-Typ, Revision). Wie flash.sh: chip-id."""
    code, text = _run([str(esptool), "--chip", chip, "-p", port, "chip-id"], rep)
    if code != 0:
        hint = ""
        if "Wrong --chip" in text or "not " + chip.upper().replace("ESP32", "ESP32-") in text:
            hint = " – das Gerät ist ein anderer Chip, anderes Target wählen"
        elif "could not open port" in text.lower() or "PermissionError" in text:
            hint = " – Port belegt? Serieller Monitor/andere Programme schließen"
        else:
            hint = (" – Gerät nicht erreichbar. Notfalls BOOT-Taste gedrückt halten, kurz RESET "
                    "drücken, BOOT loslassen und nochmal versuchen")
        raise FlashError(f"esptool chip-id auf {port} fehlgeschlagen (Exit {code}){hint}")
    chip_m = CHIP_RE.search(text)
    rev_m = REVISION_RE.search(text)
    return (chip_m.group(1) if chip_m else "?",
            (int(rev_m.group(1)), int(rev_m.group(2))) if rev_m else None)


def flash(rep: Reporter, paths: Paths, target: str, port: str | None = None,
          m: dict | None = None) -> bool:
    from . import core
    m = m or core.load_manifest()
    rep.step(f"Firmware aufspielen: {target}")
    try:
        img, build = image(paths, target)
        chip = chip_for(target)
        port = pick_port(ports(), port)
        esptool = ensure_esptool(paths, m, rep)
        rep.info(f"Gerät an {port}, Chip {chip}, Firmware {build}")
        found, revision = probe(esptool, chip, port, rep)
        problem = check_revision(target, chip, revision)
        if problem:
            raise FlashError(problem)
        rep.info(f"Gerät: {found}" + (f" Revision v{revision[0]}.{revision[1]}" if revision else ""))
        code, _ = _run([str(esptool), "--chip", chip, "-b", str(BAUD), "-p", port,
                        "write-flash", "0x0", str(img)], rep, img.name, img.stat().st_size)
        if code != 0:
            raise FlashError(f"esptool write-flash fehlgeschlagen (Exit {code}) – Details oben im Log")
    except (FlashError, OSError, zipfile.BadZipFile) as e:
        rep.error(f"Firmware aufspielen: {e}")
        return False
    except Exception as e:   # noqa: BLE001 – z. B. DownloadError
        rep.error(f"Firmware aufspielen: {e}")
        return False
    rep.done(f"Firmware {build} ({target}) auf {port} aufgespielt – das Gerät startet neu")
    return True
