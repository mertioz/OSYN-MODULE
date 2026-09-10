from __future__ import annotations

from app.ui import file_dialogs as filedialog

import tkinter as tk
from tkinter import ttk, messagebox

from app.captures.models import Capture, ToolKind
from app.tools.models import TOOLS, definition
from app.ui.components import Card, DetailsDialog, EmptyState, ScrollableFrame, clear_children
from app.ui.tools_viewmodels import capture_sections, capture_summary
from app.ui.virtual_keyboard import TouchInputDialog
from app.ui.sound import TOOLS_TOUCH
from app.captures.semantics import replay_compatibility
from app.ui.tools_dialogs import confirm_restore


class ToolsScreen(ttk.Frame):
    """Touch-first capture workspace. All operations are submitted to services."""

    def __init__(self, parent, actions=None, *, request_refresh=None, open_pico=None):
        super().__init__(parent, style="Root.TFrame", padding=(24, 10, 24, 12))
        self._osyn_sound_profile = TOOLS_TOUCH
        self.actions = actions
        self.request_refresh = request_refresh
        self.open_pico = open_pico
        self._popup = None
        self._detail_kind = None
        self._view = "home"
        self._data = {}
        self._key = None
        self._opened = None
        self._comparison_revision = 0
        self._selection = set()
        self._buttons = []
        self._band = "auto"
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        bar = ttk.Frame(self, style="Root.TFrame")
        bar.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        bar.columnconfigure(1, weight=1)
        self._back = ttk.Button(bar, text="‹ Outils", style="Touch.TButton", command=lambda: self.select("home"))
        self._back.grid(row=0, column=0, padx=(0, 10))
        self._message = ttk.Label(bar, text="Choisissez ce que vous voulez lire.", style="ScreenMeta.TLabel", wraplength=660)
        self._message.grid(row=0, column=1, sticky="w")
        self._stop = ttk.Button(bar, text="Stop", style="Touch.TButton", command=self._cancel)
        self._stop.grid(row=0, column=2)
        self._scroll = ScrollableFrame(self)
        self._scroll.grid(row=1, column=0, sticky="nsew")
        self._body = self._scroll.content
        self._body.columnconfigure(0, weight=1)
        self._render_body()

    def select(self, view):
        if view not in {"home", "library", "dictionaries", *(kind.value for kind in ToolKind)}:
            raise ValueError("outil inconnu")
        if view == "lf":
            view = "rfid"
        if self._popup is not None:
            self._popup.close()
        self._detail_kind = None
        self._view = view
        self._key = None
        self._selection.clear()
        self._render_body()
        if view == "library" and self.actions:
            self._call(lambda: self.actions.library())
        if view in {"rfid", "infrared", "subghz", "ibutton"} and self.actions:
            self._call(self.actions.history)
        if view == "dictionaries" and self.actions:
            self._call(self.actions.dictionary_list)

    def render(self, snapshot):
        data = snapshot.tools or {}
        opened = data.get("opened")
        open_event = (opened, data.get("open_revision", 0))
        open_capture = None
        if opened and open_event != self._opened:
            self._opened = open_event
            for kind, capture in data.get("captures", {}).items():
                if capture["id"] == opened:
                    self._view = "rfid" if kind == "lf" else kind
                    self._detail_kind = kind
                    open_capture = Capture.from_dict(capture)
        self._data = data
        if self._view == "home":
            key = ("home",)
        elif self._view == "library":
            key = (self._view, data.get("library"), data.get("library_offset"))
        elif self._view == "dictionaries":
            key = (self._view, data.get("dictionaries"), data.get("dictionary_selected"))
        else:
            key = (self._view, data.get("recent", {}).get(self._view),
                   data.get("statuses", {}).get(self._view), data.get("observers", {}).get(self._view))
        if key != self._key:
            self._key = key
            self._render_body()
        self._render_job()
        if open_capture is not None:
            if self._popup is not None:
                self._popup.close()
            from app.ui.observation_dialog import ObservationDialog
            self._popup = ObservationDialog(self, open_capture)
        if self._popup is not None:
            capture = self._capture()
            if capture is not None:
                self._popup.render(capture, data)
        comparison = data.get("comparison")
        if comparison is not None and data.get("comparison_revision", 0) != self._comparison_revision:
            self._comparison_revision = data.get("comparison_revision", 0)
            DetailsDialog.show(self._dialog_parent(), "Comparer les captures", "Comparaison des données enregistrées",
                               (("Résultats", tuple((key.replace("_", " "), value) for key, value in comparison.items())),))

    def _button(self, parent, text, command, *, accent=False, supported=True):
        button = ttk.Button(parent, text=text, style="Accent.TButton" if accent else "Touch.TButton", command=command)
        self._buttons.append((button, supported))
        if not supported or self.actions is None:
            button.state(("disabled",))
        return button

    def _dialog_parent(self):
        return self.grab_current() or self._popup or self

    def _render_body(self):
        position = self._scroll.canvas.yview()[0] if getattr(self, "_rendered_view", None) == self._view else 0
        self._rendered_view = self._view
        clear_children(self._body)
        self._buttons = []
        self._back.grid_remove() if self._view == "home" else self._back.grid()
        self._message.configure(text="Choisissez ce que vous voulez lire." if self._view == "home" else "Historique automatique")
        if self._view == "home":
            grid = ttk.Frame(self._body, style="Root.TFrame")
            grid.grid(row=0, column=0, sticky="ew")
            grid.columnconfigure((0, 1), weight=1, uniform="tools")
            for index, tool in enumerate(TOOLS):
                button = ttk.Button(grid, text=f"{tool.title}\n{tool.purpose}", style="Touch.TButton",
                                    padding=(18, 16), command=lambda kind=tool.kind.value: self.select(kind))
                button.grid(row=index // 2, column=index % 2, sticky="ew", padx=(0, 7) if index % 2 == 0 else (7, 0), pady=(0, 12))
            ttk.Button(grid, text="Captures enregistrées\nOuvrir, comparer, exporter et restaurer.", style="Accent.TButton", padding=(18, 16),
                       command=lambda: self.select("library")).grid(row=2, column=0, columnspan=2, sticky="ew", pady=(0,12))
        elif self._view == "library":
            self._render_library()
        elif self._view == "dictionaries":
            self._render_dictionaries()
        else:
            self._render_tool(ToolKind(self._view))
        self._scroll.canvas.yview_moveto(position)
        self._scroll.refresh_input_bindings()
        self._render_job()

    def _capture(self):
        raw = self._data.get("captures", {}).get(self._detail_kind or self._view)
        return Capture.from_dict(raw) if raw else None

    def _render_tool(self, kind):
        tool = definition(kind)
        status = self._data.get("statuses", {}).get(kind.value, {})
        if kind is ToolKind.RFID:
            self._band = "auto"
        header = Card(self._body, padding=(20, 14))
        header.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        header.columnconfigure(0, weight=1)
        ttk.Label(header, text=tool.title, style="CardTitle.TLabel").grid(row=0, column=0, sticky="w")
        observer = self._data.get("observers", {}).get(kind.value, {})
        message = observer.get("message") or status.get("message", "Matériel indisponible")
        if kind is ToolKind.RFID:
            message = "Présentez une carte ou un badge."
        ttk.Label(header, text=message, style="Muted.TLabel", wraplength=690).grid(row=1, column=0, sticky="w", pady=6)
        if kind in {ToolKind.RFID, ToolKind.IBUTTON}:
            self._button(header, tool.action, lambda: self._call(lambda: self.actions.capture(kind)), accent=True,
                         supported=status.get("available", False)).grid(row=0, column=1, rowspan=2, padx=8)
        ttk.Button(header, text="Détails", style="Touch.TButton", command=self._hardware_details).grid(row=0, column=2, rowspan=2)
        if kind is ToolKind.SUBGHZ:
            ttk.Label(header, text="433,92 MHz · OOK · un canal à la fois. E07 : non installé.", style="Muted.TLabel").grid(row=2, column=0, sticky="w")
            self._button(header, "Revérifier", lambda: self._call(self.actions.check_radio), supported=status.get("can_check", False)).grid(row=2, column=1)
        rows = self._data.get("recent", {}).get(kind.value, ())
        if not rows:
            EmptyState(self._body, "Aucune observation", "Les cartes et signaux reçus apparaîtront ici.").grid(row=1, column=0, sticky="ew")
        for index, row in enumerate(rows):
            from datetime import datetime
            try:
                stamp = datetime.fromisoformat(row["last_seen"]).astimezone().strftime("%d/%m  %H:%M")
            except (ValueError, KeyError):
                stamp = row.get("created_at", "")[:16]
            identity = row.get("uid") or ("Adresse " + str(row["address"]) + " · commande " + str(row["command"]) if row.get("command") else "Capture brute")
            text = row["title"] + "\n" + identity + "   ·   " + stamp
            if row.get("count", 1) > 1:
                text += f"   ·   ×{row['count']}"
            self._button(self._body, text, lambda identifier=row["id"]: self._call(lambda: self.actions.open(identifier))).grid(row=index+1, column=0, sticky="ew", pady=(0, 7))

    def _open_dictionaries(self):
        if self._popup is not None:
            self._popup.close()
        self.select("dictionaries")

    @staticmethod
    def _replayable(capture):
        return replay_compatibility(capture)["supported"]

    def _render_dictionaries(self):
        bar = ttk.Frame(self._body, style="Root.TFrame")
        bar.grid(row=0,column=0,sticky="ew",pady=(0,10))
        self._button(bar,"‹ RFID",lambda: self.select("rfid")).pack(side="left",padx=(0,8))
        self._button(bar,"Importer depuis Fichiers…",lambda: self._add_dictionary(True)).pack(side="left",padx=(0,8))
        self._button(bar,"Saisir des clés…",lambda: self._add_dictionary(False)).pack(side="left")
        for index, row in enumerate(self._data.get("dictionaries",())):
            card=Card(self._body,padding=(16,10)); card.grid(row=index+1,column=0,sticky="ew",pady=4);card.columnconfigure(0,weight=1)
            selected=row["id"]==self._data.get("dictionary_selected")
            ttk.Label(card,text=f"{row['name']} · {row['count']} clés"+(" · sélectionné" if selected else ""),style="Body.TLabel",wraplength=500).grid(row=0,column=0,sticky="w")
            self._button(card,"Utiliser",lambda identifier=row["id"]: self._call(lambda: self.actions.dictionary_select(identifier)),supported=not selected).grid(row=0,column=1,padx=6)
            if not row["builtin"]:
                self._button(card,"Supprimer",lambda identifier=row["id"]: self._delete_dictionary(identifier)).grid(row=0,column=2)

    def _add_dictionary(self, imported):
        path=filedialog.askopenfilename(parent=self._dialog_parent(),title="Dictionnaire MIFARE",filetypes=(("Clés","*.dic *.txt"),)) if imported else None
        if imported and not path:
            return
        text=None if imported else TouchInputDialog.ask(self._dialog_parent(),"Clés MIFARE",secret=True,max_length=4096,prompt="12 chiffres hexadécimaux par clé, séparés par des espaces. Maximum 32 clés.")
        if not imported and text is None:
            return
        name=TouchInputDialog.ask(self._dialog_parent(),"Nom du dictionnaire",max_length=80)
        if name:
            self._call(lambda: self.actions.dictionary_add(name,text=text,path=path))

    def _delete_dictionary(self, identifier):
        if messagebox.askyesno("Supprimer le dictionnaire ?","Les captures enregistrées seront conservées.",parent=self._dialog_parent()):
            self._call(lambda: self.actions.dictionary_delete(identifier))

    def _prepare_restore(self):
        if messagebox.askokcancel("Présenter la cible", "Placez votre cible compatible sur le lecteur. OSYN va lire ses informations et préparer les changements, avant toute écriture.",parent=self._dialog_parent()):
            self._call(lambda: self.actions.prepare_restore(self._capture().kind))

    def _render_restore(self, capture):
        plan=self._data.get("restore_plan")
        if plan and plan.get("source_id")==capture.identifier:
            card=Card(self._body,padding=(18,12));card.grid(row=2,column=0,sticky="ew",pady=10)
            ttk.Label(card,text=f"Plan prêt · {len(plan['changes'])} zones à modifier · {len(plan['skipped'])} exclues",style="Body.TLabel").pack(side="left")
            self._button(card,"Examiner et confirmer…",lambda: self._confirm_restore(plan),accent=True).pack(side="right")
        result=self._data.get("restore_result")
        if result and result.get("source_id")==capture.identifier:
            label={"VERIFIED":"Vérifié", "PARTIAL":"Partiel", "FAILED":"Échec"}.get(result.get("state"),"Non vérifié")
            ttk.Label(self._body,text=f"Restauration : {label} · {len(result.get('verified',()))}/{result.get('planned',0)} zones vérifiées",style="Body.TLabel",wraplength=800).grid(row=3,column=0,sticky="w",pady=10)

    def _confirm_restore(self, plan):
        if confirm_restore(self._dialog_parent(),plan):
            self._call(lambda: self.actions.execute_restore(plan["id"],confirmed=True))

    def _change_band(self):
        self._band = "lf" if self._band == "hf" else "hf"
        self._render_body()

    def _render_library(self):
        toolbar = ttk.Frame(self._body, style="Root.TFrame")
        toolbar.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        self._button(toolbar, "Importer…", self._import, accent=True).pack(side="left", padx=(0, 8))
        self._compare_button = self._button(toolbar, "Comparer (2)", self._compare, supported=len(self._selection) == 2)
        self._compare_button.pack(side="left")
        offset = self._data.get("library_offset", 0)
        rows = self._data.get("library", ())
        self._button(toolbar, "Suivantes ›", lambda: self._page(offset + 30), supported=len(rows) == 30).pack(side="right")
        self._button(toolbar, "‹ Précédentes", lambda: self._page(max(0, offset - 30)), supported=offset > 0).pack(side="right", padx=8)
        if not rows:
            EmptyState(self._body, "Vos captures apparaîtront ici", "Les observations sont conservées automatiquement. Vous pouvez aussi importer un dump.").grid(row=1, column=0, sticky="ew")
        for index, row in enumerate(rows):
            card = Card(self._body, padding=(16, 9))
            card.grid(row=index + 1, column=0, sticky="ew", pady=(0, 7))
            card.columnconfigure(0, weight=1)
            selected = tk.BooleanVar(value=row["id"] in self._selection)
            checkbox = ttk.Checkbutton(card, text=f"{row['title']}   ·   {row['protocol']}", variable=selected,
                                       command=lambda identifier=row["id"], var=selected: self._toggle_selection(identifier, var))
            checkbox._osyn_selection_var = selected
            checkbox.grid(row=0, column=0, sticky="w", pady=7)
            ttk.Label(card, text=row["created_at"][:19].replace("T", " "), style="Muted.TLabel").grid(row=1, column=0, sticky="w")
            self._button(card, "Ouvrir", lambda identifier=row["id"]: self._call(lambda: self.actions.open(identifier))).grid(row=0, column=1, rowspan=2, padx=(12, 0))

    def _toggle_selection(self, identifier, variable):
        if variable.get():
            if len(self._selection) >= 2:
                variable.set(False)
                return
            self._selection.add(identifier)
        else:
            self._selection.discard(identifier)
        self._buttons = [(button, len(self._selection) == 2 if button is self._compare_button else supported) for button, supported in self._buttons]
        self._render_job()

    def _page(self, offset):
        self._selection.clear()
        self._call(lambda: self.actions.library(offset))

    def _compare(self):
        if len(self._selection) == 2:
            self._call(lambda: self.actions.compare(*sorted(self._selection)))

    def _save(self):
        capture = self._capture()
        if capture:
            title = TouchInputDialog.ask(self._dialog_parent(), "Nom de la capture", initial=capture.title, max_length=100)
            if title is not None:
                self._call(lambda: self.actions.save(self._capture().kind, title, capture.notes))

    def _details(self):
        capture = self._capture()
        if capture:
            def credentials():
                DetailsDialog.show(self._dialog_parent(),"Clés récupérées","Données sensibles associées à cette capture",
                    tuple(("Secteur "+sector,tuple(("Clé "+slot.upper(),key) for slot,key in pair.items())) for sector,pair in capture.decoded["credentials"].items()))
            actions = []
            if capture.decoded.get("credentials"):
                actions.append(("Afficher les clés récupérées", credentials))
            status = self._data.get("statuses", {}).get("rfid" if capture.kind is ToolKind.LF else capture.kind.value, {})
            restorable = (capture.kind is ToolKind.RFID and capture.state.value == "COMPLETE" or
                          capture.kind is ToolKind.LF and capture.protocol in {"EM410x", "T55x7"} or
                          capture.kind is ToolKind.IBUTTON and "pages" in capture.raw)
            if restorable and status.get("can_restore"):
                actions.append(("Copier / restaurer…", self._prepare_restore))
            if capture.kind is ToolKind.LF and capture.protocol in {"EM410x", "T55x7"} and status.get("available"):
                actions.append(("Continuer la lecture · T55x7…", lambda: self._call(self.actions.read_lf_memory)))
            if capture.kind is ToolKind.IBUTTON and capture.decoded.get("memory_supported"):
                actions.append(("Continuer la lecture · iButton", lambda: self._call(self.actions.read_memory)))
            DetailsDialog.show(self._dialog_parent(), capture.title, "Données enregistrées · analyse hors ligne", capture_sections(capture), actions=tuple(actions))

    def _notes(self):
        capture = self._capture()
        if capture:
            notes = TouchInputDialog.ask(self._dialog_parent(), "Notes de la capture", initial=capture.notes, max_length=2000, allow_empty=True,
                                         prompt="Ces notes seront enregistrées dans la bibliothèque.")
            if notes is not None:
                self._call(lambda: self.actions.save(self._capture().kind, capture.title, notes))

    def _hardware_details(self):
        status = self._data.get("statuses", {}).get(self._view, {})
        rows = tuple(status.get("diagnostics", {}).items())
        DetailsDialog.show(self._dialog_parent(), definition(self._view).title, status.get("message", "Matériel indisponible"),
                           (("Matériel", rows or (("État", "Aucune mesure"),)),
                            ("Fonctions", (("Lecture", status.get("available", False)), ("Envoi", status.get("can_transmit", False)),
                                           ("Restauration", "Exige une cible compatible et un plan confirmé" if status.get("can_restore") else "Pilote compatible indisponible")))))

    def _send(self):
        capture = self._capture()
        if not capture:
            return
        from app.tools.restore import fingerprint
        compatibility = replay_compatibility(capture)
        if not compatibility["supported"]:
            self._message.configure(text=compatibility["reason"])
            return
        digest = fingerprint(capture)
        if capture.kind is ToolKind.INFRARED:
            # Send itself is the user's explicit authorization. Keep binding
            # that authorization to the exact capture reviewed on screen.
            self._call(lambda: self.actions.transmit(capture.kind, confirmed=True,
                       expected_capture_id=capture.identifier, expected_digest=digest))
            return
        plan = {"source": capture.title + " · " + capture.protocol,
                "target": {"protocol": "IR 38 kHz" if capture.kind is ToolKind.INFRARED else "433,92 MHz OOK",
                           "description": "votre équipement placé devant l’émetteur IR" if capture.kind is ToolKind.INFRARED else "votre récepteur radio compatible"},
                "compatibility": compatibility["reason"],
                "verification": "Le Pico confirme la fin de l’émission et l’arrêt de sa sortie ; l’effet sur l’équipement nécessite une observation.",
                "preserved": ("Capture enregistrée",), "changes": [], "unchanged": 0, "skipped": [],
                "action_summary": f"Un seul envoi · {len(capture.raw['pulses_us'])} impulsions · {sum(capture.raw['pulses_us'])/1000:.1f} ms"}
        if confirm_restore(self._dialog_parent(), plan, heading="Envoyer cette capture", accept_label="Confirmer l’envoi"):
            self._call(lambda: self.actions.transmit(capture.kind, confirmed=True,
                       expected_capture_id=capture.identifier, expected_digest=digest))

    def _read_classic(self, custom):
        path = filedialog.askopenfilename(parent=self._dialog_parent(), title="Liste de clés MIFARE", filetypes=(("Liste de clés", "*.dic *.txt"),)) if custom else None
        if custom and not path:
            return
        self._call(lambda: self.actions.read_classic(key_file=path, authorized=True))

    def _import(self):
        path = filedialog.askopenfilename(parent=self._dialog_parent(), title="Importer une capture", filetypes=(("Captures", "*.osyn *.json *.bin *.eml"),))
        if path:
            self._call(lambda: self.actions.import_file(path))

    def _export(self):
        capture = self._capture()
        if not capture or capture.kind is ToolKind.RFID and "blocks" in capture.raw and capture.state.value != "COMPLETE":
            return
        title = self._popup.name.get().strip() if self._popup else capture.title
        if not title or len(title) > 100:
            self._message.configure(text="Choisissez un nom de 1 à 100 caractères")
            return
        formats = (("Capture OSYN", "*.osyn"),)
        if capture and capture.kind is ToolKind.RFID and "blocks" in capture.raw and capture.state.value == "COMPLETE":
            formats += (("Dump complet MIFARE", "*.bin"), ("Dump texte MIFARE", "*.eml"))
        path = filedialog.asksaveasfilename(parent=self._dialog_parent(), title="Exporter la capture", defaultextension=".osyn", confirmoverwrite=False,
                                          filetypes=formats, initialfile=title + ".osyn")
        if path:
            # The service uses exclusive creation. File existence is checked by
            # the worker, so Tk does not probe a slow/removable filesystem.
            self._call(lambda: self.actions.export(capture.kind, path, title=title))

    def _cancel(self):
        if self.actions:
            self._call(self.actions.cancel)
            self._message.configure(text="Arrêt demandé · fin de la courte fenêtre matérielle en cours…")

    def _call(self, action):
        if self.actions is None:
            return
        try:
            record = action()
            name = getattr(record, "name", "")
            message = "Envoi en cours…" if name == "tools.transmit" else "Recherche en cours…" if isinstance(name, str) and name.startswith("tools.capture") else "Opération en cours…"
            self._message.configure(text=message)
            if isinstance(name, str) and hasattr(record, "state"):
                self._data = {**self._data, "job": {"id": record.id, "state": record.state.value,
                    "progress": {"message": message}, "message": ""}}
                if self._popup is not None and self._capture() is not None:
                    self._popup.render(self._capture(), self._data)
            for button, _supported in self._buttons:
                button.state(("disabled",))
            self._stop.state(("!disabled",))
            if self.request_refresh:
                self.request_refresh()
        except Exception as exc:
            self._message.configure(text=str(exc))

    def _render_job(self):
        job = self._data.get("job") or {}
        busy = job.get("state") in {"QUEUED", "RUNNING"}
        self._stop.state(("!disabled",) if busy else ("disabled",))
        self._stop.grid() if busy else self._stop.grid_remove()
        for button, supported in self._buttons:
            button.state(("!disabled",) if supported and not busy and self.actions is not None else ("disabled",))
        if busy:
            progress = job.get("progress") or {}
            self._message.configure(text=progress.get("message") or "Opération en cours…")
        elif job.get("state") == "FAILED":
            self._message.configure(text=job.get("message") or "Opération impossible")
        elif job.get("state") == "CANCELLED":
            self._message.configure(text="Opération arrêtée")
        elif job.get("state") == "SUCCEEDED":
            self._message.configure(text="Opération terminée")
