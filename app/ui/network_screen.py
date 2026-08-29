from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from app.network.controller import NetworkActionController
from app.ui.components import Card, EmptyState, ScrollableFrame, StatusBadge, clear_children
from app.ui.design import MUTED
from app.ui.network_viewmodels import (
    BluetoothDeviceView,
    NetworkCenterView,
    NetworkInterfaceView,
    SavedNetworkView,
    WifiAccessPointView,
)
from app.ui.viewmodels import UISnapshot


class NetworkScreen(ttk.Frame):
    def __init__(self, parent, actions: NetworkActionController | None = None) -> None:
        super().__init__(parent, style="Root.TFrame", padding=(18, 6, 18, 14))
        self.actions = actions
        self._section = "wifi"
        self._last_view: NetworkCenterView | None = None
        self._runtime_message = ""
        self.columnconfigure(0, weight=1)
        self.rowconfigure(2, weight=1)
        tabs = ttk.Frame(self, style="Root.TFrame")
        tabs.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        self._tab_buttons: dict[str, ttk.Button] = {}
        for index, (key, label) in enumerate(
            (("wifi", "Wi-Fi"), ("bluetooth", "Bluetooth"), ("lan", "LAN / USB"))
        ):
            tabs.columnconfigure(index, weight=1, uniform="network-tabs")
            button = ttk.Button(
                tabs,
                text=label,
                style="Active.Nav.TButton" if key == self._section else "Nav.TButton",
                command=lambda selected=key: self._select(selected),
            )
            button.grid(row=0, column=index, sticky="ew", padx=(0 if index == 0 else 4, 0))
            self._tab_buttons[key] = button
        self._message = ttk.Label(self, text="", style="ScreenMeta.TLabel")
        self._message.grid(row=1, column=0, sticky="ew", pady=(0, 6))
        self._scroll = ScrollableFrame(self)
        self._scroll.grid(row=2, column=0, sticky="nsew")

    def render(self, snapshot: UISnapshot) -> None:
        self._last_view = snapshot.network
        network_jobs = tuple(job for job in snapshot.jobs if job.name.startswith("network."))
        active_job = next(
            (job for job in network_jobs if job.state in {"RUNNING", "QUEUED"}),
            None,
        )
        failed_job = (
            network_jobs[0]
            if network_jobs and network_jobs[0].state == "FAILED"
            else None
        )
        if active_job is not None:
            self._runtime_message = f"CHARGEMENT · {active_job.name} · {active_job.progress_text}"
        elif failed_job is not None:
            self._runtime_message = f"ÉCHEC · {failed_job.error or failed_job.name}"
        else:
            self._runtime_message = ""
        self._render_section()

    def _select(self, section: str) -> None:
        self._section = section
        for key, button in self._tab_buttons.items():
            button.configure(style="Active.Nav.TButton" if key == section else "Nav.TButton")
        self._render_section()

    def _render_section(self) -> None:
        clear_children(self._scroll.content)
        view = self._last_view
        if view is None:
            EmptyState(self._scroll.content, "Chargement réseau", "Lecture des services système…").pack(fill="x")
            return
        if self._runtime_message:
            self._message.configure(text=self._runtime_message)
        elif view.errors:
            self._message.configure(text=" · ".join(view.errors[:2]))
        else:
            self._message.configure(text="Actions explicites · l'interface OSYN reste non-root")
        if self._section == "wifi":
            self._render_wifi(view)
        elif self._section == "bluetooth":
            self._render_bluetooth(view)
        else:
            self._render_lan(view)
        self._scroll.refresh_input_bindings()

    def _render_wifi(self, view: NetworkCenterView) -> None:
        header = Card(self._scroll.content, padding=(14, 10))
        header.pack(fill="x", pady=(0, 8))
        header.columnconfigure(0, weight=1)
        interface = view.wifi_interfaces[0] if view.wifi_interfaces else None
        ttk.Label(header, text="Connexion Wi-Fi", style="CardTitle.TLabel").grid(row=0, column=0, sticky="w")
        StatusBadge(header, "AVAILABLE" if interface and "connected" in interface.state else "UNAVAILABLE", "CONNECTÉ" if interface and "connected" in interface.state else "DÉCONNECTÉ").grid(row=0, column=1, padx=6)
        ttk.Button(header, text="Scanner", style="Accent.TButton", command=self._wifi_scan).grid(row=0, column=2, padx=(4, 0))
        if interface:
            current = view.current_wifi
            radio = (
                f" · {current.signal}% · {current.security} · {current.channel_band} · {current.bssid}"
                if current is not None
                else ""
            )
            ttk.Label(
                header,
                text=f"{interface.name} · {interface.connection or 'Aucun réseau'} · {interface.ipv4}{radio}",
                style="Muted.TLabel",
                wraplength=620,
            ).grid(row=1, column=0, columnspan=2, sticky="w", pady=(6, 0))
            if "connected" in interface.state:
                ttk.Button(header, text="Déconnecter", command=lambda: self._wifi_disconnect(interface.name)).grid(row=1, column=2, padx=(4, 0), pady=(5, 0))
        if not view.wifi_available:
            EmptyState(self._scroll.content, "Wi-Fi indisponible", "Aucune interface Wi-Fi gérée par NetworkManager.").pack(fill="x", pady=(0, 8))
        for access_point in view.access_points:
            self._wifi_card(access_point, interface).pack(fill="x", pady=(0, 7))
        if not view.access_points and view.wifi_available:
            EmptyState(self._scroll.content, "Aucun réseau scanné", "Touchez Scanner pour rechercher les réseaux voisins.").pack(fill="x", pady=(0, 8))
        if view.saved_wifi:
            ttk.Label(self._scroll.content, text="Réseaux enregistrés", style="SectionTitle.TLabel").pack(anchor="w", pady=(8, 6))
            for profile in view.saved_wifi:
                self._saved_wifi_card(profile, interface).pack(fill="x", pady=(0, 7))

    def _wifi_card(self, access_point: WifiAccessPointView, interface: NetworkInterfaceView | None) -> Card:
        card = Card(self._scroll.content, padding=(14, 9))
        card.columnconfigure(0, weight=1)
        ttk.Label(card, text=access_point.ssid, style="CardTitle.TLabel").grid(row=0, column=0, sticky="w")
        StatusBadge(card, "AVAILABLE" if access_point.active else "UNKNOWN", "ACTIF" if access_point.active else f"{access_point.signal}%").grid(row=0, column=1, padx=5)
        button = ttk.Button(
            card,
            text="Connecter",
            command=lambda: self._wifi_connect(access_point, interface),
        )
        button.grid(row=0, column=2)
        if access_point.active:
            button.state(["disabled"])
        ttk.Label(
            card,
            text=f"{access_point.security} · {access_point.channel_band} · {access_point.bssid}",
            style="Muted.TLabel",
        ).grid(row=1, column=0, columnspan=3, sticky="w", pady=(5, 0))
        return card

    def _saved_wifi_card(self, profile: SavedNetworkView, interface: NetworkInterfaceView | None) -> Card:
        card = Card(self._scroll.content, padding=(14, 9))
        card.columnconfigure(0, weight=1)
        ttk.Label(card, text=profile.ssid, style="CardTitle.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Button(
            card,
            text="Activer",
            command=lambda: self._activate_profile(profile, interface),
        ).grid(row=0, column=1, padx=4)
        ttk.Button(card, text="Oublier", command=lambda: self._forget_profile(profile)).grid(row=0, column=2)
        ttk.Label(card, text=profile.name, style="Muted.TLabel").grid(row=1, column=0, columnspan=3, sticky="w", pady=(4, 0))
        return card

    def _render_bluetooth(self, view: NetworkCenterView) -> None:
        controller = view.bluetooth
        state_visuals = {
            "POWERED_ON": ("AVAILABLE", "ACTIF", "Contrôleur alimenté"),
            "POWERED_OFF": ("DISABLED", "ÉTEINT", "Contrôleur disponible mais éteint"),
            "SOFT_BLOCKED": ("ERROR", "BLOCAGE LOGICIEL", "rfkill logiciel actif; déblocage explicite possible"),
            "HARD_BLOCKED": ("ERROR", "BLOCAGE MATÉRIEL", "rfkill matériel actif; aucun contournement logiciel"),
            "UNAVAILABLE": ("UNAVAILABLE", "INDISPONIBLE", "État du contrôleur indisponible"),
        }
        badge_status, badge_label, state_hint = state_visuals.get(
            controller.state,
            state_visuals["UNAVAILABLE"],
        )
        header = Card(self._scroll.content, padding=(14, 10))
        header.pack(fill="x", pady=(0, 8))
        header.columnconfigure(0, weight=1)
        ttk.Label(header, text=controller.name, style="CardTitle.TLabel").grid(row=0, column=0, sticky="w")
        StatusBadge(header, badge_status, badge_label).grid(row=0, column=1, padx=5)
        scan_button = ttk.Button(
            header,
            text="Scanner",
            style="Accent.TButton",
            command=self._bluetooth_scan,
        )
        scan_button.grid(row=0, column=2, padx=4)
        if controller.state != "POWERED_ON":
            scan_button.state(["disabled"])
        if controller.state == "SOFT_BLOCKED":
            ttk.Button(
                header,
                text="Débloquer",
                command=self._bluetooth_unblock,
            ).grid(row=0, column=3)
        elif controller.state in {"POWERED_ON", "POWERED_OFF"}:
            ttk.Button(
                header,
                text="Éteindre" if controller.powered else "Allumer",
                command=lambda: self._bluetooth_power(not controller.powered),
            ).grid(row=0, column=3)
        ttk.Label(
            header,
            text=f"{controller.address} · {state_hint}",
            style="Muted.TLabel",
            wraplength=680,
        ).grid(row=1, column=0, columnspan=4, sticky="w", pady=(5, 0))
        if not controller.available:
            EmptyState(self._scroll.content, "Bluetooth indisponible", "Aucun contrôleur BlueZ utilisable.").pack(fill="x", pady=(0, 8))
        for device in view.bluetooth_devices:
            self._bluetooth_card(device).pack(fill="x", pady=(0, 7))
        if controller.state == "POWERED_ON" and not view.bluetooth_devices:
            EmptyState(self._scroll.content, "Aucun périphérique", "Lancez une découverte Classic + BLE bornée.").pack(fill="x")

    def _bluetooth_card(self, device: BluetoothDeviceView) -> Card:
        card = Card(self._scroll.content, padding=(13, 9))
        card.columnconfigure(0, weight=1)
        ttk.Label(card, text=device.name, style="CardTitle.TLabel").grid(row=0, column=0, sticky="w")
        StatusBadge(card, "AVAILABLE" if device.connected else "UNKNOWN", "CONNECTÉ" if device.connected else device.device_type).grid(row=0, column=1, padx=4)
        actions = ttk.Frame(card, style="Surface.TFrame")
        actions.grid(row=0, column=2, rowspan=2, sticky="e")
        if not device.paired:
            ttk.Button(actions, text="Pairer", command=lambda: self._bluetooth_pair(device)).pack(side="left", padx=2)
        else:
            ttk.Button(actions, text="Déconnecter" if device.connected else "Connecter", command=lambda: self._bluetooth_connect(device, not device.connected)).pack(side="left", padx=2)
            ttk.Button(actions, text="Ne plus faire confiance" if device.trusted else "Faire confiance", command=lambda: self._bluetooth_trust(device, not device.trusted)).pack(side="left", padx=2)
            ttk.Button(actions, text="Retirer", command=lambda: self._bluetooth_remove(device)).pack(side="left", padx=2)
        ttk.Label(card, text=f"{device.address} · {device.rssi} · {device.metadata}", style="Muted.TLabel").grid(row=1, column=0, columnspan=2, sticky="w", pady=(4, 0))
        return card

    def _render_lan(self, view: NetworkCenterView) -> None:
        if not view.lan_available:
            EmptyState(
                self._scroll.content,
                "Aucune interface Ethernet",
                "Le Raspberry Pi 3 A+ n'a pas de port natif. Un adaptateur USB-Ethernet apparaîtra automatiquement ici.",
            ).pack(fill="x")
            return
        for interface in view.lan_interfaces:
            card = Card(self._scroll.content, padding=(14, 10))
            card.pack(fill="x", pady=(0, 8))
            card.columnconfigure(0, weight=1)
            ttk.Label(card, text=interface.name, style="CardTitle.TLabel").grid(row=0, column=0, sticky="w")
            StatusBadge(card, "AVAILABLE" if "connected" in interface.state else "UNAVAILABLE", interface.state.upper()).grid(row=0, column=1, padx=5)
            ttk.Button(card, text="DHCP", command=lambda selected=interface: self._lan_dhcp(selected)).grid(row=0, column=2, padx=3)
            ttk.Button(card, text="IP statique", command=lambda selected=interface: self._lan_static(selected)).grid(row=0, column=3)
            details = (
                f"MAC {interface.mac}\nIPv4 {interface.ipv4} · IPv6 {interface.ipv6}\n"
                f"Méthode {interface.ip_method} · Passerelle {interface.gateway}\nDNS {interface.dns}\nRoutes {interface.routes}"
            )
            ttk.Label(card, text=details, style="Muted.TLabel", justify="left", wraplength=650).grid(row=1, column=0, columnspan=4, sticky="w", pady=(6, 0))
        if view.lan_profiles:
            ttk.Label(self._scroll.content, text="Profils Ethernet", style="SectionTitle.TLabel").pack(anchor="w", pady=(6, 6))
            for profile in view.lan_profiles:
                card = Card(self._scroll.content, padding=(14, 8))
                card.pack(fill="x", pady=(0, 6))
                card.columnconfigure(0, weight=1)
                ttk.Label(card, text=profile.name, style="CardTitle.TLabel").grid(row=0, column=0, sticky="w")
                ttk.Button(card, text="Activer", command=lambda selected=profile: self._lan_activate(selected, view.lan_interfaces)).grid(row=0, column=1, padx=4)
                ttk.Button(card, text="Oublier", command=lambda selected=profile: self._lan_forget(selected)).grid(row=0, column=2)

    def _wifi_scan(self) -> None:
        self._call(lambda: self.actions.scan_wifi() if self.actions else None, "Scan Wi-Fi soumis")

    def _wifi_connect(self, access_point: WifiAccessPointView, interface: NetworkInterfaceView | None) -> None:
        if self.actions is None or interface is None:
            return
        password = None
        if access_point.security != "OPEN":
            password = TouchSecretDialog.ask(self, f"Mot de passe · {access_point.ssid}")
            if password is None:
                return
        if not TouchConfirmDialog.ask(
            self,
            "Changer de réseau Wi-Fi ?",
            "La connexion SSH peut être interrompue et l'adresse IP de l'appareil peut changer.",
        ):
            return
        self._call(
            lambda: self.actions.connect_wifi(
                ssid=access_point.ssid,
                bssid=access_point.bssid,
                interface=interface.name,
                security=access_point.security,
                password=password,
                confirmed=True,
            ),
            "Connexion Wi-Fi soumise",
        )

    def _wifi_disconnect(self, interface: str) -> None:
        if self.actions and TouchConfirmDialog.ask(self, "Déconnecter le Wi-Fi ?", "SSH et l'adresse IP active peuvent être perdus."):
            self._call(lambda: self.actions.disconnect_wifi(interface, confirmed=True), "Déconnexion soumise")

    def _activate_profile(self, profile: SavedNetworkView, interface: NetworkInterfaceView | None) -> None:
        if self.actions and interface and TouchConfirmDialog.ask(self, "Activer ce profil ?", "Le réseau actif et l'adresse IP peuvent changer."):
            self._call(lambda: self.actions.activate_profile(profile.uuid, interface.name, confirmed=True), "Activation soumise")

    def _forget_profile(self, profile: SavedNetworkView) -> None:
        if self.actions and TouchConfirmDialog.ask(self, "Oublier ce réseau ?", f"Le profil {profile.name} sera supprimé explicitement."):
            self._call(lambda: self.actions.forget_profile(profile.uuid), "Suppression soumise")

    def _bluetooth_scan(self) -> None:
        self._call(lambda: self.actions.scan_bluetooth() if self.actions else None, "Découverte Bluetooth soumise")

    def _bluetooth_power(self, powered: bool) -> None:
        self._call(lambda: self.actions.set_bluetooth_power(powered) if self.actions else None, "Changement Bluetooth soumis")

    def _bluetooth_unblock(self) -> None:
        if self.actions and TouchConfirmDialog.ask(
            self,
            "Débloquer Bluetooth ?",
            "Seul le blocage logiciel rfkill sera retiré. Un blocage matériel ne sera jamais contourné.",
        ):
            self._call(
                self.actions.unblock_bluetooth,
                "Déblocage logiciel Bluetooth soumis",
            )

    def _bluetooth_pair(self, device: BluetoothDeviceView) -> None:
        if self.actions is None:
            return
        choice = PairingDialog.ask(self, device.name)
        if choice is None:
            return
        mode, secret = choice
        self._call(lambda: self.actions.pair_bluetooth(device.address, mode=mode, accepted=True, pin_or_passkey=secret), "Pairing soumis")

    def _bluetooth_connect(self, device: BluetoothDeviceView, connected: bool) -> None:
        self._call(lambda: self.actions.connect_bluetooth(device.address, connected) if self.actions else None, "Action Bluetooth soumise")

    def _bluetooth_trust(self, device: BluetoothDeviceView, trusted: bool) -> None:
        self._call(lambda: self.actions.trust_bluetooth(device.address, trusted) if self.actions else None, "Confiance Bluetooth soumise")

    def _bluetooth_remove(self, device: BluetoothDeviceView) -> None:
        if self.actions and TouchConfirmDialog.ask(self, "Retirer ce périphérique ?", "Le pairing BlueZ sera supprimé."):
            self._call(lambda: self.actions.remove_bluetooth(device.address), "Suppression Bluetooth soumise")

    def _lan_dhcp(self, interface: NetworkInterfaceView) -> None:
        if self.actions and TouchConfirmDialog.ask(self, "Créer un profil DHCP ?", "L'adresse IP de cette interface peut changer."):
            self._call(
                lambda: self.actions.configure_lan(
                    interface=interface.name,
                    profile_name=f"OSYN LAN {interface.name} DHCP",
                    method="auto",
                    confirmed=True,
                ),
                "Profil DHCP soumis",
            )

    def _lan_static(self, interface: NetworkInterfaceView) -> None:
        if self.actions is None:
            return
        values = LanStaticDialog.ask(self, interface.name)
        if values is None:
            return
        address, gateway, dns = values
        if not TouchConfirmDialog.ask(self, "Appliquer l'IP statique ?", "Une erreur peut couper cette interface et modifier l'adresse IP."):
            return
        self._call(
            lambda: self.actions.configure_lan(
                interface=interface.name,
                profile_name=f"OSYN LAN {interface.name} statique",
                method="manual",
                address=address,
                gateway=gateway or None,
                dns=tuple(item.strip() for item in dns.split(",") if item.strip()),
                confirmed=True,
            ),
            "Profil statique soumis",
        )

    def _lan_activate(
        self,
        profile: SavedNetworkView,
        interfaces: tuple[NetworkInterfaceView, ...],
    ) -> None:
        interface = next(
            (item for item in interfaces if item.name == profile.interface),
            interfaces[0] if interfaces else None,
        )
        if self.actions and interface and TouchConfirmDialog.ask(self, "Activer ce profil LAN ?", "L'adresse IP de l'interface peut changer."):
            self._call(lambda: self.actions.activate_lan_profile(profile.uuid, interface.name, confirmed=True), "Activation LAN soumise")

    def _lan_forget(self, profile: SavedNetworkView) -> None:
        if self.actions and TouchConfirmDialog.ask(self, "Oublier ce profil LAN ?", f"Le profil {profile.name} sera supprimé."):
            self._call(lambda: self.actions.forget_lan_profile(profile.uuid), "Suppression LAN soumise")

    def _call(self, action, success_message: str) -> None:
        try:
            result = action()
            if result is not None:
                self._message.configure(text=f"{success_message} · job #{result.id[:8].upper()}")
        except Exception as exc:
            self._message.configure(text=f"Échec · {exc}")


