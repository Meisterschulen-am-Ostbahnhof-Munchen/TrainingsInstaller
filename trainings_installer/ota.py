"""Firmware übers Netz aufspielen (OTA, KONZEPT.md 2.10) – wie der Knopf „Update“ der
Weboberfläche des Knotens (Firmware-Komponente file_server).

1. GET /deviceinfo/ – Chip, laufende Version, ab Build mit app.board auch das Board.
2. Prüfen, bevor etwas hochgeladen wird: chip.target passt zum Target (POST /update/ prüft
   den Chip selbst nicht), app.board = Target (falls gemeldet; ein falsches Board mit
   gleichem Chip lehnt sonst niemand ab), beim ESP32-P4 die Revision (_V3).
3. POST /upload/Application_<Target>.bin (roher Inhalt, Erfolg = HTTP 303), vorher Platz
   in /data prüfen (GET /space/?json).
4. POST /update/Application_<Target>.bin – das Gerät schreibt die freie OTA-Partition,
   setzt sie als Boot-Partition und startet neu.
5. Warten, bis /deviceinfo/ wieder antwortet, neue Version prüfen, .bin löschen
   (POST /delete/…).
Meldet das Gerät "ota": {"stream": true}, geht es ohne Zwischenablage in /data: POST /ota/
schreibt das Image beim Empfang direkt in die OTA-Partition (nötig, weil /data bei Geräten
mit vielen ELFs zu klein für das Image ist – Trainer20: 1,9 MB frei, Image 3,1 MB).
Nur Knoten im internen Netz (private/link-local Adressen, *.local) – wie die ELF-Verwaltung.
Bootloader und Partitionstabelle ändern sich so nicht; dafür bleibt USB (flash.py).
"""
from __future__ import annotations

import http.client
import ipaddress
import json
import socket
import time
from pathlib import Path
from urllib.parse import quote

from .flash import FlashError, check_revision, chip_for
from .paths import Paths
from .report import Reporter, log

DEFAULT_HOST = "logibus.local"
CHUNK = 64 * 1024
REBOOT_WAIT = 120   # Sekunden, bis das Gerät nach dem Update wieder antworten muss


def is_internal(addr: str) -> bool:
    try:
        ip = ipaddress.ip_address(addr.strip("[]"))
    except ValueError:
        return False
    return ip.is_private or ip.is_link_local or ip.is_loopback


def resolve(host: str) -> str:
    """Name/Adresse → IP. Nur interne Adressen; *.local über mDNS (Windows 10+)."""
    host = host.strip().rstrip("/").removeprefix("http://").rstrip("/")
    if not host:
        raise FlashError("Keine Adresse angegeben")
    try:
        infos = socket.getaddrinfo(host, 80, type=socket.SOCK_STREAM)
    except OSError as e:
        raise FlashError(f"{host} nicht gefunden ({e}) – Gerät eingeschaltet und im selben Netz? "
                         "Sonst die IP-Adresse eingeben") from e
    ips = [str(i[4][0]) for i in infos]
    v4 = [a for a in ips if ":" not in a]
    ip = (v4 or ips)[0]
    if not is_internal(ip):
        raise FlashError(f"{host} ({ip}) ist kein Gerät im internen Netz – abgelehnt")
    return f"[{ip}]" if ":" in ip else ip


def _http(ip: str, method: str, path: str, timeout: float, body: bytes | None = None
          ) -> tuple[int, bytes]:
    conn = http.client.HTTPConnection(ip, timeout=timeout)
    try:
        conn.request(method, path, body=body)
        resp = conn.getresponse()
        return resp.status, resp.read()
    finally:
        conn.close()


def device_info(ip: str, timeout: float = 8) -> dict:
    try:
        _http(ip, "GET", "/", 5)   # Aufwärmen: erster Request nach dem Booten geht oft verloren
    except OSError:
        pass
    try:
        status, body = _http(ip, "GET", "/deviceinfo/", timeout)
    except OSError as e:
        raise FlashError(f"Gerät {ip} antwortet nicht ({e})") from e
    if status == 404:
        raise FlashError(f"Gerät {ip}: Firmware zu alt für das Update übers Netz (kein /deviceinfo/) "
                         "– einmal per USB aufspielen")
    if status != 200:
        raise FlashError(f"Gerät {ip}: /deviceinfo/ antwortet mit HTTP {status}")
    try:
        info = json.loads(body.decode("utf-8"))
    except ValueError as e:
        raise FlashError(f"Gerät {ip}: /deviceinfo/ liefert kein JSON") from e
    if not isinstance(info, dict):
        raise FlashError(f"Gerät {ip}: /deviceinfo/ liefert kein JSON-Objekt")
    return info


def _section(info: dict, key: str) -> dict:
    v = info.get(key)
    return v if isinstance(v, dict) else {}


def board(info: dict) -> str | None:
    b = _section(info, "app").get("board")
    return b if isinstance(b, str) and b and b != "default" else None


