from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from tkinter import messagebox, ttk

from app.microcontrol.controller import MicrocontrolActionController
from app.microcontrol.models import microcontrol_ui_state
from app.ui.components import Card, DetailsDialog, ScrollableFrame, StatusBadge, clear_children
from app.ui.viewmodels import UISnapshot
from app.ui.sound import UI_TONE_HZ, UI_TONE_MS


class MicrocontrolScreen(ttk.Frame):
    def __init__(
        self,
        parent,
        actions: MicrocontrolActionController | None,
        *,
        open_files: Callable[[str], None],
        open_device: Callable[[str], None],
        request_refresh: Callable[[], bool] | None = None,
    ) -> None:
        super().__init__(parent, style="Root.TFrame", padding=(24, 12, 24, 16))
        self.actions = actions
        self.open_files = open_files
        self.open_device = open_device
        self.request_refresh = request_refresh
        self._current: Mapping[str, object] = {}
        self._selected_device_id: str | None = None
        self._render_key: tuple[object, ...] | None = None
        self._advanced_open = False
        self._sound_job_id: str | None = None
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        self._message = ttk.Label(
            self,
            text="Le contrôleur reste fermé jusqu'à une action explicite.",
            style="ScreenMeta.TLabel",
        )
        self._message.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        self._scroll = ScrollableFrame(self)
        self._scroll.grid(row=1, column=0, sticky="nsew")
        self._card = Card(self._scroll.content, padding=(20, 14))
        self._card.grid(row=0, column=0, sticky="nsew")
        self._scroll.content.columnconfigure(0, weight=1)
        self._card.columnconfigure(0, weight=1)
        ttk.Label(self._card, text="CONTRÔLEUR", style="CardMeta.TLabel").grid(
            row=0, column=0, sticky="w"
        )
        self._name = ttk.Label(
            self._card,
            text="Raspberry Pi Pico 2 W",
            style="CardTitle.TLabel",
            font=("TkDefaultFont", 20, "bold"),
        )
        self._name.grid(row=1, column=0, sticky="w", pady=(9, 3))
        self._badge = StatusBadge(self._card, "UNAVAILABLE", "HORS LIGNE")
        self._badge.grid(row=1, column=1, sticky="e")
        self._summary = ttk.Label(
            self._card,
            style="Body.TLabel",
            justify="left",
            wraplength=780,
        )
        self._summary.grid(row=2, column=0, columnspan=2, sticky="w", pady=(6, 8))
        ttk.Label(self._card, text="MODULES", style="CardMeta.TLabel").grid(
            row=3, column=0, columnspan=2, sticky="w", pady=(5, 5)
        )
        self._modules = ttk.Frame(self._card, style="Surface.TFrame")
        self._modules.grid(row=4, column=0, columnspan=2, sticky="ew")
        self._actions = ttk.Frame(self._card, style="Surface.TFrame")
        self._actions.grid(row=5, column=0, columnspan=2, sticky="ew", pady=(14, 0))
        self._advanced = ttk.Frame(
            self._card,
            style="Surface.TFrame",
            padding=(0, 12, 0, 0),
        )
        self._advanced.grid(row=6, column=0, columnspan=2, sticky="ew")
        self._advanced.grid_remove()

    def render(self, snapshot: UISnapshot) -> None:
        current = next(
            (
                item
                for item in snapshot.microcontrol.controllers
                if str(item.get("device_id") or "") == self._selected_device_id
            ),
            snapshot.microcontrol.current,
        )
        key = tuple(sorted((str(k), repr(v)) for k, v in current.items()))
        if key != self._render_key:
            self._render_key = key
            self._current = current
            self._show_current(current)
        # A tone job can fail without changing the controller inventory. Do not
        # let the inventory render cache hide its terminal error from the user.
        if self._sound_job_id:
            job = next((job for job in snapshot.jobs if job.identifier == self._sound_job_id), None)
            if job is not None:
                if job.state == "SUCCEEDED":
                    text = f"Commande sonore exécutée · {UI_TONE_HZ} Hz, {UI_TONE_MS} ms."
                elif job.state in {"QUEUED", "RUNNING"}:
                    text = "Test du son en cours…"
                else:
                    text = f"Test du son échoué · {job.error or job.visual.label}"
                self._message.configure(text=text)

    def select_device(self, identifier: str) -> None:
        self._selected_device_id = identifier
        if str(self._current.get("device_id") or "") == identifier:
            return
        self._message.configure(text="Contrôleur sélectionné depuis Appareils")

    def _show_current(self, current: Mapping[str, object]) -> None:
        name = str(current.get("name") or "Raspberry Pi Pico 2 W")
        connected = bool(current.get("connected", False))
        validated = bool(current.get("validated", False))
        controller_ready = bool(current.get("controller_ready", False))
        self._name.configure(text=name)
        badge_state = "AVAILABLE" if controller_ready else "UNKNOWN" if connected else "UNAVAILABLE"
        badge_text = "PRÊT" if controller_ready else "À CONNECTER" if connected else "DÉBRANCHÉ"
        if connected and not controller_ready and current.get("state") in {"ERROR", "INCOMPATIBLE"}:
            badge_state, badge_text = "ERROR", "À VÉRIFIER"
        self._badge.set_status(badge_state, badge_text)
        connection = str(current.get("connection") or "Aucune")
        health = str(current.get("health") or "Non connecté")
        self._summary.configure(
            text=f"{connection} · {health}"
        )
        capabilities = tuple(str(value) for value in _sequence(current.get("capabilities")))
        can_reconnect = "reconnect" in capabilities
        clear_children(self._modules)
        for index, raw_module in enumerate(_mapping_sequence(current.get("modules"))):
            if raw_module.get("id") not in {"system", "status_led", "buzzer"}:
                continue  # All modules remain available in Details.
            name = str(raw_module.get("name") or "Module")
            module_state = str(raw_module.get("state") or "UNAVAILABLE").upper()
            detail = str(raw_module.get("detail") or "")
            ttk.Label(
                self._modules,
                text=f"• {name}",
                style="Body.TLabel",
            ).grid(row=index, column=0, sticky="w", pady=1)
            visual_state = (
                "AVAILABLE"
                if module_state in {"AVAILABLE", "READY"}
                else "UNKNOWN"
                if module_state in {"MAINTENANCE", "CANDIDATE", "DETECTED"}
                else "UNAVAILABLE"
            )
            StatusBadge(
                self._modules,
                visual_state,
                _module_state_label(module_state),
            ).grid(row=index, column=1, sticky="e", padx=(12, 6), pady=1)
            ttk.Label(
                self._modules,
                text=detail,
                style="Muted.TLabel",
            ).grid(row=index, column=2, sticky="w", pady=1)
        self._modules.columnconfigure(2, weight=1)
        clear_children(self._actions)
        identifier = str(current.get("device_id") or "")
        ui_state = microcontrol_ui_state(current, advanced=self._advanced_open)
        if connected and not controller_ready and identifier:
            ttk.Button(self._actions, text="Connecter le Pico", style="Accent.TButton",
                       command=lambda: self._connect_controller(identifier)).pack(side="left", padx=(0, 6))
        hardware_test = ttk.Button(
            self._actions,
            text="Tester la LED",
            style="Touch.TButton",
            command=lambda: self._hardware_test(identifier),
        )
        hardware_test.pack(side="left", padx=(0, 6))
        if "hardware_test" not in ui_state.primary_actions:
            hardware_test.state(("disabled",))
        if controller_ready and "buzzer" in capabilities:
            sound_test = ttk.Button(self._actions, text="Tester le son", style="Touch.TButton",
                                    command=lambda: self._buzzer_test(identifier))
            sound_test._osyn_explicit_sound = True
            sound_test.pack(side="left", padx=(0, 6))
        restart = ttk.Button(
            self._actions,
            text="Redémarrer",
            style="Touch.TButton",
            command=lambda: self._restart_controller(identifier),
        )
        restart.pack(side="left", padx=(0, 6))
        if "restart" not in ui_state.primary_actions:
            restart.state(("disabled",))
        ttk.Button(
            self._actions,
            text="Détails",
            style="Touch.TButton",
            command=self._show_details,
        ).pack(side="left", padx=(0, 6))
        ttk.Button(
            self._actions,
            text="Maintenance",
            style="Active.Touch.TButton" if self._advanced_open else "Touch.TButton",
            command=self._toggle_advanced,
        ).pack(side="left")
        self._render_advanced(
            identifier,
            connected,
            validated,
            controller_ready,
            can_reconnect,
        )
        self._scroll.refresh_input_bindings()
        self._message.configure(
            text=(
                "Contrôleur OSYN prêt · commandes matérielles structurées disponibles."
                if controller_ready
                else "Maintenance disponible · connectez le firmware OSYN pour utiliser les commandes."
                if validated
                else "Pico détecté · touchez Connecter le Pico pour vérifier son firmware."
                if connected
                else "Branchez le Pico avec un câble USB de données pour utiliser ses fonctions."
            )
        )

    def _render_advanced(
        self,
        identifier: str,
        connected: bool,
        validated: bool,
        controller_ready: bool,
        can_reconnect: bool,
    ) -> None:
        clear_children(self._advanced)
        if not self._advanced_open:
            self._advanced.grid_remove()
            return
        self._advanced.grid()
        ttk.Label(
            self._advanced,
            text="MAINTENANCE / DÉVELOPPEUR",
            style="CardMeta.TLabel",
        ).grid(row=0, column=0, columnspan=4, sticky="w", pady=(0, 5))
        buttons: list[tuple[str, Callable[[], None]]] = []
        if identifier and connected and not controller_ready:
            buttons.append(
                ("Détecter firmware OSYN", lambda: self._connect_controller(identifier))
            )
        if identifier and connected and not validated and can_reconnect:
            buttons.append(("Valider MicroPython", lambda: self._reconnect(identifier)))
        if identifier and validated:
            buttons.extend(
                (
                    ("Fichiers appareil", lambda: self.open_files(identifier)),
                    ("Relancer contrôleur", lambda: self._recover_controller(identifier)),
                )
            )
        if identifier:
            buttons.append(("Appareils / console", lambda: self.open_device(identifier)))
        buttons.append(("Diagnostics développeur", self._show_diagnostics))
        for index, (label, command) in enumerate(buttons):
            column = index % 4
            row = 1 + index // 4
            self._advanced.columnconfigure(column, weight=1, uniform="maintenance")
            ttk.Button(
                self._advanced,
                text=label,
                style="Touch.TButton",
                command=command,
            ).grid(
                row=row,
                column=column,
                sticky="ew",
                padx=(0 if column == 0 else 3, 0),
                pady=(0 if row == 1 else 4, 0),
            )

    def _toggle_advanced(self) -> None:
        self._advanced_open = not self._advanced_open
        self._render_key = None
        self._show_current(self._current)

    def _reconnect(self, identifier: str) -> None:
        if self.actions is None:
            return
        try:
            result = self.actions.reconnect(identifier)
            self._message.configure(text=f"Validation en cours · #{result.id[:8].upper()}")
            if self.request_refresh is not None:
                self.request_refresh()
        except Exception as exc:
            self._message.configure(text=f"Connexion impossible · {exc}")

    def _connect_controller(self, identifier: str) -> None:
        if self.actions is None:
            return
        try:
            result = self.actions.connect_controller(identifier)
            self._message.configure(text="Vérification du firmware OSYN…")
            if self.request_refresh is not None:
                self.request_refresh()
        except Exception as exc:
            self._message.configure(text=f"Firmware OSYN indisponible · {exc}")

    def _hardware_test(self, identifier: str) -> None:
        if self.actions is None or not identifier:
            return
        try:
            result = self.actions.hardware_test(identifier)
            self._message.configure(text=f"Test LED soumis · #{result.id[:8].upper()}")
            if self.request_refresh is not None:
                self.request_refresh()
        except Exception as exc:
            self._message.configure(text=f"Test matériel impossible · {exc}")

    def _buzzer_test(self, identifier: str) -> None:
        if self.actions is None:
            return
        try:
            job = self.actions.buzzer_test(identifier, UI_TONE_HZ, UI_TONE_MS)
            self._sound_job_id = job.id
            self._message.configure(text="Test du son tactile envoyé · écoutez le bip bref.")
            if self.request_refresh is not None:
                self.request_refresh()
        except Exception as exc:
            self._message.configure(text=f"Son indisponible · {exc}")

    def _recover_controller(self, identifier: str) -> None:
        if self.actions is None or not identifier:
            return
        try:
            result = self.actions.recover_controller(identifier)
            self._message.configure(text=f"Relance maintenance soumise · #{result.id[:8].upper()}")
            if self.request_refresh is not None:
                self.request_refresh()
        except Exception as exc:
            self._message.configure(text=f"Relance impossible · {exc}")

    def _restart_controller(self, identifier: str) -> None:
        if self.actions is None or not identifier:
            return
        if not messagebox.askyesno(
            "Redémarrer le contrôleur ?",
            "Le Pico sera momentanément indisponible puis devra se reconnecter.",
            parent=self,
        ):
            return
        try:
            result = self.actions.restart_controller(identifier)
            self._message.configure(text=f"Redémarrage soumis · #{result.id[:8].upper()}")
            if self.request_refresh is not None:
                self.request_refresh()
        except Exception as exc:
            self._message.configure(text=f"Redémarrage impossible · {exc}")

    def _show_details(self) -> None:
        module_rows = tuple(
            (
                str(item.get("name") or "Module"),
                f"{_module_state_label(str(item.get('state') or 'UNAVAILABLE'))} · {item.get('detail') or ''}",
            )
            for item in _mapping_sequence(self._current.get("modules"))
        ) or (("Modules", "Aucun module déclaré"),)
        DetailsDialog.show(
            self,
            str(self._current.get("name") or "Microcontrol"),
            "État du contrôleur OSYN",
            (
                (
                    "Contrôleur",
                    (
                        ("Connexion", self._current.get("connection")),
                        ("Firmware", self._current.get("firmware")),
                        ("État", self._current.get("health")),
                    ),
                ),
                ("Modules", module_rows),
            ),
        )

    def _show_diagnostics(self) -> None:
        diagnostics = _mapping(self._current.get("diagnostics"))
        protocol_rows = tuple(
            (str(key).replace("_", " ").title(), value)
            for key, value in diagnostics.items()
        ) or (("État", "Aucune donnée matérielle"),)
        DetailsDialog.show(
            self,
            str(self._current.get("name") or "Microcontrol"),
            "Diagnostics avancés · valeurs absentes tant qu'elles ne sont pas validées",
            (
                ("Contrôleur", protocol_rows),
                (
                    "Protocole OSYN",
                    (
                        ("Version", 1),
                        ("État", self._current.get("state") or "Non validé"),
                        ("Commandes", "Système · LED · son tactile selon les capacités validées"),
                    ),
                ),
            ),
        )


