"""Grafische Oberfläche mit tkinter (KONZEPT.md 3.1).

Der Kern läuft in einem eigenen Thread; Meldungen kommen über eine Queue, damit das
Fenster während der Downloads nicht einfriert.
"""
from __future__ import annotations

import os
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, simpledialog, ttk

from . import core
from .activity import STALL, Activity
from .paths import Paths
from .report import Reporter, setup_logging

GREEN, GREEN_DARK = "#2e7d32", "#1b5e20"
CHART_W, CHART_H = 240, 34
COLORS = {"error": "#b00020", "warning": "#8a5300", "done": "#1b5e20", "step": "#0d47a1"}


class App:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.q: queue.Queue = queue.Queue()
        self.paths = Paths.default()
        self.paths.ensure()
        self.logfile = setup_logging(self.paths.logs, console=False)
        self.worker: threading.Thread | None = None
        self.done_text = ""
        self.open_after: Path | None = None   # PDF, das nach „Dokumentieren“ geöffnet wird

        root.title("4diac Trainings-Installer")
        root.geometry("1000x540")
        root.minsize(560, 380)

        top = ttk.Frame(root, padding=10)
        top.pack(fill="x")
        ttk.Label(top, text="4diac Trainings-Installer", font=("Segoe UI", 14, "bold")).pack(anchor="w")
        ttk.Label(top, text=f"Version {core.installer_version()} – alles unter {self.paths.root}"
                  ).pack(anchor="w")

        bar = ttk.Frame(root, padding=(10, 0))
        bar.pack(fill="x")
        # Hauptknopf grün und fett: beim ersten Start muss klar sein, wo man klickt
        # (ttk-Knöpfe lassen sich unter Windows nicht einfärben, daher tk.Button)
        main = tk.Button(bar, text="Installieren / Reparieren", command=lambda: self.start(core.install),
                         bg=GREEN, fg="white", activebackground=GREEN_DARK, activeforeground="white",
                         disabledforeground="#eeeeee", font=("Segoe UI", 9, "bold"), relief="flat",
                         padx=10, pady=2, cursor="hand2")
        self.main_button = main
        self.buttons = [
            main,
            ttk.Button(bar, text="Trainings aktualisieren", command=self.ask_update),
            ttk.Button(bar, text="Neues Projekt", command=self.ask_new_project),
            ttk.Button(bar, text="Dokumentieren", command=self.ask_document),
            ttk.Button(bar, text="Firmware aufspielen", command=self.ask_flash),
            ttk.Button(bar, text="Aufräumen", command=self.ask_cleanup),
            ttk.Button(bar, text="Prüfen", command=lambda: self.start(core.check)),
            ttk.Button(bar, text="Deinstallieren", command=self.ask_uninstall),
        ]
        for b in self.buttons:
            b.pack(side="left", padx=(0, 6))

        self.progress = ttk.Progressbar(root, mode="determinate")
        self.progress.pack(fill="x", padx=10, pady=(8, 2))

        # Aktivität: Zähler (MB, Tempo, Restzeit) und Live-Diagramm des Durchsatzes
        act = ttk.Frame(root, padding=(10, 0, 10, 6))
        act.pack(fill="x")
        self.activity = Activity()
        # Diagramm zuerst packen, sonst nimmt ihm ein langer Text den Platz weg
        self.chart = tk.Canvas(act, width=CHART_W, height=CHART_H, bg="white",
                               highlightthickness=1, highlightbackground="#bdbdbd")
        self.chart.pack(side="right")
        self.act_label = ttk.Label(act, text="", font=("Consolas", 9))
        self.act_label.pack(side="left", anchor="s")
        self.pulse = 0

        frame = ttk.Frame(root, padding=(10, 0, 10, 10))
        frame.pack(fill="both", expand=True)
        self.text = tk.Text(frame, wrap="word", state="disabled", font=("Consolas", 9))
        scroll = ttk.Scrollbar(frame, command=self.text.yview)
        self.text.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.text.pack(side="left", fill="both", expand=True)
        for tag, color in COLORS.items():
            self.text.tag_configure(tag, foreground=color)
        self.text.tag_configure("link", foreground="#0d47a1", underline=True)
        self.text.tag_configure("hint", foreground="#757575")
        self.text.tag_bind("link", "<Button-1>", lambda e: self.show_logfile())
        self.text.tag_bind("link", "<Enter>", lambda e: self.text.configure(cursor="hand2"))
        self.text.tag_bind("link", "<Leave>", lambda e: self.text.configure(cursor=""))
        self._log_menu()

        self.text.configure(state="normal")   # „Log: …“ als Link: Klick öffnet den Log-Ordner
        self.text.insert("end", "Log: ")
        self.text.insert("end", str(self.logfile), "link")
        self.text.insert("end", "  (anklicken öffnet den Ordner)\n", "hint")
        self.text.configure(state="disabled")
        if not self.paths.ide_exe.is_file():   # noch nichts installiert
            self.write("done", "\nZum Installieren auf den grünen Knopf „Installieren / Reparieren“ "
                               "klicken.\nDas lädt rund 0,5 GB und dauert ein paar Minuten.")
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        root.after(100, self.poll)
        root.after(250, self.tick)
        threading.Thread(target=self.check_self_update, daemon=True).start()

    def _log_menu(self) -> None:
        """Rechtsklick-Menü und Strg+A/Strg+C im Log-Fenster (zum Weitergeben an die Lehrkraft)."""
        t = self.text
        menu = tk.Menu(t, tearoff=0)
        menu.add_command(label="Kopieren", accelerator="Strg+C", command=self.copy_selection)
        menu.add_command(label="Alles auswählen", accelerator="Strg+A", command=self.select_all)
        menu.add_separator()
        menu.add_command(label="Alles kopieren", command=self.copy_all)
        menu.add_command(label="Log-Datei öffnen", command=lambda: self.open_path(self.logfile))
        menu.add_command(label="Log-Ordner öffnen", command=self.show_logfile)

        def popup(e) -> str:
            t.focus_set()
            menu.entryconfigure(0, state="normal" if t.tag_ranges("sel") else "disabled")
            menu.tk_popup(e.x_root, e.y_root)
            return "break"

        t.bind("<Button-3>", popup)
        t.bind("<Button-1>", lambda e: t.focus_set(), add="+")   # Feld ist schreibgeschützt
        for key in ("<Control-a>", "<Control-A>"):
            t.bind(key, lambda e: self.select_all() or "break")
        for key in ("<Control-c>", "<Control-C>"):
            t.bind(key, lambda e: self.copy_selection() or "break")

    def select_all(self) -> None:
        self.text.tag_add("sel", "1.0", "end-1c")
        self.text.focus_set()

    def _to_clipboard(self, s: str) -> None:
        self.root.clipboard_clear()
        self.root.clipboard_append(s)

    def copy_selection(self) -> None:
        if self.text.tag_ranges("sel"):
            self._to_clipboard(self.text.get("sel.first", "sel.last"))

    def copy_all(self) -> None:
        self._to_clipboard(self.text.get("1.0", "end-1c"))

    def show_logfile(self) -> None:
        """Log-Ordner im Explorer öffnen, die aktuelle Log-Datei ist markiert."""
        import subprocess
        try:
            subprocess.Popen(["explorer", f"/select,{self.logfile}"])
        except OSError:
            self.open_path(self.logfile.parent)

    def open_path(self, p: Path) -> None:
        try:
            os.startfile(p)
        except OSError as e:
            self.write("warning", f"Nicht geöffnet: {p}: {e}")

    def check_self_update(self) -> None:
        """Im Hintergrund: offline oder Fehler → einfach weiter (KONZEPT.md 3.3)."""
        from . import selfupdate
        rel = selfupdate.newer_release(core.installer_version())
        if rel:
            self.q.put(("update", rel))

    def offer_self_update(self, rel) -> None:
        from . import selfupdate
        if self.worker and self.worker.is_alive():
            self.write("warning", f"Neue Installer-Version {rel.version} verfügbar – "
                                  "nach diesem Lauf den Installer neu starten")
            return
        if not messagebox.askyesno(
                "Neue Version",
                f"Neue Version {rel.version} des Trainings-Installers verfügbar "
                f"(installiert: {core.installer_version()}).\n\nJetzt aktualisieren?\n\n"
                "Der Installer startet danach neu. Deine Projekte werden dabei nicht verändert."):
            self.write("info", f"Neue Installer-Version {rel.version} nicht installiert")
            return
        self.start(lambda rep, paths: selfupdate.self_update(rep, paths, rel), kind="self_update")

    def write(self, level: str, msg: str) -> None:
        self.text.configure(state="normal")
        self.text.insert("end", msg + "\n", level)
        self.text.see("end")
        self.text.configure(state="disabled")

    def ask_uninstall(self) -> None:
        from . import uninstall
        if self.worker and self.worker.is_alive():
            return
        if not messagebox.askyesno(
                "Deinstallieren",
                f"Alles unter {self.paths.root} entfernen – Git, Python, 4diac IDE, Firmware, "
                "Verknüpfungen und PATH-Einträge?", icon="warning"):
            return
        work = uninstall.student_work(self.paths, core.load_manifest())
        remove_projects = None   # nichts gefunden: der Lauf prüft unmittelbar davor noch einmal
        if work:
            shown = "\n".join(work[:15]) + (f"\n… und {len(work) - 15} weitere" if len(work) > 15 else "")
            answer = messagebox.askyesnocancel(
                "Projekte behalten?",
                f"In {self.paths.prj} liegt Schülerarbeit:\n\n{shown}\n\n"
                "Ja = Projekte behalten (empfohlen)\n"
                "Nein = auch alle Projekte endgültig löschen\n"
                "Abbrechen = nichts deinstallieren", icon="warning")
            if answer is None:
                return
            remove_projects = not answer
        self.start(lambda rep, paths: uninstall.uninstall(rep, paths, remove_projects),
                   done_text="Deinstalliert. Das Fenster wird jetzt geschlossen."
                   + ("" if remove_projects is not False else f"\n\nDie Projekte liegen weiter in {self.paths.prj}."),
                   kind="uninstall")

    def ask_cleanup(self) -> None:
        from . import cleanup
        if self.worker and self.worker.is_alive():
            return
        files = cleanup.plan(self.paths, core.load_manifest(), keep_log=self.logfile)
        if not files:
            messagebox.showinfo("Aufräumen", "Nichts aufzuräumen: keine alten Downloads und keine "
                                f"Logs älter als {cleanup.LOG_DAYS} Tage.")
            return
        lines = cleanup.describe(self.paths, files)
        shown = "\n".join(lines[:20]) + (f"\n… und {len(lines) - 20} weitere" if len(lines) > 20 else "")
        if messagebox.askyesno(
                "Aufräumen",
                f"Zu löschen ({cleanup.count(len(files))}):\n\n{shown}\n\n"
                "Projekte, Sicherungs-Branches und _sicherung_-Dateien bleiben erhalten.\n\n"
                "Löschen?", icon="warning"):
            self.start(lambda rep, paths: cleanup.cleanup(rep, paths, files),
                       done_text="Aufgeräumt.")

    def ask_update(self) -> None:
        if messagebox.askokcancel(
                "Trainings aktualisieren",
                "Bitte vorher die 4diac IDE schließen.\n\n"
                "Alle Trainings werden auf den aktuellen Stand gebracht. Deine geänderten Übungen "
                "(.SUB) bleiben als „…_sicherung_<Datum>.SUB“ daneben erhalten.\n\n"
                "Eigene Projekte (aus „Neues Projekt“) bekommen den neuen Stand der Vorlage; "
                "deine Dateien darin bleiben, vorher wird ein Sicherungs-Branch angelegt."):
            from . import update
            self.start(update.update)

    def ask_new_project(self) -> None:
        from . import new_project
        name = ""
        while True:
            name = simpledialog.askstring(
                "Neues Projekt",
                "Name des neuen Projekts (nur A–Z, 0–9, _ und -, z. B. Maehwerk):",
                initialvalue=name, parent=self.root)
            if name is None:
                return
            name = name.strip()
            err = new_project.check_name(name, self.paths, core.load_manifest())
            if not err:
                break
            messagebox.showerror("Neues Projekt", err)
        self.start(lambda rep, paths: new_project.new_project(rep, paths, name),
                   done_text="Fertig.\n\nDas Projekt startest du mit der Verknüpfung "
                             f"„4diac – {name}“ im Desktop-Ordner „SL“.")

    def ask_document(self) -> None:
        from . import document
        if self.worker and self.worker.is_alive():
            return
        m = core.load_manifest()
        if "document_project" not in m:
            return
        found = document.projects(self.paths, m)
        if not found:
            messagebox.showinfo("Dokumentieren", "Keine 4diac-Projekte gefunden – bitte zuerst "
                                "„Installieren / Reparieren“.")
            return
        dlg = tk.Toplevel(self.root)
        dlg.title("Projekt dokumentieren")
        dlg.transient(self.root)
        dlg.grab_set()
        ttk.Label(dlg, padding=(10, 10, 10, 4),
                  text="Welches Projekt? Das PDF kommt nach "
                       f"{document.output_dir(self.paths)} und öffnet sich danach.").pack(anchor="w")
        box = tk.Listbox(dlg, height=min(len(found), 18), width=60, exportselection=False)
        for label, _ in found:
            box.insert("end", label)
        box.pack(fill="both", expand=True, padx=10)
        box.selection_set(0)
        chosen: list[str] = []

        def ok(_event=None) -> None:
            sel = box.curselection()
            if sel:
                chosen.append(str(found[sel[0]][1]))
                chosen.append(pool_map.get(pool_var.get(), ""))
            dlg.destroy()

        # Bedienoberfläche (ISOBUS-Pool): Auswahl je Projekt, Vorschlag aus pools.json bzw. einziger Pool
        prow = ttk.Frame(dlg, padding=(10, 8, 10, 0))
        prow.pack(fill="x")
        ttk.Label(prow, text="Bedienoberfläche:").pack(side="left")
        pool_var = tk.StringVar()
        pool_box = ttk.Combobox(prow, textvariable=pool_var, state="readonly", width=52)
        pool_box.pack(side="left", padx=6)
        pool_map: dict[str, str] = {}
        NONE = "keine (ohne Bedienoberfläche)"

        def update_pools(_event=None) -> None:
            sel = box.curselection()
            pool_map.clear()
            pool_map[NONE] = ""
            default = None
            if sel:
                choices, default = document.pool_choices(found[sel[0]][1])
                for label, d in choices:
                    pool_map[label] = str(d)
                default = next((lbl for lbl, d in choices if d == default), None)
            pool_box["values"] = list(pool_map)
            pool_box.set(default or NONE)

        box.bind("<<ListboxSelect>>", update_pools)
        update_pools()

        box.bind("<Double-Button-1>", ok)
        row = ttk.Frame(dlg, padding=10)
        row.pack(fill="x")
        ttk.Button(row, text="Dokumentieren", command=ok).pack(side="right")
        ttk.Button(row, text="Abbrechen", command=dlg.destroy).pack(side="right", padx=6)
        self.root.wait_window(dlg)
        if not chosen:
            return
        self.open_after = document.pdf_path(self.paths, Path(chosen[0]))
        self.start(lambda rep, paths: document.document(rep, paths, chosen[0], chosen[1]), kind="document")

    def ask_flash(self) -> None:
        from . import flash, ota
        if self.worker and self.worker.is_alive():
            return
        found = flash.targets(self.paths)
        if not found:
            messagebox.showinfo("Firmware aufspielen", "Noch keine Firmware abgelegt – bitte zuerst "
                                "„Installieren / Reparieren“.")
            return
        dlg = tk.Toplevel(self.root)
        dlg.title("Firmware aufspielen")
        dlg.transient(self.root)
        dlg.grab_set()
        mode = tk.StringVar(value="usb")
        top = ttk.Frame(dlg, padding=(10, 10, 10, 0))
        top.pack(fill="x")
        ttk.Radiobutton(top, text="USB-Kabel (erstes Aufspielen, ganze Firmware)", value="usb",
                        variable=mode).pack(anchor="w")
        ttk.Radiobutton(top, text="Netzwerk (Update eines laufenden Geräts, OTA)", value="net",
                        variable=mode).pack(anchor="w")
        ttk.Label(dlg, padding=(10, 6, 10, 4), justify="left", wraplength=480,
                  text="Passendes Target wählen. Der Installer prüft vorher Chip, beim ESP32-P4 die "
                       "Revision (_V3 = Revision v3) und übers Netz auch das Board, sofern das Gerät "
                       "es meldet.").pack(anchor="w")
        box = tk.Listbox(dlg, height=min(len(found), 14), width=40, exportselection=False)
        for t in found:
            box.insert("end", t)
        box.pack(fill="both", expand=True, padx=10)
        box.selection_set(0)

        usb_row = ttk.Frame(dlg, padding=(10, 8, 10, 0))
        usb_row.pack(fill="x")
        ttk.Label(usb_row, text="Schnittstelle:", width=16).pack(side="left")
        port_var = tk.StringVar()
        combo = ttk.Combobox(usb_row, textvariable=port_var, state="readonly", width=34)
        combo.pack(side="left", padx=6)
        labels: dict[str, str] = {}

        def refresh() -> None:
            labels.clear()
            ps = flash.ports()
            for p in ps:
                labels[p.label()] = p.name
            combo["values"] = list(labels) or ["kein Gerät gefunden"]
            usb = [p for p in ps if p.kind] or ps
            combo.set(usb[0].label() if usb else "kein Gerät gefunden")

        ttk.Button(usb_row, text="Neu suchen", command=refresh).pack(side="left")
        refresh()

        net_row = ttk.Frame(dlg, padding=(10, 6, 10, 0))
        net_row.pack(fill="x")
        ttk.Label(net_row, text="Gerät (Adresse):", width=16).pack(side="left")
        host_var = tk.StringVar(value=ota.DEFAULT_HOST)
        ttk.Entry(net_row, textvariable=host_var, width=36).pack(side="left", padx=6)
        net_info = tk.StringVar(value="")

        def ask_device() -> None:
            mode.set("net")
            dlg.configure(cursor="watch")
            dlg.update()
            try:
                _ip, info = ota.probe(host_var.get())
            except flash.FlashError as e:
                net_info.set(str(e))
                return
            finally:
                dlg.configure(cursor="")
            chip = info.get("chip") if isinstance(info.get("chip"), dict) else {}
            b = ota.board(info)
            net_info.set(f"{chip.get('model', '?')} Rev. {chip.get('revision', '?')}, "
                         f"Firmware {ota.running_version(info)}, Board: {b or 'nicht gemeldet'}")
            same_chip = [t for t in found if flash.chip_for(t) == chip.get("target")]
            pick = b if b in found else (same_chip[0] if len(same_chip) == 1 else None)
            if pick:   # Board gemeldet bzw. nur ein Target passt zum Chip: vorwählen
                box.selection_clear(0, "end")
                box.selection_set(found.index(pick))
                box.see(found.index(pick))

        ttk.Button(net_row, text="Gerät abfragen", command=ask_device).pack(side="left")
        ttk.Label(dlg, textvariable=net_info, padding=(10, 2, 10, 0), wraplength=480,
                  foreground="#0d47a1").pack(anchor="w")
        chosen: list[tuple[str, str, str]] = []

        def ok(_event=None) -> None:
            sel = box.curselection()
            if not sel:
                return
            if mode.get() == "usb":
                port = labels.get(port_var.get())
                if not port:
                    messagebox.showwarning("Firmware aufspielen", "Kein Gerät gefunden – USB-Kabel "
                                           "anstecken und „Neu suchen“ klicken.", parent=dlg)
                    return
                chosen.append(("usb", found[sel[0]], port))
            else:
                chosen.append(("net", found[sel[0]], host_var.get().strip() or ota.DEFAULT_HOST))
            dlg.destroy()

        box.bind("<Double-Button-1>", ok)
        row = ttk.Frame(dlg, padding=10)
        row.pack(fill="x")
        ttk.Button(row, text="Aufspielen", command=ok).pack(side="right")
        ttk.Button(row, text="Abbrechen", command=dlg.destroy).pack(side="right", padx=6)
        self.root.wait_window(dlg)
        if not chosen:
            return
        how, target, where = chosen[0]
        if how == "usb":
            self.start(lambda rep, paths: flash.flash(rep, paths, target, where),
                       done_text=f"Firmware ({target}) ist aufgespielt, das Gerät startet neu.\n\n"
                                 "Weitere Updates gehen auch übers Netz: „Firmware aufspielen“ → "
                                 "Netzwerk.")
        else:
            self.start(lambda rep, paths: ota.ota(rep, paths, target, where),
                       done_text=f"Firmware ({target}) läuft auf {where}.")

    def start(self, fn, done_text: str = "", kind: str = "") -> None:
        """kind kommt mit der Fertig-Meldung zurück – Neustart/Schließen gilt nur für genau diesen Lauf."""
        if self.worker and self.worker.is_alive():
            return
        self.done_text = done_text
        for b in self.buttons:
            b.configure(state="disabled")
        self.main_button.configure(bg="#9e9e9e")   # grau, solange ein Lauf arbeitet
        self.progress.configure(value=0)
        rep = Reporter(on_message=lambda lvl, m: self.q.put(("msg", lvl, m)),
                       on_progress=lambda d, t, lbl, u: self.q.put(("progress", d, t, lbl, u)))

        def run() -> None:
            try:
                ok = fn(rep, self.paths)
            except Exception as e:   # noqa: BLE001 – alles anzeigen, nichts verschlucken
                rep.error(f"Unerwarteter Fehler: {e}")
                ok = False
            self.q.put(("finished", ok, rep.report.text(), kind))

        self.worker = threading.Thread(target=run, daemon=True)
        self.worker.start()

    def poll(self) -> None:
        try:
            while True:
                item = self.q.get_nowait()
                if item[0] == "msg":
                    self.write(item[1], item[2])
                    if item[1] == "step":   # neuer Schritt: alte Anzeige weg
                        self.activity.stop()
                elif item[0] == "progress":
                    done, total, label, unit = item[1:]
                    if total:
                        self.progress.configure(maximum=total, value=done)
                    self.activity.update(done, total, label, unit)
                elif item[0] == "update":
                    self.offer_self_update(item[1])
                elif item[0] == "finished":
                    self.finished(item[1], item[2], item[3])
        except queue.Empty:
            pass
        self.root.after(100, self.poll)

    def tick(self) -> None:
        """Alle 250 ms neu zeichnen – auch ohne neue Daten, damit ein Stillstand sichtbar wird."""
        try:
            self.draw_activity()
        finally:
            self.root.after(250, self.tick)

    def draw_activity(self) -> None:
        c = self.chart
        c.delete("all")
        if not self.activity.active:   # nichts zu laden: kein leerer Kasten
            self.act_label.configure(text="")
            c.configure(bg=self.root.cget("bg"), highlightbackground=self.root.cget("bg"))
            return
        c.configure(bg="white", highlightbackground="#bdbdbd")
        stalled = self.activity.stalled() >= STALL
        self.act_label.configure(text=self.activity.text(),
                                 foreground=COLORS["warning"] if stalled else "")
        bars = self.activity.bars()
        w = CHART_W - 14   # rechts Platz für den Puls-Punkt
        step = w / len(bars)
        for i, h in enumerate(bars):
            if h > 0:
                x = i * step
                c.create_rectangle(x, CHART_H - 1 - h * (CHART_H - 4), x + max(step - 0.5, 1),
                                   CHART_H - 1, fill=GREEN, width=0)
        # Puls: blinkt, solange Daten kommen; steht still und wird orange, wenn nichts kommt
        self.pulse = (self.pulse + 1) % 4
        color = COLORS["warning"] if stalled else (GREEN if self.pulse < 2 else "#a5d6a7")
        c.create_line(w + 1, 0, w + 1, CHART_H, fill="#e0e0e0")
        c.create_oval(w + 4, CHART_H / 2 - 4, w + 12, CHART_H / 2 + 4, fill=color, width=0)

    def finished(self, ok: bool, summary: str, kind: str = "") -> None:
        self.activity.stop()
        for b in self.buttons:
            b.configure(state="normal")
        self.main_button.configure(bg=GREEN)
        self.write("step", "\n" + summary)
        if kind == "self_update":
            if ok:
                from . import selfupdate
                messagebox.showinfo("Fertig", "Die neue Version ist geladen. Der Installer startet "
                                    "jetzt neu.\n\nDanach bitte „Installieren / Reparieren“ wählen, "
                                    "damit auch die Trainings den neuen Stand bekommen.")
                selfupdate.restart(self.paths)   # wartet, bis dieses Fenster zu ist
                self.root.destroy()
                return
        if kind == "document" and ok and self.open_after and self.open_after.is_file():
            try:
                os.startfile(self.open_after)   # PDF im Standard-Programm öffnen
            except OSError as e:
                self.write("warning", f"PDF nicht geöffnet: {e}")
            return
        if ok:
            messagebox.showinfo("Fertig", self.done_text
                                or "Fertig.\n\nDie 4diac-Verknüpfungen liegen im Ordner „SL“ auf dem Desktop.\n\n"
                                   f"Der Installer selbst liegt jetzt unter {self.paths.installer} "
                                   "(Verknüpfung „4diac Trainings-Installer“ im Ordner „SL“). "
                                   "Den entpackten Ordner in „Downloads“ kannst du löschen.")
        else:
            messagebox.showerror("Fehler", f"Es gab Fehler – Details oben und im Log:\n{self.logfile}")
        if kind == "uninstall":
            if ok:   # Installer wird nach dem Beenden entfernt – Fenster schließen
                self.root.destroy()

    def on_close(self) -> None:
        if self.worker and self.worker.is_alive():
            if not messagebox.askyesno("Abbrechen?", "Der Installer arbeitet noch. Trotzdem schließen?"):
                return
        self.root.destroy()


def main() -> int:
    root = tk.Tk()
    App(root)
    root.mainloop()
    return 0