class TouchConfirmDialog:
    @staticmethod
    def ask(parent, title: str, message: str) -> bool:
        dialog = tk.Toplevel(parent)
        dialog.title(title)
        dialog.configure(background="#0B1016")
        dialog.transient(parent.winfo_toplevel())
        dialog.grab_set()
        result = {"value": False}
        ttk.Label(dialog, text=title, style="ScreenTitle.TLabel").pack(anchor="w", padx=24, pady=(20, 8))
        ttk.Label(dialog, text=message, style="ScreenMeta.TLabel", wraplength=560).pack(anchor="w", padx=24, pady=(0, 18))
        buttons = ttk.Frame(dialog, style="Root.TFrame")
        buttons.pack(fill="x", padx=24, pady=(0, 20))
        ttk.Button(buttons, text="Annuler", command=dialog.destroy).pack(side="left", expand=True, fill="x", padx=(0, 6))
        def confirm() -> None:
            result["value"] = True
            dialog.destroy()
        ttk.Button(buttons, text="Confirmer", style="Accent.TButton", command=confirm).pack(side="left", expand=True, fill="x", padx=(6, 0))
        dialog.geometry("620x210")
        dialog.wait_window()
        return result["value"]


class TouchSecretDialog:
    @staticmethod
    def ask(parent, title: str) -> str | None:
        dialog = tk.Toplevel(parent)
        dialog.title(title)
        dialog.configure(background="#0B1016")
        dialog.transient(parent.winfo_toplevel())
        dialog.grab_set()
        value = tk.StringVar()
        result: dict[str, str | None] = {"value": None}
        shifted = {"value": False}
        ttk.Label(dialog, text=title, style="ScreenTitle.TLabel").pack(anchor="w", padx=18, pady=(14, 6))
        entry = ttk.Entry(dialog, textvariable=value, show="•", font=("TkDefaultFont", 15))
        entry.pack(fill="x", padx=18, pady=(0, 8), ipady=7)
        keyboard = ttk.Frame(dialog, style="Root.TFrame")
        keyboard.pack(fill="both", expand=True, padx=14)
        rows = (
            "1234567890",
            "qwertyuiop",
            "asdfghjkl",
            "zxcvbnm",
            "!@#$%^&*()",
            "-_=+[]{};:,.?/\\|",
            "\"'`~",
        )
        key_buttons: list[tuple[ttk.Button, str]] = []
        for row_index, chars in enumerate(rows):
            row = ttk.Frame(keyboard, style="Root.TFrame")
            row.pack(fill="x", pady=2)
            for char in chars:
                button = ttk.Button(row, text=char, command=lambda item=char: value.set(value.get() + (item.upper() if shifted["value"] else item)))
                button.pack(side="left", expand=True, fill="x", padx=2, ipady=5)
                key_buttons.append((button, char))
        controls = ttk.Frame(dialog, style="Root.TFrame")
        controls.pack(fill="x", padx=16, pady=10)
        def toggle_shift() -> None:
            shifted["value"] = not shifted["value"]
            for button, char in key_buttons:
                button.configure(text=char.upper() if shifted["value"] else char)
        ttk.Button(controls, text="Maj", command=toggle_shift).pack(side="left", padx=2)
        ttk.Button(controls, text="Espace", command=lambda: value.set(value.get() + " ")).pack(side="left", expand=True, fill="x", padx=2)
        ttk.Button(controls, text="⌫", command=lambda: value.set(value.get()[:-1])).pack(side="left", padx=2)
        ttk.Button(controls, text="Annuler", command=dialog.destroy).pack(side="left", padx=6)
        def accept() -> None:
            if value.get():
                result["value"] = value.get()
                value.set("")
                dialog.destroy()
        ttk.Button(controls, text="Valider", style="Accent.TButton", command=accept).pack(side="left", padx=2)
        dialog.geometry("800x540")
        entry.focus_set()
        dialog.wait_window()
        value.set("")
        return result["value"]