class WirelessScreen(ttk.Frame):
    def __init__(self, parent) -> None:
        super().__init__(parent, style="Root.TFrame", padding=(20, 8, 20, 12))
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        ttk.Label(
            self,
            text="Centre de signaux · uniquement pour vos équipements ou ceux que vous êtes autorisé à tester",
            style="ScreenMeta.TLabel",
        ).grid(row=0, column=0, sticky="ew", pady=(0, 7))
        self._scroll = ScrollableFrame(self)
        self._scroll.grid(row=1, column=0, sticky="nsew")
        self._key: tuple[object, ...] | None = None

    def render(self, snapshot: UISnapshot) -> None:
        key = tuple(
            (item.identifier, item.state, item.actions, item.device_ids)
            for item in snapshot.wireless.backends
        )
        if key == self._key:
            return
        self._key = key
        clear_children(self._scroll.content)
        for index, backend in enumerate(snapshot.wireless.backends):
            card = Card(self._scroll.content, padding=(16, 12))
            card.grid(
                row=index // 2,
                column=index % 2,
                sticky="nsew",
                padx=(0, 5) if index % 2 == 0 else (5, 0),
                pady=(0, 8),
            )
            self._scroll.content.columnconfigure(index % 2, weight=1, uniform="wireless")
            card.columnconfigure(0, weight=1)
            ttk.Label(card, text=backend.family.upper(), style="CardMeta.TLabel").grid(
                row=0, column=0, sticky="w"
            )
            ttk.Label(card, text=backend.name, style="CardTitle.TLabel").grid(
                row=1, column=0, sticky="w", pady=(5, 0)
            )
            StatusBadge(card, backend.state).grid(row=0, column=1, rowspan=2, sticky="e")
            ttk.Label(
                card,
                text=backend.description,
                style="Body.TLabel",
                wraplength=390,
                justify="left",
            ).grid(row=2, column=0, columnspan=2, sticky="w", pady=(8, 7))
            availability = (
                "Actions : " + " · ".join(backend.actions)
                if backend.available and backend.actions
                else "Module indisponible · branchez un module compatible pour activer ses fonctions."
            )
            ttk.Label(card, text=availability, style="Muted.TLabel", wraplength=390).grid(
                row=3, column=0, columnspan=2, sticky="w"
            )
        self._scroll.refresh_input_bindings()


