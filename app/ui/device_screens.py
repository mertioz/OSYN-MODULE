from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from tkinter import ttk

from app.microcontrol.controller import MicrocontrolActionController
from app.microcontrol.models import microcontrol_ui_state
from app.ui.components import Card, DetailsDialog, ScrollableFrame, StatusBadge, clear_children
from app.ui.viewmodels import UISnapshot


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
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        self._message = ttk.Label(
            self,
            text="Le contrôleur reste fermé jusqu'à une action explicite.",
            style="ScreenMeta.TLabel",
        )
        self._message.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        self._card = Card(self, padding=(26, 22))
        self._card.grid(row=1, column=0, sticky="nsew")
        self._card.columnconfigure(0, weight=1)
        ttk.Label(self._card, text="CONTRÔLEUR", style="CardMeta.TLabel").grid(
            row=0, column=0, sticky="w"
        )
        self._name = ttk.Label(
            self._card,
            text="Raspberry Pi Pico 2 W",
            style="CardTitle.TLabel",
            font=("TkDefaultFont", 22, "bold"),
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
        self._summary.grid(row=2, column=0, columnspan=2, sticky="w", pady=(10, 12))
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
        if key == self._render_key:
            return
        self._render_key = key
        self._current = current
        self._show_current(current)

    def select_device(self, identifier: str) -> None:
        self._selected_device_id = identifier
        if str(self._current.get("device_id") or "") == identifier:
            return
        self._message.configure(text="Contrôleur sélectionné depuis Appareils")

    def _show_current(self, current: Mapping[str, object]) -> None:
        name = str(current.get("name") or "Raspberry Pi Pico 2 W")
        connected = bool(current.get("connected", False))
        validated = bool(current.get("validated", False))
        self._name.configure(text=name)
        badge_state = "AVAILABLE" if connected else "UNAVAILABLE"
        badge_text = "CONNECTÉ" if connected else "HORS LIGNE"
        self._badge.set_status(badge_state, badge_text)
        firmware = str(current.get("firmware") or "Indisponible")
        connection = str(current.get("connection") or "Aucune")
        health = str(current.get("health") or "Non connecté")
        self._summary.configure(
            text=f"Connexion : {connection}\nFirmware : {firmware}\nÉtat : {health}"
        )
        capabilities = tuple(str(value) for value in _sequence(current.get("capabilities")))
        can_reconnect = "reconnect" in capabilities
        clear_children(self._modules)
        for index, raw_module in enumerate(_mapping_sequence(current.get("modules"))):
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
        hardware_test = ttk.Button(
            self._actions,
            text="Test matériel",
            style="Accent.TButton",
        )
        hardware_test.pack(side="left", padx=(0, 6))
        if "hardware_test" not in ui_state.primary_actions:
            hardware_test.state(("disabled",))
        restart = ttk.Button(
            self._actions,
            text="Redémarrer",
            style="Touch.TButton",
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
        self._render_advanced(identifier, connected, validated, can_reconnect)
        self._message.configure(
            text=(
                "Contrôleur connecté · commandes matérielles indisponibles avant firmware OSYN."
                if validated
                else "Contrôleur détecté · aucune commande envoyée automatiquement."
                if connected
                else "Aucun contrôleur connecté. L'interface reste utilisable."
            )
        )

    def _render_advanced(
        self,
        identifier: str,
        connected: bool,
        validated: bool,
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
        ).pack(side="left", padx=(0, 10))
        if identifier and connected and not validated and can_reconnect:
            ttk.Button(
                self._advanced,
                text="Valider MicroPython",
                style="Touch.TButton",
                command=lambda: self._reconnect(identifier),
            ).pack(side="left", padx=(0, 5))
        if identifier and validated:
            ttk.Button(
                self._advanced,
                text="Fichiers appareil",
                style="Touch.TButton",
                command=lambda: self.open_files(identifier),
            ).pack(side="left", padx=(0, 5))
        if identifier:
            ttk.Button(
                self._advanced,
                text="Appareils / console",
                style="Touch.TButton",
                command=lambda: self.open_device(identifier),
            ).pack(side="left", padx=(0, 5))
        ttk.Button(
            self._advanced,
            text="Diagnostics développeur",
            style="Touch.TButton",
            command=self._show_diagnostics,
        ).pack(side="left")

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
                    "Protocole OSYN futur",
                    (
                        ("Version", 1),
                        ("État", "Architecture prête · firmware non validé"),
                        ("Commandes", "ping · get_info · get_health · get_capabilities · reboot · config get/set"),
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
                else "Matériel/backend non disponible · aucune action active"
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
            ("Wireless", "Signaux et matériels radio", "wireless"),
            ("Microcontrol", "Pico et futurs contrôleurs", "microcontrol"),
            ("Settings", "Apparence et préférences", "settings"),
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
