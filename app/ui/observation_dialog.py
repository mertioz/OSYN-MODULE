"""Contextual, nonblocking observation popup; the service owns all work."""
import tkinter as tk
from tkinter import ttk

from app.captures.models import ToolKind
from app.ui.components import clear_children
from app.ui.virtual_keyboard import _fit_dialog, TouchInputDialog


class ObservationDialog(tk.Toplevel):
    def __init__(self, screen, capture):
        super().__init__(screen)
        self.screen = screen
        self.kind = capture.kind
        self._key = None
        self.name = tk.StringVar(value=capture.title)
        self.title(capture.title)
        self.transient(screen.winfo_toplevel())
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.configure(background="#0B1016")
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.bind("<Escape>", lambda event: self.close())
        self.body = ttk.Frame(self, style="Root.TFrame", padding=24)
        self.body.pack(fill="both", expand=True)
        self.render(capture, {})
        _fit_dialog(self, 700, 470)
        self.grab_set()

    def close(self):
        data = self.screen._data
        if ((data.get("live_read") or {}).get("kind") == self.kind.value
                and (data.get("job") or {}).get("state") in {"RUNNING", "QUEUED"}):
            self.screen._cancel()
        self.grab_release()
        self.screen._popup = None
        self.destroy()

    def rename(self):
        title = TouchInputDialog.ask(self, "Nom du dump", initial=self.name.get(), max_length=100)
        if title:
            self.name.set(title)
            capture = self.screen._capture()
            self.screen._call(lambda: self.screen.actions.save(capture.kind, title, capture.notes))

    def render(self, capture, data):
        job = data.get("job") or {}
        busy = job.get("state") in {"RUNNING", "QUEUED"}
        hardware_status = data.get("statuses", {}).get("rfid" if capture.kind is ToolKind.LF else capture.kind.value, {})
        status = ((job.get("progress") or {}).get("message") if busy else job.get("message") if job.get("state") == "FAILED" else None)
        live = data.get("live_read") or {}
        if live.get("kind") == capture.kind.value and live.get("state") in {"waiting", "checking", "removed", "wrong_target", "paused"}:
            status = live.get("message")
        message = str(status or capture.analysis.get("summary", "Conservé dans l’historique"))[:240]
        key = (capture.identifier, capture.title, capture.state.value, busy,
               hardware_status.get("available"), hardware_status.get("can_transmit"),
               data.get("opened_origin"), live.get("state"),
               data.get("plan_revision"), str(data.get("restore_result")))
        if key == self._key:
            if self._status_label.cget("text") != message:
                self._status_label.configure(text=message)
            return
        self._key = key
        clear_children(self.body)
        classic = capture.kind is ToolKind.RFID and capture.protocol == "MIFARE Classic"
        can_read = (classic and capture.hardware.get("backend") in {"proxmark3-legacy", "proxmark3-rrg"}
                       and bool(capture.raw.get("uid") or capture.decoded.get("uid")) and hardware_status.get("available"))
        complete = classic and capture.state.value == "COMPLETE"
        fresh = data.get("opened_origin") == "scan" and not live
        title = "Dump complet" if complete else "Lecture partielle" if classic and capture.state.value == "PARTIAL" else "Carte détectée" if classic and fresh else "Données enregistrées" if classic else capture.title
        ttk.Label(self.body, text=title, style="ScreenTitle.TLabel").pack(anchor="w")
        identity = str(capture.raw.get("uid") or capture.raw.get("rom") or "")[:64]
        text = capture.title + ("\nID : " + identity if identity else "")
        if capture.kind in {ToolKind.RFID, ToolKind.LF}:
            frequency = capture.decoded.get("frequency_hz")
            lf_label = f"{frequency / 1000:g} kHz · LF" if type(frequency) is int else "Basse fréquence · LF"
            text += "\n" + (lf_label if capture.kind is ToolKind.LF else "13,56 MHz · HF")
        elif capture.decoded.get("command"):
            text += "\nAdresse " + str(capture.decoded.get("address")) + " · commande " + str(capture.decoded["command"])
        ttk.Label(self.body, text=text, style="Body.TLabel", wraplength=555).pack(anchor="w", pady=(12, 10))
        self._status_label = ttk.Label(self.body, text=message, style="Muted.TLabel", wraplength=555)
        self._status_label.pack(anchor="w", pady=6)
        if complete:
            ttk.Label(self.body, text="Nom du dump", style="Muted.TLabel").pack(anchor="w")
            ttk.Button(self.body, textvariable=self.name, style="Touch.TButton", command=self.rename).pack(fill="x", pady=(4, 10))
        actions = ttk.Frame(self.body, style="Root.TFrame")
        actions.pack(side="bottom", fill="x", pady=(12, 0))
        def button(label, command, primary=False):
            item = ttk.Button(actions, text=label, command=command, style="Accent.TButton" if primary else "Touch.TButton")
            item.pack(side="left", padx=(0, 7))
            if busy and label not in {"Stop", "Fermer"}:
                item.state(("disabled",))
        if busy:
            button("Stop", self.screen._cancel, True)
        elif complete:
            button("Exporter", self.screen._export, True)
        elif can_read:
            button("Analyser la carte" if fresh else "Continuer la lecture", lambda: self.screen._read_classic(False), True)
        elif hardware_status.get("can_transmit") and self.screen._replayable(capture):
            button("Envoyer", self.screen._send, True)
        button("Voir les données", self.screen._details)
        if not classic and capture.kind in {ToolKind.INFRARED, ToolKind.SUBGHZ, ToolKind.IBUTTON}:
            button("Exporter", self.screen._export)
        button("Fermer", self.close)
        if classic and not complete:
            ttk.Button(self.body, text="Sources de clés…", style="Touch.TButton", command=self.screen._open_dictionaries).pack(anchor="w", pady=4)
        plan = data.get("restore_plan")
        if plan and plan.get("source_id") == capture.identifier:
            ttk.Button(self.body, text="Examiner le plan…", style="Accent.TButton", command=lambda: self.screen._confirm_restore(plan)).pack(anchor="w", pady=4)
        result = data.get("restore_result")
        if result and result.get("source_id") == capture.identifier:
            ttk.Label(self.body, text="Restauration : " + result.get("state", ""), style="Body.TLabel").pack(anchor="w")
        background = ttk.Style(self).lookup("Root.TFrame", "background") or "#0B1016"
        for child in self.body.winfo_children():
            if isinstance(child, ttk.Label):
                child.configure(background=background)