class MoreScreen(ttk.Frame):
    def __init__(self, parent, navigate: Callable[[str], None]) -> None:
        super().__init__(parent, style="Root.TFrame", padding=(28, 22))
        self.columnconfigure((0, 1, 2), weight=1, uniform="more")
        self.rowconfigure(0, weight=1)
        items = (
            ("Signaux radio", "Modules radio, infrarouge et autres signaux.", "wireless"),
            ("Contrôleur Pico", "Connexion du Pico, tests et son tactile.", "microcontrol"),
            ("Réglages", "Apparence, horloge et son tactile.", "settings"),
        )
        for index, (title, text, target) in enumerate(items):
            card = Card(self, padding=(22, 20))
            card.grid(row=0, column=index, sticky="nsew", padx=6)
            card.columnconfigure(0, weight=1)
            ttk.Label(card, text=title, style="CardTitle.TLabel", font=("TkDefaultFont", 17, "bold")).grid(
                row=0, column=0, sticky="w"
            )
            ttk.Label(card, text=text, style="Body.TLabel", wraplength=230).grid(
                row=1, column=0, sticky="w", pady=(10, 18)
            )
            ttk.Button(
                card,
                text="Ouvrir",
                style="Accent.TButton",
                command=lambda value=target: navigate(value),
            ).grid(row=2, column=0, sticky="ew")

    def render(self, _snapshot: UISnapshot) -> None:
        return


def _mapping(value: object) -> Mapping[str, object]:
    return value if isinstance(value, Mapping) else {}


def _sequence(value: object) -> Sequence[object]:
    return value if isinstance(value, Sequence) and not isinstance(value, (str, bytes)) else ()


def _mapping_sequence(value: object) -> tuple[Mapping[str, object], ...]:
    return tuple(item for item in _sequence(value) if isinstance(item, Mapping))


def _module_state_label(value: str) -> str:
    return {
        "AVAILABLE": "DISPONIBLE",
        "READY": "PRÊT",
        "MAINTENANCE": "MAINTENANCE",
        "CANDIDATE": "À VALIDER",
        "DETECTED": "DÉTECTÉ",
        "OFFLINE": "HORS LIGNE",
        "UNAVAILABLE": "NON INSTALLÉ",
    }.get(value.upper(), value.upper())
