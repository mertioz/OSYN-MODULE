from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from tkinter import ttk

from app.network.controller import NetworkActionController
from app.network.models import BluetoothPairingConfirmation
from app.ui.components import (
    Card,
    DetailsDialog,
    EmptyState,
    ScrollableFrame,
    StatusBadge,
    clear_children,
)
from app.ui.design import MUTED
from app.ui.network_viewmodels import (
    BluetoothDeviceView,
    NetworkCenterView,
    NetworkInterfaceView,
    SavedNetworkView,
    WifiAccessPointView,
    bluetooth_control_presentation,
    bluetooth_device_action,
    saved_network_action,
    wifi_access_point_action,
    wifi_control_presentation,
)
from app.ui.viewmodels import UISnapshot


WIFI_DISRUPTION_WARNING = (
    "La connexion SSH peut être interrompue et l'adresse IP du Raspberry Pi "
    "peut changer. Utilisez un réseau de test secondaire."
)


class NetworkScreen(ttk.Frame):
    def __init__(
        self,
        parent,
        actions: NetworkActionController | None = None,
        request_refresh: Callable[[], bool] | None = None,
    ) -> None:
        super().__init__(parent, style="Root.TFrame", padding=(18, 6, 18, 14))
        self.actions = actions
        self.request_refresh = request_refresh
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
                command=lambda selected=key: self.select_section(selected),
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

    def select_section(self, section: str) -> None:
        if section not in {"wifi", "bluetooth", "lan"}:
            raise ValueError(f"section réseau inconnue : {section}")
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
        current = view.current_wifi
        interface = next(
            (
                item
                for item in view.wifi_interfaces
                if current is not None and item.connection == current.ssid
            ),
            view.wifi_interfaces[0] if view.wifi_interfaces else None,
        )
        presentation = wifi_control_presentation(view)
        ttk.Label(header, text="Connexion Wi-Fi", style="CardTitle.TLabel").grid(row=0, column=0, sticky="w")
        StatusBadge(header, presentation.status, presentation.label).grid(row=0, column=1, padx=6)
        scan = ttk.Button(header, text="Scanner", style="Accent.TButton", command=self._wifi_scan)
        scan.grid(row=0, column=2, padx=(4, 0))
        if view.wifi_radio_enabled is False:
            scan.state(["disabled"])
        if presentation.action is not None:
            ttk.Button(
                header,
                text=presentation.action,
                style="Touch.TButton",
                command=lambda: self._wifi_power(view.wifi_radio_enabled is not True),
            ).grid(row=0, column=3, padx=(4, 0))
        if interface:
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
            if current is not None:
                ttk.Button(
                    header,
                    text="Détails",
                    style="Touch.TButton",
                    command=lambda: self._wifi_details(current, interface),
                ).grid(row=1, column=2, padx=(4, 0), pady=(5, 0))
            if "connected" in interface.state.casefold():
                ttk.Button(header, text="Déconnecter", style="Touch.TButton", command=lambda: self._wifi_disconnect(interface.name)).grid(row=1, column=3, padx=(4, 0), pady=(5, 0))
        if not view.wifi_available:
            EmptyState(self._scroll.content, "Wi-Fi indisponible", "Aucune interface Wi-Fi gérée par NetworkManager.").pack(fill="x", pady=(0, 8))
        for access_point in view.access_points:
            self._wifi_card(access_point, interface, view.wifi_radio_enabled).pack(fill="x", pady=(0, 7))
        if not view.access_points and view.wifi_available:
            EmptyState(self._scroll.content, "Aucun réseau scanné", "Touchez Scanner pour rechercher les réseaux voisins.").pack(fill="x", pady=(0, 8))
        if view.saved_wifi:
            ttk.Label(self._scroll.content, text="Réseaux enregistrés", style="SectionTitle.TLabel").pack(anchor="w", pady=(8, 6))
            for profile in view.saved_wifi:
                self._saved_wifi_card(profile, interface, view.wifi_radio_enabled).pack(fill="x", pady=(0, 7))

    def _wifi_card(
        self,
        access_point: WifiAccessPointView,
        interface: NetworkInterfaceView | None,
        radio_enabled: bool | None,
    ) -> Card:
        card = Card(self._scroll.content, padding=(14, 9))
        card.columnconfigure(0, weight=1)
        ttk.Label(card, text=access_point.ssid, style="CardTitle.TLabel").grid(row=0, column=0, sticky="w")
        StatusBadge(card, "AVAILABLE" if access_point.active else "UNKNOWN", "CONNECTÉ" if access_point.active else f"{access_point.signal}%").grid(row=0, column=1, padx=5)
        ttk.Button(
            card,
            text="Détails",
            style="Touch.TButton",
            command=lambda: self._wifi_details(access_point, interface),
        ).grid(row=0, column=2, padx=4)
        button = ttk.Button(
            card,
            text=wifi_access_point_action(access_point),
            style="Touch.TButton",
            command=lambda: self._wifi_connect(access_point, interface),
        )
        button.grid(row=0, column=3)
        if access_point.active or radio_enabled is False:
            button.state(["disabled"])
        ttk.Label(
            card,
            text=f"{access_point.security} · {access_point.channel_band} · {access_point.bssid}",
            style="Muted.TLabel",
        ).grid(row=1, column=0, columnspan=4, sticky="w", pady=(5, 0))
        return card

    def _saved_wifi_card(
        self,
        profile: SavedNetworkView,
        interface: NetworkInterfaceView | None,
        radio_enabled: bool | None,
    ) -> Card:
        card = Card(self._scroll.content, padding=(14, 9))
        card.columnconfigure(0, weight=1)
        ttk.Label(card, text=profile.ssid, style="CardTitle.TLabel").grid(row=0, column=0, sticky="w")
        activate = ttk.Button(
            card,
            text=saved_network_action(profile),
            style="Touch.TButton",
            command=lambda: self._activate_profile(profile, interface),
        )
        activate.grid(row=0, column=1, padx=4)
        if profile.active or radio_enabled is False:
            activate.state(["disabled"])
        forget = ttk.Button(
            card,
            text="Oublier",
            style="Touch.TButton",
            command=lambda: self._forget_profile(profile),
        )
        forget.grid(row=0, column=2)
        if profile.active:
            forget.state(["disabled"])
        ttk.Label(card, text=profile.name, style="Muted.TLabel").grid(row=1, column=0, columnspan=3, sticky="w", pady=(4, 0))
        return card

    def _render_bluetooth(self, view: NetworkCenterView) -> None:
        controller = view.bluetooth
        presentation = bluetooth_control_presentation(controller)
        state_hints = {
            "POWERED_ON": "Contrôleur alimenté",
            "POWERED_OFF": "Contrôleur disponible mais éteint",
            "SOFT_BLOCKED": "rfkill logiciel actif; déblocage explicite possible",
            "HARD_BLOCKED": "rfkill matériel actif; aucun contournement logiciel",
            "UNAVAILABLE": "État du contrôleur indisponible",
        }
        state_hint = state_hints.get(controller.state, state_hints["UNAVAILABLE"])
        header = Card(self._scroll.content, padding=(14, 10))
        header.pack(fill="x", pady=(0, 8))
        header.columnconfigure(0, weight=1)
        ttk.Label(header, text=controller.name, style="CardTitle.TLabel").grid(row=0, column=0, sticky="w")
        StatusBadge(header, presentation.status, presentation.label).grid(row=0, column=1, padx=5)
        scan_button = ttk.Button(
            header,
            text="Scanner",
            style="Accent.TButton",
            command=self._bluetooth_scan,
        )
        scan_button.grid(row=0, column=2, padx=4)
        if controller.state != "POWERED_ON":
            scan_button.state(["disabled"])
        if presentation.action == "Débloquer":
            ttk.Button(
                header,
                text="Débloquer",
                style="Touch.TButton",
                command=self._bluetooth_unblock,
            ).grid(row=0, column=3)
        elif presentation.action in {"Allumer", "Éteindre"}:
            ttk.Button(
                header,
                text=presentation.action,
                style="Touch.TButton",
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
        actions.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(7, 0))
        action_specs = [
            ("Détails", lambda: BluetoothDetailsDialog.show(self, device)),
        ]
        if not device.paired:
            action_specs.append((bluetooth_device_action(device), lambda: self._bluetooth_pair(device)))
        else:
            action_specs.extend(
                (
                    (
                        bluetooth_device_action(device),
                        lambda: self._bluetooth_connect(device, not device.connected),
                    ),
                    (
                        "Retirer confiance" if device.trusted else "Faire confiance",
                        lambda: self._bluetooth_trust(device, not device.trusted),
                    ),
                    ("Retirer", lambda: self._bluetooth_remove(device)),
                )
            )
        for index, (label, command) in enumerate(action_specs):
            actions.columnconfigure(index, weight=1, uniform="bluetooth-actions")
            ttk.Button(
                actions,
                text=label,
                style="Touch.TButton",
                command=command,
            ).grid(
                row=0,
                column=index,
                sticky="ew",
                padx=(0 if index == 0 else 3, 0),
            )
        ttk.Label(
            card,
            text=f"{device.address} · {device.rssi} · {device.metadata}",
            style="Muted.TLabel",
            wraplength=680,
        ).grid(row=1, column=0, columnspan=2, sticky="w", pady=(4, 0))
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
            ttk.Button(card, text="Détails", style="Touch.TButton", command=lambda selected=interface: self._lan_details(selected)).grid(row=0, column=2, padx=3)
            ttk.Button(card, text="DHCP", style="Touch.TButton", command=lambda selected=interface: self._lan_dhcp(selected)).grid(row=0, column=3, padx=3)
            ttk.Button(card, text="IP statique", style="Touch.TButton", command=lambda selected=interface: self._lan_static(selected)).grid(row=0, column=4)
            details = (
                f"MAC {interface.mac}\nIPv4 {interface.ipv4} · IPv6 {interface.ipv6}\n"
                f"Méthode {interface.ip_method} · Passerelle {interface.gateway}\nDNS {interface.dns}\nRoutes {interface.routes}"
            )
            ttk.Label(card, text=details, style="Muted.TLabel", justify="left", wraplength=650).grid(row=1, column=0, columnspan=5, sticky="w", pady=(6, 0))
        if view.lan_profiles:
            ttk.Label(self._scroll.content, text="Profils Ethernet", style="SectionTitle.TLabel").pack(anchor="w", pady=(6, 6))
            for profile in view.lan_profiles:
                card = Card(self._scroll.content, padding=(14, 8))
                card.pack(fill="x", pady=(0, 6))
                card.columnconfigure(0, weight=1)
                ttk.Label(card, text=profile.name, style="CardTitle.TLabel").grid(row=0, column=0, sticky="w")
                activate = ttk.Button(card, text="Connecté" if profile.active else "Activer", style="Touch.TButton", command=lambda selected=profile: self._lan_activate(selected, view.lan_interfaces))
                activate.grid(row=0, column=1, padx=4)
                if profile.active:
                    activate.state(["disabled"])
                ttk.Button(card, text="Oublier", command=lambda selected=profile: self._lan_forget(selected)).grid(row=0, column=2)

    def _wifi_scan(self) -> None:
        self._call(lambda: self.actions.scan_wifi() if self.actions else None, "Scan Wi-Fi soumis")

    def _wifi_power(self, enabled: bool) -> None:
        if not enabled and not TouchConfirmDialog.ask(
            self,
            "Désactiver la radio Wi-Fi ?",
            WIFI_DISRUPTION_WARNING,
        ):
            return
        self._call(
            lambda: self.actions.set_wifi_power(
                enabled,
                confirmed=True,
            ) if self.actions else None,
            "Changement radio Wi-Fi soumis",
        )

    def _wifi_details(
        self,
        access_point: WifiAccessPointView,
        interface: NetworkInterfaceView | None,
    ) -> None:
        active_interface = interface if access_point.active else None
        DetailsDialog.show(
            self,
            access_point.ssid,
            access_point.bssid,
            (
                (
                    "Point d'accès Wi-Fi",
                    (
                        ("SSID", access_point.ssid),
                        ("BSSID", access_point.bssid),
                        ("État", "Connecté" if access_point.active else "Disponible"),
                        ("Enregistré", access_point.saved),
                        ("Interface", active_interface.name if active_interface else None),
                        ("Signal", f"{access_point.signal}%"),
                        ("Fréquence", f"{access_point.frequency_mhz} MHz" if access_point.frequency_mhz else None),
                        ("Bande / canal", access_point.channel_band),
                        ("Sécurité", access_point.security),
                    ),
                ),
                (
                    "Réseau actif",
                    (
                        ("IPv4", active_interface.ipv4 if active_interface else None),
                        ("IPv6", active_interface.ipv6 if active_interface else None),
                        ("Passerelle", active_interface.gateway if active_interface else None),
                        ("DNS", active_interface.dns if active_interface else None),
                    ),
                ),
            ),
        )

    def _wifi_connect(self, access_point: WifiAccessPointView, interface: NetworkInterfaceView | None) -> None:
        if self.actions is None or interface is None:
            return
        if not TouchConfirmDialog.ask(
            self,
            "Changer de réseau Wi-Fi ?",
            WIFI_DISRUPTION_WARNING,
        ):
            return
        password = None
        if access_point.security != "OPEN":
            password = TouchSecretDialog.ask(
                self,
                f"Mot de passe · {access_point.ssid}",
                max_length=64,
            )
            if password is None:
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
        if self.actions and TouchConfirmDialog.ask(self, "Déconnecter le Wi-Fi ?", WIFI_DISRUPTION_WARNING):
            self._call(lambda: self.actions.disconnect_wifi(interface, confirmed=True), "Déconnexion soumise")

    def _activate_profile(self, profile: SavedNetworkView, interface: NetworkInterfaceView | None) -> None:
        if self.actions and interface and TouchConfirmDialog.ask(self, "Activer ce profil ?", WIFI_DISRUPTION_WARNING):
            self._call(lambda: self.actions.activate_profile(profile.uuid, interface.name, confirmed=True), "Activation soumise")

    def _forget_profile(self, profile: SavedNetworkView) -> None:
        warning = f"Le profil {profile.name} sera supprimé explicitement."
        if profile.active:
            warning = f"{warning} {WIFI_DISRUPTION_WARNING}"
        if self.actions and TouchConfirmDialog.ask(self, "Oublier ce réseau ?", warning):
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
        confirmation = (
            BluetoothPairingConfirmation() if mode == "confirm" else None
        )
        try:
            result = self.actions.pair_bluetooth(
                device.address,
                mode=mode,
                accepted=True,
                pin_or_passkey=secret,
                confirmation=confirmation,
            )
            self._message.configure(
                text=f"Pairing soumis · job #{result.id[:8].upper()}"
            )
            if self.request_refresh is not None:
                self.request_refresh()
        except Exception as exc:
            self._message.configure(text=f"Échec · {exc}")
            return
        if confirmation is not None:
            BluetoothConfirmationDialog.handle(self, device.name, confirmation)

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

    def _lan_details(self, interface: NetworkInterfaceView) -> None:
        DetailsDialog.show(
            self,
            interface.name,
            interface.connection or "Interface réseau",
            (
                (
                    "Interface LAN",
                    (
                        ("Interface", interface.name),
                        ("MAC", interface.mac),
                        ("État lien", interface.state),
                        ("Profil", interface.connection),
                        ("Méthode", interface.ip_method),
                        ("IPv4", interface.ipv4),
                        ("IPv6", interface.ipv6),
                        ("Passerelle", interface.gateway),
                        ("DNS", interface.dns),
                        ("Routes", interface.routes),
                    ),
                ),
            ),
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
                if self.request_refresh is not None:
                    self.request_refresh()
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
    def ask(
        parent,
        title: str,
        *,
        numeric_only: bool = False,
        max_length: int | None = None,
    ) -> str | None:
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
            ("1234567890",)
            if numeric_only
            else (
                "1234567890",
                "qwertyuiop",
                "asdfghjkl",
                "zxcvbnm",
                "!@#$%^&*()",
                "-_=+[]{};:,.?/\\|",
                "\"'`~",
            )
        )
        key_buttons: list[tuple[ttk.Button, str]] = []
        def append(character: str) -> None:
            if max_length is None or len(value.get()) < max_length:
                value.set(value.get() + character)
        for row_index, chars in enumerate(rows):
            row = ttk.Frame(keyboard, style="Root.TFrame")
            row.pack(fill="x", pady=2)
            for char in chars:
                button = ttk.Button(
                    row,
                    text=char,
                    command=lambda item=char: append(
                        item.upper() if shifted["value"] else item
                    ),
                )
                button.pack(side="left", expand=True, fill="x", padx=2, ipady=5)
                key_buttons.append((button, char))
        controls = ttk.Frame(dialog, style="Root.TFrame")
        controls.pack(fill="x", padx=16, pady=10)
        def toggle_shift() -> None:
            shifted["value"] = not shifted["value"]
            for button, char in key_buttons:
                button.configure(text=char.upper() if shifted["value"] else char)
        if not numeric_only:
            ttk.Button(controls, text="Maj", command=toggle_shift).pack(side="left", padx=2)
            ttk.Button(
                controls,
                text="Espace",
                command=lambda: append(" "),
            ).pack(side="left", expand=True, fill="x", padx=2)
        ttk.Button(controls, text="⌫", command=lambda: value.set(value.get()[:-1])).pack(side="left", padx=2)
        ttk.Button(controls, text="Annuler", command=dialog.destroy).pack(side="left", padx=6)
        def accept() -> None:
            if value.get():
                result["value"] = value.get()
                value.set("")
                dialog.destroy()
        ttk.Button(controls, text="Valider", style="Accent.TButton", command=accept).pack(side="left", padx=2)
        dialog.geometry("620x300" if numeric_only else "800x540")
        entry.focus_set()
        dialog.wait_window()
        value.set("")
        return result["value"]


