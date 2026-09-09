from __future__ import annotations

import tkinter as tk
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from app.devices.controller import DeviceActionController
from app.microcontrol.controller import MicrocontrolActionController
from app.ui.components import Card, DetailsDialog, EmptyState, ScrollableFrame, StatusBadge, clear_children
from app.ui.device_viewmodels import DeviceCenterView, DeviceView
from app.ui.usb_viewmodels import USBCenterView
from app.ui.viewmodels import UISnapshot
from app.usb.controller import USBActionController
from app.usb.serial_session import COMMON_BAUD_RATES


ACTION_LABELS = {
    "open": "Ouvrir",
    "details": "Détails",
    "microcontrol": "Contrôleur Pico",
    "send_python": "Envoyer un .py",
    "send_files": "Envoyer un fichier",
    "run_python": "Exécuter un .py",
    "reconnect": "Reconnecter",
    "serial_console": "Console série",
}

CAPABILITY_LABELS = {
    "local_filesystem": "Fichiers locaux",
    "remote_filesystem": "Fichiers appareil",
    "serial_console": "Série",
    "microcontrol_candidate": "Contrôleur détecté",
    "microcontrol": "MicroPython prêt",
    "buzzer": "Son tactile",
    "file_transfer": "Transfert",
    "python_transfer": "Python",
    "run_python": "Exécution explicite",
    "proxmark_candidate": "Proxmark détecté",
}