def running_version(info: dict) -> str:
    return str(_section(info, "app").get("version", "?"))


def revision(info: dict) -> tuple[int, int] | None:
    r = str(_section(info, "chip").get("revision", ""))
    parts = r.split(".")
    if len(parts) == 2 and all(p.isdigit() for p in parts):
        return int(parts[0]), int(parts[1])
    return None


def check_device(target: str, info: dict) -> str | None:
    """Fehlertext, wenn das Image nicht auf dieses Gerät passt – sonst None."""
    chip = str(_section(info, "chip").get("target", ""))
    want = chip_for(target)
    if chip != want:
        return (f"Das Gerät ist ein {chip or '?'} – das Target {target} ist für {want}. "
                "Anderes Target wählen")
    b = board(info)
    if b and b != target:
        return f"Das Gerät meldet das Board {b} – dafür das Target {b} wählen, nicht {target}"
    return check_revision(target, chip, revision(info))


def is_current(info: dict, build: str) -> bool:
    return running_version(info).startswith(build)


def application(paths: Paths, target: str) -> tuple[Path, str]:
    from .firmware import MARKER
    f = paths.firmware / MARKER
    if not f.is_file():
        raise FlashError("Keine Firmware abgelegt – zuerst „Installieren / Reparieren“")
    data = json.loads(f.read_text(encoding="utf-8"))
    t = data["targets"].get(target)
    if not t or "application" not in t:
        raise FlashError(f"Target {target} gibt es in der Firmware {data.get('build', '?')} nicht")
    p = paths.firmware / target / t["application"]["file"]
    if not p.is_file():
        raise FlashError(f"{p} fehlt – „Installieren / Reparieren“ ausführen")
    return p, str(data.get("build", "?"))


def free_space(ip: str) -> int | None:
    try:
        status, body = _http(ip, "GET", "/space/?json", 10)
        d = json.loads(body.decode("utf-8")) if status == 200 else None
        return int(d["total"]) - int(d["used"]) if isinstance(d, dict) else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def streams(info: dict) -> bool:
    """Gerät kann POST /ota/ (direkt in die OTA-Partition, ohne /data)."""
    return _section(info, "ota").get("stream") is True


def _post_file(ip: str, path: str, image: Path, rep: Reporter, timeout: float
               ) -> tuple[int, str]:
    """POST mit rohem Inhalt, Fortschritt in die Aktivitätsanzeige."""
    data = image.read_bytes()
    conn = http.client.HTTPConnection(ip, timeout=timeout)
    try:
        conn.putrequest("POST", path)
        conn.putheader("Content-Length", str(len(data)))
        conn.putheader("Content-Type", "application/octet-stream")
        conn.endheaders()
        try:
            for i in range(0, len(data), CHUNK):
                conn.send(data[i:i + CHUNK])
                rep.progress(min(i + CHUNK, len(data)), len(data), image.name)
        except OSError as e:
            # Bricht das Gerät mitten im Senden ab, hat es abgelehnt (z. B. /ota/ mit falschem
            # ?board= → 409, getestet am P4 b-276) – kein Neustart nach Erfolg. Die Antwort mit
            # der Begründung kommt unter Windows meist nicht mehr an.
            try:
                resp = conn.getresponse()
                reason = f"HTTP {resp.status} {resp.read().decode('utf-8', 'replace').strip()[:200]}"
            except (OSError, http.client.HTTPException):
                reason = str(e)
            raise FlashError(f"Gerät hat die Übertragung abgebrochen ({reason}) – vermutlich abgelehnt, "
                             "die bisherige Firmware läuft weiter") from e
        resp = conn.getresponse()
        return resp.status, resp.read().decode("utf-8", "replace").strip()
    finally:
        conn.close()


def upload(ip: str, image: Path, rep: Reporter) -> None:
    """POST /upload/<name> nach /data (Erfolg = HTTP 303)."""
    try:
        status, body = _post_file(ip, "/upload/" + quote(image.name), image, rep, 60)
    except (OSError, http.client.HTTPException) as e:
        raise FlashError(f"Hochladen abgebrochen: {e}") from e
    if status not in (200, 303):
        raise FlashError(f"Hochladen fehlgeschlagen: HTTP {status} {body[:200]}")


def stream_update(ip: str, image: Path, target: str, rep: Reporter) -> str:
    """POST /ota/?board=<Target>: Image direkt in die OTA-Partition, danach Neustart.
    Die Firmware prüft vor dem ersten Schreiben Größe (413), Image-Magic/Chip (400) und das
    Board aus ?board (409) – im Image selbst steht kein Board-Name. Fehler: esp_ota_abort,
    4xx/5xx mit Klartext, die laufende Firmware bleibt."""
    try:
        status, body = _post_file(ip, "/ota/?board=" + quote(target), image, rep, 180)
    except (OSError, http.client.HTTPException) as e:
        # Neustart, bevor die Antwort ganz da ist – am Neustart erkennen
        log.info("Antwort auf /ota/ unvollständig: %s", e)
        return ""
    if status == 200:
        return body
    raise FlashError(f"Update vom Gerät abgelehnt (HTTP {status}): {body[:200]} – "
                     "die bisherige Firmware läuft weiter")