class PairingDialog:
    @staticmethod
    def ask(parent, name: str) -> tuple[str, str | None] | None:
        if not TouchConfirmDialog.ask(parent, f"Pairer · {name}", "Confirmez le code affiché sur l'autre appareil si demandé. Choisissez ensuite Just Works ou saisissez un PIN/passkey."):
            return None
        secret = TouchSecretDialog.ask(parent, "PIN/passkey · Annuler pour Just Works")
        if secret:
            return ("passkey" if secret.isdigit() and len(secret) == 6 else "pin", secret)
        return ("confirm", None)


class LanStaticDialog:
    @staticmethod
    def ask(parent, interface: str) -> tuple[str, str, str] | None:
        dialog = tk.Toplevel(parent)
        dialog.title(f"IP statique · {interface}")
        dialog.configure(background="#0B1016")
        dialog.transient(parent.winfo_toplevel())
        dialog.grab_set()
        values = {"address": tk.StringVar(), "gateway": tk.StringVar(), "dns": tk.StringVar()}
        result: dict[str, tuple[str, str, str] | None] = {"value": None}
        active = {"key": "address"}
        ttk.Label(dialog, text=f"IP statique · {interface}", style="ScreenTitle.TLabel").pack(anchor="w", padx=20, pady=(16, 8))
        for key, label in (("address", "Adresse/prefixe"), ("gateway", "Passerelle"), ("dns", "DNS séparés par virgule")):
            ttk.Label(dialog, text=label, style="ScreenMeta.TLabel").pack(anchor="w", padx=20)
            entry = ttk.Entry(dialog, textvariable=values[key], font=("TkDefaultFont", 13))
            entry.pack(fill="x", padx=20, pady=(2, 8), ipady=5)
            entry.bind("<FocusIn>", lambda _event, selected=key: active.update(key=selected))
        keypad = ttk.Frame(dialog, style="Root.TFrame")
        keypad.pack(fill="x", padx=20, pady=(0, 6))
        for character in "1234567890./:,":
            ttk.Button(
                keypad,
                text=character,
                command=lambda item=character: values[active["key"]].set(
                    values[active["key"]].get() + item
                ),
            ).pack(side="left", expand=True, fill="x", padx=1)
        ttk.Button(
            keypad,
            text="⌫",
            command=lambda: values[active["key"]].set(
                values[active["key"]].get()[:-1]
            ),
        ).pack(side="left", expand=True, fill="x", padx=1)
        buttons = ttk.Frame(dialog, style="Root.TFrame")
        buttons.pack(fill="x", padx=20, pady=12)
        ttk.Button(buttons, text="Annuler", command=dialog.destroy).pack(side="left", expand=True, fill="x", padx=(0, 5))
        def accept() -> None:
            if values["address"].get():
                result["value"] = (values["address"].get(), values["gateway"].get(), values["dns"].get())
                dialog.destroy()
        ttk.Button(buttons, text="Créer", style="Accent.TButton", command=accept).pack(side="left", expand=True, fill="x", padx=(5, 0))
        dialog.geometry("760x500")
        dialog.wait_window()
        return result["value"]
