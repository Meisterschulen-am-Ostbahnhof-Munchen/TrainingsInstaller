"""Konsole / headless (KONZEPT.md 3.1, 5)."""
from __future__ import annotations

import argparse
import sys

from . import core
from .paths import Paths
from .report import Reporter, setup_logging

COMING: tuple[str, ...] = ()


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="install.cmd",
                                description="4diac Trainings-Installer (C:\\ms\\sl)")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--headless", action="store_true",
                   help="installieren bzw. nachinstallieren, ohne Fenster")
    g.add_argument("--check", action="store_true", help="nur prüfen, nichts verändern")
    g.add_argument("--update", nargs="?", const="*", metavar="REPO",
                   help="Trainings aktualisieren (alle oder nur REPO); geänderte .SUB werden gesichert")
    g.add_argument("--new-project", nargs="?", const="", metavar="NAME",
                   help="neues eigenes Projekt als Kopie der leeren Vorlage (ohne NAME: wird abgefragt)")
    p.add_argument("--pool", metavar="POOL",
                   help="mit --document: ISO-Designer-Pool, z. B. Workspace_Joystick/DefaultPool, "
                        "oder „keiner“ (sonst: pools.json bzw. einziger Pool des Repos)")
    g.add_argument("--document", nargs="?", const="", metavar="PROJEKT",
                   help=r"PDF-Dokumentation eines Projekts nach C:\ms\sl\dokumentation "
                        "(Ordner, Repo/Projekt oder Projektname; ohne Angabe: Liste der Projekte)")
    g.add_argument("--flash", nargs="?", const="", metavar="TARGET",
                   help="Firmware per USB aufspielen (ohne TARGET: Targets und Ports auflisten)")
    p.add_argument("--port", metavar="COMx", help="mit --flash: serielle Schnittstelle (sonst automatisch)")
    g.add_argument("--ota", nargs="?", const="", metavar="TARGET",
                   help="Firmware übers Netz aufspielen (ohne TARGET: Board vom Gerät, falls gemeldet)")
    p.add_argument("--host", metavar="ADRESSE", help="mit --ota: Gerät (Vorgabe logibus.local)")
    g.add_argument("--cleanup", action="store_true", help="alte Downloads und Logs älter als 90 Tage löschen (Sicherungen bleiben)")
    g.add_argument("--uninstall", action="store_true", help=r"alles entfernen; C:\ms\sl\prj nur, wenn dort keine Schülerarbeit liegt")
    g.add_argument("--self-update", action="store_true", help="Installer auf die neueste Version aktualisieren (GitHub-Release, SHA256 geprüft)")
    g.add_argument("--gui", action="store_true", help="grafische Oberfläche")
    p.add_argument("--mit-projekten", action="store_true",
                   help=r"mit --uninstall: auch C:\ms\sl\prj samt Schülerarbeit löschen")
    return p


def main(argv: list[str]) -> int:
    args = build_parser().parse_args(argv)
    if args.mit_projekten and not args.uninstall:
        print("--mit-projekten gibt es nur zusammen mit --uninstall.")
        return 2
    if args.pool and args.document is None:
        print("--pool gibt es nur zusammen mit --document.")
        return 2
    if args.port and args.flash is None:
        print("--port gibt es nur zusammen mit --flash.")
        return 2
    if args.host and args.ota is None:
        print("--host gibt es nur zusammen mit --ota.")
        return 2
    if args.gui:
        from . import gui
        return gui.main()
    for name in COMING:
        if getattr(args, name):
            print(f"--{name.replace('_', '-')} ist noch nicht verfügbar.")
            return 2
    if args.new_project == "":
        try:
            args.new_project = input("Name des neuen Projekts (A–Z, 0–9, _ und -): ").strip()
        except EOFError:
            args.new_project = ""
        if not args.new_project:
            print("Kein Name eingegeben – nichts angelegt.")
            return 2
    paths = Paths.default()
    paths.ensure()
    logfile = setup_logging(paths.logs, console=True)
    rep = Reporter()
    if not (args.uninstall or args.self_update):
        from . import selfupdate
        selfupdate.notice(rep, core.installer_version())
    if args.self_update:
        from . import selfupdate
        ok = selfupdate.self_update(rep, paths)
        if ok and (paths.root / "installer.neu" / "version.txt").is_file():
            rep.warn("Die neue Version wird gleich nach diesem Lauf übernommen "
                     "(sonst beim nächsten Start von install.cmd).")
    elif args.check:
        ok = core.check(rep, paths)
    elif args.uninstall:
        from . import uninstall
        ok = uninstall.uninstall(rep, paths, True if args.mit_projekten else None)
    elif args.document is not None:
        from . import document
        if not args.document:
            print("Projekte (Aufruf z. B.: install.cmd --document 4diac_training1/test_B):")
            for label, _ in document.projects(paths, core.load_manifest()):
                print(f"  {label}")
            return 2
        pool = None if args.pool is None else ("" if args.pool.lower() in ("keiner", "none", "-") else args.pool)
        ok = document.document(rep, paths, args.document, pool)
    elif args.flash is not None:
        from . import flash
        if not args.flash:
            print("Targets (Aufruf z. B.: install.cmd --flash ESP32P4_NodeISO20_V3 [--port COM5]):")
            for t in flash.targets(paths):
                print(f"  {t}")
            print("Schnittstellen: " + (", ".join(p.label() for p in flash.ports()) or "keine"))
            return 2
        ok = flash.flash(rep, paths, args.flash, args.port)
    elif args.ota is not None:
        from . import flash, ota
        host = args.host or ota.DEFAULT_HOST
        target = args.ota
        if not target:
            try:
                _ip, info = ota.probe(host)
            except flash.FlashError as e:
                print(f"FEHLER: {e}")
                return 1
            target = ota.board(info) or ""
            if not target:
                print(f"{host} meldet sein Board nicht (Firmware {ota.running_version(info)}) – "
                      "Target angeben, z. B.: install.cmd --ota ESP32S31_Trainer20 --host " + host)
                for t in flash.targets(paths):
                    print(f"  {t}")
                return 2
        ok = ota.ota(rep, paths, target, host)
    elif args.cleanup:
        from . import cleanup
        ok = cleanup.cleanup(rep, paths)
    elif args.new_project:
        from . import new_project
        ok = new_project.new_project(rep, paths, args.new_project)
    elif args.update:
        from . import update
        ok = update.update(rep, paths, None if args.update == "*" else args.update)
    else:
        ok = core.install(rep, paths)
    print()
    print(rep.report.text())
    print(f"\nLog: {logfile}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