class DevicesScreen(ttk.Frame):
    """Beginner-first device center with the existing serial console in details."""

    def __init__(
        self,
        parent,
        usb_actions: USBActionController | None,
        *,
        device_actions: DeviceActionController | None = None,
        microcontrol_actions: MicrocontrolActionController | None = None,
        open_device_files: Callable[[str], None],
        open_microcontrol: Callable[[str], None] | None = None,
        request_refresh: Callable[[], bool] | None = None,
    ) -> None:
        super().__init__(parent, style="Root.TFrame", padding=(20, 7, 20, 12))
        self.usb_actions = usb_actions
        self.device_actions = device_actions
        self.microcontrol_actions = microcontrol_actions
        self.open_device_files = open_device_files
        self.open_microcontrol = open_microcontrol
        self.request_refresh = request_refresh
        self._usb: USBCenterView | None = None
        self._devices: DeviceCenterView | None = None
        self._selected_device: DeviceView | None = None
        self._last_job_id: str | None = None
        self._mode = "devices"
        self._render_key: tuple[object, ...] | None = None
        self._pending_open_device: str | None = None
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        header = ttk.Frame(self, style="Root.TFrame")
        header.grid(row=0, column=0, sticky="ew", pady=(0, 5))
        header.columnconfigure(0, weight=1)
        self._message = ttk.Label(
            header,
            text="Les appareils apparaissent automatiquement, sans être ouverts.",
            style="ScreenMeta.TLabel",
        )
        self._message.grid(row=0, column=0, sticky="ew")
        ttk.Button(
            header,
            text="Actualiser",
            style="Touch.TButton",
            command=self._manual_refresh,
        ).grid(row=0, column=1, padx=(8, 0))
        self._device_panel = ttk.Frame(self, style="Root.TFrame")
        self._device_panel.grid(row=1, column=0, sticky="nsew")
        self._device_panel.rowconfigure(0, weight=1)
        self._device_panel.columnconfigure(0, weight=1)
        self._scroll = ScrollableFrame(self._device_panel)
        self._scroll.grid(row=0, column=0, sticky="nsew")
        self._serial_panel = self._build_serial_panel()
        self._serial_panel.grid(row=1, column=0, sticky="nsew")
        self._serial_panel.grid_remove()

    def open_device(self, identifier: str) -> None:
        self._pending_open_device = identifier
        if self._devices is not None:
            device = self._devices.find(identifier)
            if device is not None:
                self._pending_open_device = None
                self._message.configure(text=f"{device.name} · actions disponibles ci-dessous")

    def render(self, snapshot: UISnapshot) -> None:
        self._usb = snapshot.usb
        self._devices = snapshot.devices
        if self._last_job_id is not None:
            current = next(
                (job for job in snapshot.jobs if job.identifier == self._last_job_id),
                None,
            )
            if current is None or current.state not in {"RUNNING", "QUEUED"}:
                self._last_job_id = None
        if self._mode == "serial":
            self._render_serial(snapshot.usb)
            return
        render_key = (snapshot.devices.revision, snapshot.usb.errors)
        if render_key != self._render_key:
            self._render_key = render_key
            self._render_devices(snapshot.devices, snapshot.usb)

    def _render_devices(self, center: DeviceCenterView, usb: USBCenterView) -> None:
        clear_children(self._scroll.content)
        if usb.errors:
            self._message.configure(text=" · ".join(usb.errors[:2]))
        else:
            self._message.configure(
                text=f"{len(center.devices)} appareil(s) connecté(s) · détection passive par événements"
            )
        if not center.devices:
            EmptyState(
                self._scroll.content,
                "Aucun appareil connecté",
                "Branchez un appareil. OSYN l'identifiera sans ouvrir de port ni exécuter de commande.",
            ).pack(fill="x")
            self._scroll.refresh_input_bindings()
            return
        pending = self._pending_open_device
        for device in center.devices:
            card = self._device_card(device)
            card.pack(fill="x", pady=(0, 7))
            if pending == device.identifier:
                self._message.configure(text=f"{device.name} · sélectionné depuis la notification")
                self._pending_open_device = None
        self._scroll.refresh_input_bindings()

    def _device_card(self, device: DeviceView) -> Card:
        card = Card(self._scroll.content, padding=(14, 10))
        card.columnconfigure(0, weight=1)
        ttk.Label(card, text=device.name, style="CardTitle.TLabel").grid(
            row=0, column=0, sticky="w"
        )
        state_label = {
            "READY": "PRÊT",
            "CANDIDATE": "DÉTECTÉ",
            "CONNECTED": "CONNECTÉ",
        }.get(device.state, device.state)
        StatusBadge(card, device.state, state_label).grid(row=0, column=1, sticky="e")
        badges = tuple(
            CAPABILITY_LABELS[value]
            for value in device.capabilities
            if value in CAPABILITY_LABELS
        )
        ttk.Label(
            card,
            text=f"{device.connection} · {' · '.join(badges) if badges else 'Informations uniquement'}",
            style="Muted.TLabel",
        ).grid(row=1, column=0, columnspan=2, sticky="w", pady=(4, 7))
        actions = ttk.Frame(card, style="Surface.TFrame")
        actions.grid(row=2, column=0, columnspan=2, sticky="ew")
        for index, action in enumerate(device.actions):
            column = index % 4
            row = index // 4
            actions.columnconfigure(column, weight=1, uniform="device-actions")
            ttk.Button(
                actions,
                text=ACTION_LABELS.get(action, action),
                style="Accent.TButton" if index == 0 and action != "details" else "Touch.TButton",
                command=lambda selected=action, item=device: self._invoke_device_action(item, selected),
            ).grid(
                row=row,
                column=column,
                sticky="ew",
                padx=(0 if column == 0 else 3, 3 if column < 3 else 0),
                pady=(0 if row == 0 else 4, 0),
            )
        return card

    def _invoke_device_action(self, device: DeviceView, action: str) -> None:
        if action == "details":
            self._details(device)
        elif action == "open":
            self.open_device_files(device.identifier)
        elif action == "serial_console":
            self._open_serial(device)
        elif action == "microcontrol" and self.open_microcontrol is not None:
            self.open_microcontrol(device.identifier)
        elif action == "reconnect" and self.microcontrol_actions is not None:
            self._call(lambda: self.microcontrol_actions.reconnect(device.identifier))
        elif action in {"send_python", "send_files", "run_python"}:
            self._choose_transfer(device, action)

    def _choose_transfer(self, device: DeviceView, action: str) -> None:
        if self.device_actions is None:
            return
        python_only = action in {"send_python", "run_python"}
        selected = filedialog.askopenfilename(
            title=ACTION_LABELS[action],
            initialdir=str(Path.home()),
            filetypes=(("Python", "*.py"),) if python_only else (("Tous les fichiers", "*.*"),),
        )
        if not selected:
            return
        if action == "run_python":
            if not messagebox.askyesno(
                "Exécuter sur le contrôleur ?",
                "Le code sélectionné sera exécuté explicitement sur cet appareil. Continuer ?",
                parent=self,
            ):
                return
            self._call(lambda: self.device_actions.run_python(device.identifier, selected))
        elif action == "send_python":
            self._call(lambda: self.device_actions.send_python(device.identifier, selected))
        else:
            self._call(
                lambda: self.device_actions.send_file(
                    device.identifier,
                    selected,
                    f"/{Path(selected).name}",
                )
            )

    def _details(self, device: DeviceView) -> None:
        metadata = device.metadata
        interfaces = tuple(
            (
                str(item.get("name") or "Interface"),
                f"classe {_hex(item.get('class'))}/{_hex(item.get('subclass'))}/{_hex(item.get('protocol'))} · {item.get('driver') or '—'}",
            )
            for item in _mappings(metadata.get("interfaces"))
        ) or (("Interfaces", "—"),)
        DetailsDialog.show(
            self,
            device.name,
            f"{device.connection} · {device.state}",
            (
                (
                    "Appareil",
                    (
                        ("Fabricant", device.manufacturer),
                        ("Produit", device.product),
                        ("Numéro de série", device.serial_number),
                        ("Identité OSYN", device.identifier),
                        ("État", device.state),
                        ("Capacités", device.capabilities),
                        ("Actions", device.actions),
                    ),
                ),
                (
                    "USB · avancé",
                    (
                        ("VID:PID", f"{metadata.get('vendor_id_hex', '????')}:{metadata.get('product_id_hex', '????')}"),
                        ("Bus:périphérique", f"{metadata.get('bus_number', '—')}:{metadata.get('device_number', '—')}"),
                        ("Classe", _hex(metadata.get("class"))),
                        ("Sous-classe", _hex(metadata.get("subclass"))),
                        ("Protocole", _hex(metadata.get("protocol"))),
                        ("Chemin sysfs", metadata.get("sysfs_path")),
                        ("Nœuds /dev", metadata.get("device_nodes")),
                        ("Ports série", device.serial_ports),
                        ("Stockage bloc", metadata.get("block_devices")),
                        ("Montages", device.mount_points),
                        ("Handlers", metadata.get("handlers")),
                    ),
                ),
                ("Interfaces", interfaces),
            ),
        )

    def _manual_refresh(self) -> None:
        accepted = self.usb_actions.refresh_devices() if self.usb_actions else False
        self._message.configure(
            text="Actualisation des appareils en arrière-plan…" if accepted else "Actualisation déjà en cours"
        )
        if self.request_refresh is not None:
            self.request_refresh()

    def _build_serial_panel(self) -> ttk.Frame:
        panel = ttk.Frame(self, style="Root.TFrame")
        panel.columnconfigure(0, weight=1)
        panel.rowconfigure(2, weight=1)
        controls = ttk.Frame(panel, style="Root.TFrame")
        controls.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        ttk.Button(
            controls, text="← Appareils", style="Touch.TButton", command=self._back_to_devices
        ).pack(side="left", padx=(0, 6))
        self._port = ttk.Combobox(controls, state="readonly", width=18)
        self._port.pack(side="left", padx=3, ipady=5)
        self._baud = ttk.Combobox(
            controls,
            state="readonly",
            width=10,
            values=tuple(str(value) for value in COMMON_BAUD_RATES),
        )
        self._baud.set("115200")
        self._baud.pack(side="left", padx=3, ipady=5)
        self._format = ttk.Combobox(
            controls,
            state="readonly",
            width=7,
            values=("8N1", "8E1", "8O1", "7E1", "8N2"),
        )
        self._format.set("8N1")
        self._format.pack(side="left", padx=3, ipady=5)
        self._connect = ttk.Button(
            controls, text="Connecter", style="Accent.TButton", command=self._toggle_connection
        )
        self._connect.pack(side="left", padx=3)
        self._cancel = ttk.Button(
            controls, text="Annuler", style="Touch.TButton", command=self._cancel_job
        )
        self._cancel.pack(side="left", padx=3)
        transmit = ttk.Frame(panel, style="Root.TFrame")
        transmit.grid(row=1, column=0, sticky="ew", pady=(0, 6))
        transmit.columnconfigure(0, weight=1)
        self._input = ttk.Entry(transmit, font=("TkDefaultFont", 11))
        self._input.grid(row=0, column=0, sticky="ew", ipady=7)
        self._send_text = ttk.Button(
            transmit, text="Envoyer texte", style="Touch.TButton", command=self._transmit_text
        )
        self._send_text.grid(row=0, column=1, padx=(6, 0))
        self._send_hex = ttk.Button(
            transmit, text="Envoyer hex", style="Touch.TButton", command=self._transmit_hex
        )
        self._send_hex.grid(row=0, column=2, padx=(6, 0))
        ttk.Button(
            transmit, text="Effacer", style="Touch.TButton", command=self._clear_console
        ).grid(row=0, column=3, padx=(6, 0))
        console_frame = ttk.Frame(panel, style="Code.TFrame", padding=(1, 1))
        console_frame.grid(row=2, column=0, sticky="nsew")
        console_frame.rowconfigure(0, weight=1)
        console_frame.columnconfigure(0, weight=1)
        self._console = tk.Text(
            console_frame,
            relief="flat",
            highlightthickness=1,
            wrap="word",
            font=("TkFixedFont", 10),
            padx=10,
            pady=8,
            takefocus=True,
        )
        console_scroll = ttk.Scrollbar(
            console_frame,
            orient="vertical",
            command=self._console.yview,
            style="OSYN.Vertical.TScrollbar",
        )
        self._console.configure(yscrollcommand=console_scroll.set, state="disabled")
        self._console.grid(row=0, column=0, sticky="nsew")
        console_scroll.grid(row=0, column=1, sticky="ns")
        return panel

    def _open_serial(self, device: DeviceView) -> None:
        if not device.serial_ports:
            return
        self._selected_device = device
        self._port.configure(values=device.serial_ports)
        self._port.set(device.serial_ports[0])
        self._mode = "serial"
        self._device_panel.grid_remove()
        self._serial_panel.grid()
        if self._usb is not None:
            self._render_serial(self._usb)

    def _back_to_devices(self) -> None:
        self._mode = "devices"
        self._serial_panel.grid_remove()
        self._device_panel.grid()
        self._render_key = None
        if self._devices is not None and self._usb is not None:
            self._render_devices(self._devices, self._usb)

    def _render_serial(self, view: USBCenterView) -> None:
        serial = view.serial
        selected_ports = self._selected_device.serial_ports if self._selected_device else ()
        if selected_ports:
            self._port.configure(values=selected_ports)
            if not self._port.get():
                self._port.set(selected_ports[0])
        self._connect.configure(text="Déconnecter" if serial.connected else "Connecter")
        enabled = serial.connected
        for button in (self._send_text, self._send_hex):
            button.state(("!disabled",) if enabled else ("disabled",))
        self._cancel.state(("!disabled",) if self._last_job_id else ("disabled",))
        state = "CONNECTÉ" if serial.connected else "DÉCONNECTÉ"
        message = f"{state} · {serial.port or self._port.get()} · {serial.buffer_bytes}/{serial.max_rx_bytes} octets"
        if serial.error:
            message = f"{message} · {serial.error}"
        self._message.configure(text=message)
        lines = []
        for record in serial.records:
            visible = record.text.replace("\r", "\\r").replace("\n", "\\n")
            lines.append(
                f"{record.timestamp} {record.direction} {record.size:>4} B  {visible}\n"
                f"    HEX {record.hex_data}"
            )
        content = "\n".join(lines)
        self._console.configure(state="normal")
        if self._console.get("1.0", "end-1c") != content:
            self._console.delete("1.0", "end")
            self._console.insert("1.0", content)
            self._console.see("end")
        self._console.configure(state="disabled")

    def _toggle_connection(self) -> None:
        if self.usb_actions is None or self._usb is None:
            return
        if self._usb.serial.connected:
            self._call(self.usb_actions.disconnect_serial)
            return
        port = self._port.get()
        if not port:
            self._message.configure(text="Aucun port série exposé")
            return
        word_format = self._format.get() or "8N1"
        self._call(
            lambda: self.usb_actions.connect_serial(
                port=port,
                baudrate=int(self._baud.get() or "115200"),
                bytesize=int(word_format[0]),
                parity=word_format[1],
                stopbits=float(word_format[2]),
            )
        )

    def _transmit_text(self) -> None:
        if self.usb_actions is not None and self._input.get():
            self._call(lambda: self.usb_actions.send_text(self._input.get()))

    def _transmit_hex(self) -> None:
        if self.usb_actions is not None and self._input.get():
            self._call(lambda: self.usb_actions.send_hex(self._input.get()))

    def _clear_console(self) -> None:
        if self.usb_actions is not None:
            self.usb_actions.clear_console()
            if self.request_refresh is not None:
                self.request_refresh()

    def _cancel_job(self) -> None:
        if self.usb_actions is not None and self._last_job_id is not None:
            try:
                self.usb_actions.cancel(self._last_job_id)
            except Exception as exc:
                self._message.configure(text=f"Échec annulation · {exc}")
            if self.request_refresh is not None:
                self.request_refresh()

    def _call(self, action: Callable[[], object]) -> None:
        try:
            result = action()
            identifier = getattr(result, "id", None)
            self._last_job_id = str(identifier) if identifier else None
            if self._last_job_id:
                self._message.configure(text=f"Action soumise · #{self._last_job_id[:8].upper()}")
            if self.request_refresh is not None:
                self.request_refresh()
        except Exception as exc:
            self._message.configure(text=f"Échec · {exc}")


# Public compatibility for existing imports; the visible section is Appareils.
USBScreen = DevicesScreen


def _mappings(value: object) -> tuple[Mapping[str, object], ...]:
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes)):
        return ()
    return tuple(item for item in value if isinstance(item, Mapping))


def _hex(value: object) -> str:
    if value is None or isinstance(value, bool):
        return "—"
    try:
        return f"0x{int(value):02X}"
    except (TypeError, ValueError):
        return "—"
