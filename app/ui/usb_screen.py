from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from tkinter import ttk

from app.ui.components import Card, DetailsDialog, EmptyState, ScrollableFrame, StatusBadge, clear_children
from app.ui.usb_viewmodels import USBCenterView, USBDeviceView
from app.ui.viewmodels import UISnapshot
from app.usb.controller import USBActionController
from app.usb.serial_session import COMMON_BAUD_RATES


class USBScreen(ttk.Frame):
    def __init__(
        self,
        parent,
        actions: USBActionController | None,
        *,
        open_files: Callable[[str], None],
        request_refresh: Callable[[], bool] | None = None,
    ) -> None:
        super().__init__(parent, style="Root.TFrame", padding=(20, 7, 20, 12))
        self.actions = actions
        self.open_files = open_files
        self.request_refresh = request_refresh
        self._view: USBCenterView | None = None
        self._selected_device: USBDeviceView | None = None
        self._last_job_id: str | None = None
        self._mode = "devices"
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        self._message = ttk.Label(self, text="Détection USB passive", style="ScreenMeta.TLabel")
        self._message.grid(row=0, column=0, sticky="ew", pady=(0, 5))
        self._device_panel = ttk.Frame(self, style="Root.TFrame")
        self._device_panel.grid(row=1, column=0, sticky="nsew")
        self._device_panel.rowconfigure(0, weight=1)
        self._device_panel.columnconfigure(0, weight=1)
        self._scroll = ScrollableFrame(self._device_panel)
        self._scroll.grid(row=0, column=0, sticky="nsew")
        self._serial_panel = self._build_serial_panel()
        self._serial_panel.grid(row=1, column=0, sticky="nsew")
        self._serial_panel.grid_remove()

    def render(self, snapshot: UISnapshot) -> None:
        self._view = snapshot.usb
        if self._last_job_id is not None:
            current = next(
                (job for job in snapshot.jobs if job.identifier == self._last_job_id),
                None,
            )
            if current is None or current.state not in {"RUNNING", "QUEUED"}:
                self._last_job_id = None
        if self._mode == "serial":
            self._render_serial(snapshot.usb)
        else:
            self._render_devices(snapshot.usb)

    def _render_devices(self, view: USBCenterView) -> None:
        clear_children(self._scroll.content)
        if view.errors:
            self._message.configure(text=" · ".join(view.errors[:2]))
        elif view.added:
            self._message.configure(text=f"Connecté · {len(view.added)} nouveau(x) périphérique(s)")
        elif view.removed:
            self._message.configure(text=f"Déconnecté · {len(view.removed)} périphérique(s)")
        else:
            self._message.configure(
                text=f"{len(view.devices)} périphérique(s) · actualisation automatique bornée"
            )
        if not view.devices:
            EmptyState(
                self._scroll.content,
                "Aucun périphérique USB",
                "Branchez un appareil : OSYN le détectera sans ouvrir de port.",
            ).pack(fill="x")
            self._scroll.refresh_input_bindings()
            return
        for device in view.devices:
            self._device_card(device).pack(fill="x", pady=(0, 7))
        self._scroll.refresh_input_bindings()

    def _device_card(self, device: USBDeviceView) -> Card:
        card = Card(self._scroll.content, padding=(14, 10))
        card.columnconfigure(0, weight=1)
        ttk.Label(card, text=device.name, style="CardTitle.TLabel").grid(
            row=0, column=0, sticky="w"
        )
        StatusBadge(
            card,
            "AVAILABLE" if device.connected else "UNAVAILABLE",
            "CONNECTÉ" if device.connected else "DÉCONNECTÉ",
        ).grid(row=0, column=1, padx=5)
        ttk.Button(
            card,
            text="Détails",
            style="Touch.TButton",
            command=lambda: self._details(device),
        ).grid(row=0, column=2, padx=(4, 0))
        if device.serial_ports:
            ttk.Button(
                card,
                text="Console série",
                style="Accent.TButton",
                command=lambda: self._open_serial(device),
            ).grid(row=0, column=3, padx=(4, 0))
        if device.mount_points:
            ttk.Button(
                card,
                text="Ouvrir dans Fichiers",
                style="Touch.TButton",
                command=lambda: self.open_files(device.mount_points[0]),
            ).grid(row=0, column=4, padx=(4, 0))
        capabilities = " · ".join(device.capabilities) or "UNSUPPORTED CONTROL"
        identity = f"{device.vendor_id}:{device.product_id} · bus {device.bus_device}"
        ttk.Label(
            card,
            text=f"{identity}\n{capabilities}",
            style="Muted.TLabel",
            justify="left",
        ).grid(row=1, column=0, columnspan=5, sticky="w", pady=(5, 0))
        return card

    def _details(self, device: USBDeviceView) -> None:
        interface_rows = tuple(
            (
                interface.name,
                f"#{interface.number} · classe {interface.class_code}/{interface.subclass_code}/{interface.protocol_code} · {interface.driver}",
            )
            for interface in device.interfaces
        ) or (("Interfaces", "—"),)
        DetailsDialog.show(
            self,
            device.name,
            f"{device.vendor_id}:{device.product_id} · {device.identifier}",
            (
                (
                    "Identité USB",
                    (
                        ("Fabricant", device.manufacturer),
                        ("Produit", device.product),
                        ("Numéro de série", device.serial_number),
                        ("Bus:périphérique", device.bus_device),
                        ("Classe", device.class_code),
                        ("Sous-classe", device.subclass_code),
                        ("Protocole", device.protocol_code),
                        ("Vitesse", f"{device.speed} Mbit/s"),
                        ("Chemin sysfs", device.sysfs_path),
                    ),
                ),
                ("Interfaces", interface_rows),
                (
                    "Capacités OSYN",
                    (
                        ("Badges", device.capabilities),
                        ("Handlers", device.handlers),
                        ("Nœuds /dev", device.device_nodes),
                        ("Ports série", device.serial_ports),
                        ("Stockage bloc", device.block_devices),
                        ("Montages", device.mount_points),
                    ),
                ),
            ),
        )

    def _build_serial_panel(self) -> ttk.Frame:
        panel = ttk.Frame(self, style="Root.TFrame")
        panel.columnconfigure(0, weight=1)
        panel.rowconfigure(2, weight=1)
        controls = ttk.Frame(panel, style="Root.TFrame")
        controls.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        ttk.Button(
            controls, text="← USB", style="Touch.TButton", command=self._back_to_devices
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

        console_frame = ttk.Frame(panel, style="Card.TFrame", padding=(1, 1))
        console_frame.grid(row=2, column=0, sticky="nsew")
        console_frame.rowconfigure(0, weight=1)
        console_frame.columnconfigure(0, weight=1)
        self._console = tk.Text(
            console_frame,
            background="#0B1016",
            foreground="#C5CED8",
            insertbackground="#43C7F4",
            relief="flat",
            wrap="word",
            font=("TkFixedFont", 10),
            padx=10,
            pady=8,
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

    def _open_serial(self, device: USBDeviceView) -> None:
        self._selected_device = device
        self._port.configure(values=device.serial_ports)
        self._port.set(device.serial_ports[0])
        self._mode = "serial"
        self._device_panel.grid_remove()
        self._serial_panel.grid()
        if self._view is not None:
            self._render_serial(self._view)

    def _back_to_devices(self) -> None:
        self._mode = "devices"
        self._serial_panel.grid_remove()
        self._device_panel.grid()
        if self._view is not None:
            self._render_devices(self._view)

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
            text = record.text.replace("\r", "\\r").replace("\n", "\\n")
            lines.append(
                f"{record.timestamp} {record.direction} {record.size:>4} B  {text}\n"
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
        if self.actions is None or self._view is None:
            return
        if self._view.serial.connected:
            self._call(self.actions.disconnect_serial)
            return
        port = self._port.get()
        if not port:
            self._message.configure(text="Aucun port série exposé")
            return
        word_format = self._format.get() or "8N1"
        self._call(
            lambda: self.actions.connect_serial(
                port=port,
                baudrate=int(self._baud.get() or "115200"),
                bytesize=int(word_format[0]),
                parity=word_format[1],
                stopbits=float(word_format[2]),
            )
        )

    def _transmit_text(self) -> None:
        if self.actions is not None and self._input.get():
            self._call(lambda: self.actions.send_text(self._input.get()))

    def _transmit_hex(self) -> None:
        if self.actions is not None and self._input.get():
            self._call(lambda: self.actions.send_hex(self._input.get()))

    def _clear_console(self) -> None:
        if self.actions is not None:
            self.actions.clear_console()
            if self.request_refresh is not None:
                self.request_refresh()

    def _cancel_job(self) -> None:
        if self.actions is not None and self._last_job_id is not None:
            try:
                self.actions.cancel(self._last_job_id)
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
                self._message.configure(text=f"Action USB soumise · #{self._last_job_id[:8].upper()}")
            if self.request_refresh is not None:
                self.request_refresh()
        except Exception as exc:
            self._message.configure(text=f"Échec USB · {exc}")