class PairingDialog:
    @staticmethod
    def ask(parent, name: str) -> tuple[str, str | None] | None:
        dialog = tk.Toplevel(parent)
        dialog.title(f"Pairer · {name}")
        dialog.configure(background="#0B1016")
        dialog.transient(parent.winfo_toplevel())
        dialog.grab_set()
        selection: dict[str, str | None] = {"mode": None}
        ttk.Label(
            dialog,
            text=f"Pairer · {name}",
            style="ScreenTitle.TLabel",
        ).pack(anchor="w", padx=22, pady=(18, 5))
        ttk.Label(
            dialog,
            text="Choisissez le mécanisme demandé par le périphérique.",
            style="ScreenMeta.TLabel",
        ).pack(anchor="w", padx=22, pady=(0, 12))
        choices = ttk.Frame(dialog, style="Root.TFrame")
        choices.pack(fill="both", expand=True, padx=18)
        modes = (
            ("just_works", "Just Works", "Aucun code à saisir"),
            ("confirm", "Confirmation", "Comparer puis accepter le code affiché"),
            ("pin", "PIN", "Code texte ou numérique, 1 à 16 caractères"),
            ("passkey", "Passkey", "Nombre de 0 à 999999"),
        )
        def choose(mode: str) -> None:
            selection["mode"] = mode
            dialog.destroy()
        for index, (mode, label, hint) in enumerate(modes):
            cell = ttk.Frame(choices, style="Surface.TFrame", padding=(8, 7))
            cell.grid(
                row=index // 2,
                column=index % 2,
                sticky="nsew",
                padx=4,
                pady=4,
            )
            choices.columnconfigure(index % 2, weight=1, uniform="pairing-modes")
            choices.rowconfigure(index // 2, weight=1)
            ttk.Button(
                cell,
                text=label,
                style="Touch.TButton",
                command=lambda selected=mode: choose(selected),
            ).pack(fill="x")
            ttk.Label(
                cell,
                text=hint,
                style="Muted.TLabel",
                wraplength=250,
            ).pack(anchor="w", pady=(6, 0))
        ttk.Button(
            dialog,
            text="Annuler",
            style="Touch.TButton",
            command=dialog.destroy,
        ).pack(fill="x", padx=22, pady=(10, 18))
        dialog.geometry("680x390")
        dialog.wait_window()

        mode = selection["mode"]
        if mode is None:
            return None
        if mode == "just_works":
            if not TouchConfirmDialog.ask(
                parent,
                f"Just Works · {name}",
                "Vérifiez que vous associez le bon appareil. Aucun code ne sera demandé.",
            ):
                return None
            return (mode, None)
        if mode == "confirm":
            return (mode, None)
        secret = TouchSecretDialog.ask(
            parent,
            f"{'Passkey' if mode == 'passkey' else 'PIN'} · {name}",
            numeric_only=mode == "passkey",
            max_length=6 if mode == "passkey" else 16,
        )
        return (mode, secret) if secret is not None else None


class BluetoothDetailsDialog:
    @staticmethod
    def show(parent, device: BluetoothDeviceView) -> None:
        DetailsDialog.show(
            parent,
            device.name,
            f"{device.address} · {device.device_type} · {device.rssi}",
            (
                (
                    "État Bluetooth",
                    (
                        ("Adresse", device.address),
                        ("Nom / alias", device.name),
                        ("RSSI", device.rssi),
                        ("Type", device.device_type),
                        ("Pairé", device.paired),
                        ("Fiable", device.trusted),
                        ("Connecté", device.connected),
                        ("Bloqué", device.blocked),
                        ("Appairage historique", device.legacy_pairing),
                        ("Icône BlueZ", device.icon),
                    ),
                ),
                ("Services UUID", tuple((str(index + 1), value) for index, value in enumerate(device.uuids))),
                ("Données fabricant", device.manufacturer_data),
                ("Données de service", device.service_data),
            ),
        )


class BluetoothConfirmationDialog:
    @staticmethod
    def handle(
        parent,
        name: str,
        confirmation: BluetoothPairingConfirmation,
    ) -> None:
        dialog = tk.Toplevel(parent)
        dialog.title(f"Confirmation · {name}")
        dialog.configure(background="#0B1016")
        dialog.transient(parent.winfo_toplevel())
        dialog.grab_set()
        ttk.Label(
            dialog,
            text=f"Confirmation · {name}",
            style="ScreenTitle.TLabel",
        ).pack(anchor="w", padx=24, pady=(20, 6))
        instruction = ttk.Label(
            dialog,
            text="En attente du code de comparaison BlueZ…",
            style="ScreenMeta.TLabel",
            wraplength=560,
        )
        instruction.pack(anchor="w", padx=24)
        code = ttk.Label(
            dialog,
            text="— — — — — —",
            style="ScreenTitle.TLabel",
        )
        code.pack(pady=18)
        buttons = ttk.Frame(dialog, style="Root.TFrame")
        buttons.pack(fill="x", padx=24, pady=(0, 20))
        poll_handle: dict[str, str | None] = {"id": None}

        def finish(accepted: bool) -> None:
            confirmation.respond(accepted)
            if poll_handle["id"] is not None:
                try:
                    dialog.after_cancel(poll_handle["id"])
                except tk.TclError:
                    pass
            dialog.destroy()

        reject = ttk.Button(
            buttons,
            text="Refuser",
            style="Touch.TButton",
            command=lambda: finish(False),
        )
        reject.pack(side="left", expand=True, fill="x", padx=(0, 6))
        accept = ttk.Button(
            buttons,
            text="Confirmer",
            style="Accent.TButton",
            command=lambda: finish(True),
        )
        accept.pack(side="left", expand=True, fill="x", padx=(6, 0))
        reject.state(["disabled"])
        accept.state(["disabled"])

        def schedule_poll(delay: int = 100) -> None:
            poll_handle["id"] = dialog.after(delay, poll)

        def poll() -> None:
            poll_handle["id"] = None
            challenge = confirmation.poll_challenge()
            if challenge is not None:
                code.configure(text=" ".join(challenge.zfill(6)))
                instruction.configure(
                    text=(
                        "Comparez ce code avec celui du périphérique. "
                        "Confirmez uniquement s'ils sont identiques."
                    )
                )
                reject.state(["!disabled"])
                accept.state(["!disabled"])
                schedule_poll()
                return
            if confirmation.closed:
                dialog.destroy()
                return
            schedule_poll()

        dialog.protocol("WM_DELETE_WINDOW", lambda: finish(False))
        dialog.geometry("620x260")
        schedule_poll(50)
        dialog.wait_window()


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