def delete(ip: str, name: str) -> bool:
    try:
        status, _ = _http(ip, "POST", "/delete/" + quote(name), 15)
    except OSError:
        return False
    return status in (303, 404)


def trigger_update(ip: str, name: str) -> str:
    """POST /update/<name>. Das Gerät antwortet „OTA Update done, Rebooting...“."""
    try:
        status, body = _http(ip, "POST", "/update/" + quote(name), 180)
    except (OSError, http.client.HTTPException) as e:
        # Startet das Gerät schon neu, bevor die Antwort ganz da ist: am Neustart erkennen
        log.info("Antwort auf /update/ unvollständig: %s", e)
        return ""
    text = body.decode("utf-8", "replace").strip()
    if "OTA Update done" in text:
        return text
    raise FlashError(f"Update abgelehnt: HTTP {status} {text[:200]}")


def wait_for_reboot(ip: str, old_partition: str, rep: Reporter) -> dict:
    deadline = time.monotonic() + REBOOT_WAIT
    time.sleep(5)
    while time.monotonic() < deadline:
        try:
            info = device_info(ip, timeout=5)
            if str(_section(info, "app").get("partition", "")) != old_partition or not old_partition:
                return info
        except FlashError:
            pass
        rep.info("Warte auf den Neustart des Geräts …")
        time.sleep(5)
    raise FlashError(f"Das Gerät meldet sich nach {REBOOT_WAIT} s nicht mit der neuen Firmware zurück "
                     "– Stromversorgung/Netz prüfen; die alte Firmware startet weiter")


def probe(host: str) -> tuple[str, dict]:
    """Für den Dialog: (IP, deviceinfo)."""
    ip = resolve(host)
    return ip, device_info(ip)


def ota(rep: Reporter, paths: Paths, target: str, host: str = DEFAULT_HOST,
        force: bool = False) -> bool:
    rep.step(f"Firmware übers Netz aufspielen: {target}")
    try:
        image, build = application(paths, target)
        ip = resolve(host)
        info = device_info(ip)
        chip = _section(info, "chip")
        rep.info(f"Gerät {host} ({ip}): {chip.get('model', '?')} Rev. {chip.get('revision', '?')}, "
                 f"Board {board(info) or 'nicht gemeldet'}, Firmware {running_version(info)}")
        problem = check_device(target, info)
        if problem:
            raise FlashError(problem)
        if not board(info):
            rep.warn("Das Gerät meldet sein Board nicht (Firmware vor app.board) – geprüft ist nur der "
                     f"Chip. Bitte sicher sein, dass es ein {target} ist")
        if is_current(info, build) and not force:
            rep.skip(f"Firmware {build} läuft schon auf {host}")
            return True
        size = image.stat().st_size
        old = str(_section(info, "app").get("partition", ""))
        if streams(info):
            max_size = _section(info, "ota").get("max_size")
            if isinstance(max_size, int) and 0 < max_size < size:
                raise FlashError(f"Image zu groß für die OTA-Partition ({size // 1024} kB, "
                                 f"Platz {max_size // 1024} kB) – per USB aufspielen")
            rep.info(f"Schreibe {image.name} ({size // 1024} kB) direkt in die OTA-Partition …")
            answer = stream_update(ip, image, target, rep)
        else:
            free = free_space(ip)
            if free is not None and free < size:
                raise FlashError(
                    f"Zu wenig Platz in /data auf dem Gerät ({free // 1024} kB frei, {size // 1024} kB "
                    "nötig). Diese Firmware kann das Update nur über /data – einmal per USB aufspielen "
                    "(danach geht es übers Netz ohne Zwischenablage, sobald die Firmware das kann)")
            rep.info(f"Lade {image.name} ({size // 1024} kB) auf das Gerät …")
            upload(ip, image, rep)
            rep.info("Schreibe die Firmware in die OTA-Partition und starte neu …")
            try:
                answer = trigger_update(ip, image.name)
            except FlashError:
                delete(ip, image.name)   # abgelehnt: .bin nicht in /data liegen lassen
                raise
        if answer:
            rep.info(answer)
        after = wait_for_reboot(ip, old, rep)
        if not streams(info) and not delete(ip, image.name):
            rep.warn(f"{image.name} konnte auf dem Gerät nicht gelöscht werden – belegt Platz in /data")
        now = running_version(after)
        if not now.startswith(build):
            raise FlashError(f"Nach dem Neustart läuft {now}, erwartet {build}")
    except FlashError as e:
        rep.error(f"Firmware übers Netz: {e}")
        return False
    rep.done(f"Firmware {build} ({target}) läuft auf {host}")
    return True
