from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class WifiAccessPointView:
    ssid: str
    bssid: str
    signal: int
    frequency_mhz: int | None
    channel_band: str
    security: str
    active: bool
    saved: bool


@dataclass(frozen=True, slots=True)
class SavedNetworkView:
    name: str
    uuid: str
    ssid: str
    interface: str
    active: bool


@dataclass(frozen=True, slots=True)
class NetworkInterfaceView:
    name: str
    state: str
    connection: str
    mac: str
    ipv4: str
    ipv6: str
    gateway: str
    dns: str
    routes: str
    ip_method: str


@dataclass(frozen=True, slots=True)
class BluetoothControllerView:
    available: bool
    name: str
    address: str
    powered: bool
    discovering: bool
    state: str
    soft_blocked: bool
    hard_blocked: bool


@dataclass(frozen=True, slots=True)
class BluetoothDeviceView:
    address: str
    name: str
    rssi: str
    device_type: str
    icon: str
    paired: bool
    trusted: bool
    connected: bool
    blocked: bool
    legacy_pairing: bool
    uuids: tuple[str, ...]
    manufacturer_data: tuple[tuple[str, str], ...]
    service_data: tuple[tuple[str, str], ...]
    metadata: str


@dataclass(frozen=True, slots=True)
class NetworkCenterView:
    status: str
    wifi_available: bool
    wifi_radio_enabled: bool | None
    wifi_interfaces: tuple[NetworkInterfaceView, ...]
    access_points: tuple[WifiAccessPointView, ...]
    current_wifi: WifiAccessPointView | None
    saved_wifi: tuple[SavedNetworkView, ...]
    bluetooth: BluetoothControllerView
    bluetooth_devices: tuple[BluetoothDeviceView, ...]
    lan_available: bool
    lan_interfaces: tuple[NetworkInterfaceView, ...]
    lan_profiles: tuple[SavedNetworkView, ...]
    errors: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ControlPresentation:
    status: str
    label: str
    action: str | None


def wifi_control_presentation(view: NetworkCenterView) -> ControlPresentation:
    connected = view.current_wifi is not None or any(
        "connected" in interface.state.casefold() for interface in view.wifi_interfaces
    )
    if view.wifi_radio_enabled is False:
        return ControlPresentation("DISABLED", "DÉSACTIVÉ", "Activer")
    if view.wifi_radio_enabled is True:
        if connected:
            return ControlPresentation("AVAILABLE", "CONNECTÉ", "Désactiver")
        return ControlPresentation("AVAILABLE", "ACTIVÉ", "Désactiver")
    if not view.wifi_available:
        return ControlPresentation("UNAVAILABLE", "INDISPONIBLE", None)
    if connected:
        return ControlPresentation("AVAILABLE", "CONNECTÉ", None)
    return ControlPresentation("UNKNOWN", "ÉTAT INCONNU", None)


def bluetooth_control_presentation(
    controller: BluetoothControllerView,
) -> ControlPresentation:
    if controller.state == "SOFT_BLOCKED":
        return ControlPresentation("ERROR", "BLOCAGE LOGICIEL", "Débloquer")
    if controller.state == "HARD_BLOCKED":
        return ControlPresentation("ERROR", "BLOCAGE MATÉRIEL", None)
    if controller.state == "POWERED_OFF":
        return ControlPresentation("DISABLED", "DÉSACTIVÉ", "Allumer")
    if controller.state == "POWERED_ON":
        return ControlPresentation("AVAILABLE", "ACTIVÉ", "Éteindre")
    return ControlPresentation("UNAVAILABLE", "INDISPONIBLE", None)


def wifi_access_point_action(access_point: WifiAccessPointView) -> str:
    return "Connecté" if access_point.active else "Connecter"


def saved_network_action(profile: SavedNetworkView) -> str:
    return "Connecté" if profile.active else "Connecter"


def bluetooth_device_action(device: BluetoothDeviceView) -> str:
    if not device.paired:
        return "Pairer"
    return "Déconnecter" if device.connected else "Connecter"


def build_network_center_view(payload: Mapping[str, Any] | None) -> NetworkCenterView:
    root = _mapping(payload)
    wifi = _mapping(root.get("wifi"))
    bluetooth = _mapping(root.get("bluetooth"))
    controller = _mapping(bluetooth.get("controller"))
    rfkill = _mapping(bluetooth.get("rfkill"))
    controller_state = str(
        controller.get("state") or _legacy_bluetooth_state(controller)
    )
    lan = _mapping(root.get("lan"))
    errors: list[str] = []
    for section in (root, wifi, bluetooth, rfkill, lan):
        error = _mapping(section.get("error"))
        if error.get("message"):
            errors.append(_backend_error_text(error))
    radio_error = _mapping(wifi.get("radio_error"))
    if radio_error.get("message"):
        errors.append(_backend_error_text(radio_error))
    for item in _mappings(bluetooth.get("device_state_errors")):
        if item.get("message"):
            errors.append(_backend_error_text(item))
    wifi_interfaces = tuple(_interface_view(item) for item in _mappings(wifi.get("interfaces")))
    lan_interfaces = tuple(_interface_view(item) for item in _mappings(lan.get("interfaces")))
    active_connections = {item.connection for item in wifi_interfaces if item.connection}
    access_points = tuple(
        WifiAccessPointView(
            ssid=str(item.get("ssid") or "Réseau masqué"),
            bssid=str(item.get("bssid") or ""),
            signal=_safe_signal(item.get("signal")),
            frequency_mhz=_optional_int(item.get("frequency_mhz")),
            channel_band=_channel_band(item),
            security=str(item.get("security") or "INCONNU"),
            active=bool(item.get("active", False)),
            saved=bool(item.get("saved", False)),
        )
        for item in _mappings(wifi.get("access_points"))
    )
    current_payload = _mapping(wifi.get("current"))
    current_wifi = next((item for item in access_points if item.active), None)
    if current_wifi is None and current_payload:
        current_wifi = WifiAccessPointView(
            ssid=str(current_payload.get("ssid") or "Réseau masqué"),
            bssid=str(current_payload.get("bssid") or ""),
            signal=_safe_signal(current_payload.get("signal")),
            frequency_mhz=_optional_int(current_payload.get("frequency_mhz")),
            channel_band=_channel_band(current_payload),
            security=str(current_payload.get("security") or "INCONNU"),
            active=True,
            saved=bool(current_payload.get("saved", False)),
        )
    return NetworkCenterView(
        status=str(root.get("status") or "UNAVAILABLE").upper(),
        wifi_available=bool(wifi.get("available", False)),
        wifi_radio_enabled=_optional_bool(wifi.get("radio_enabled")),
        wifi_interfaces=wifi_interfaces,
        access_points=access_points,
        current_wifi=current_wifi,
        saved_wifi=tuple(
            SavedNetworkView(
                name=str(item.get("name") or "Profil Wi-Fi"),
                uuid=str(item.get("uuid") or ""),
                ssid=str(item.get("ssid") or item.get("name") or "Wi-Fi"),
                interface=str(item.get("interface") or ""),
                active=str(item.get("name") or "") in active_connections,
            )
            for item in _mappings(wifi.get("saved"))
        ),
        bluetooth=BluetoothControllerView(
            available=(
                bluetooth.get("status") == "AVAILABLE"
                and bool(controller)
                and controller_state != "UNAVAILABLE"
            ),
            name=str(controller.get("name") or "Bluetooth"),
            address=str(controller.get("address") or "Indisponible"),
            powered=bool(controller.get("powered", False)),
            discovering=bool(controller.get("discovering", False)),
            state=controller_state,
            soft_blocked=bool(controller.get("soft_blocked", False)),
            hard_blocked=bool(controller.get("hard_blocked", False)),
        ),
        bluetooth_devices=tuple(_bluetooth_device_view(item) for item in _mappings(bluetooth.get("devices"))),
        lan_available=bool(lan.get("available", False)),
        lan_interfaces=lan_interfaces,
        lan_profiles=tuple(
            SavedNetworkView(
                name=str(item.get("name") or "Profil LAN"),
                uuid=str(item.get("uuid") or ""),
                ssid="",
                interface=str(item.get("interface") or ""),
                active=str(item.get("name") or "")
                in {interface.connection for interface in lan_interfaces},
            )
            for item in _mappings(lan.get("profiles"))
        ),
        errors=tuple(dict.fromkeys(errors)),
    )


def _interface_view(item: Mapping[str, Any]) -> NetworkInterfaceView:
    return NetworkInterfaceView(
        name=str(item.get("name") or "interface"),
        state=str(item.get("state") or "inconnu"),
        connection=str(item.get("connection") or ""),
        mac=str(item.get("mac") or "Indisponible"),
        ipv4=_joined(item.get("ipv4")),
        ipv6=_joined(item.get("ipv6")),
        gateway=str(item.get("gateway4") or item.get("gateway6") or "Indisponible"),
        dns=_joined(item.get("dns")),
        routes=_joined(item.get("routes")),
        ip_method=str(item.get("ip_method") or "unknown").upper(),
    )


def _legacy_bluetooth_state(controller: Mapping[str, Any]) -> str:
    if not controller.get("address"):
        return "UNAVAILABLE"
    return "POWERED_ON" if controller.get("powered") else "POWERED_OFF"


def _bluetooth_device_view(item: Mapping[str, Any]) -> BluetoothDeviceView:
    uuids = tuple(str(value) for value in _sequence(item.get("uuids")))
    manufacturer = _mapping(item.get("manufacturer_data"))
    service_data = _mapping(item.get("service_data"))
    metadata_parts = []
    if uuids:
        metadata_parts.append(f"{len(uuids)} service(s)")
    if manufacturer:
        metadata_parts.append(f"{len(manufacturer)} fabricant(s)")
    if service_data:
        metadata_parts.append(f"{len(service_data)} annonce(s)")
    return BluetoothDeviceView(
        address=str(item.get("address") or ""),
        name=str(item.get("name") or item.get("address") or "Périphérique"),
        rssi=(f"{item['rssi']} dBm" if item.get("rssi") is not None else "RSSI indisponible"),
        device_type=str(item.get("type") or "UNKNOWN"),
        icon=str(item.get("icon") or "Indisponible"),
        paired=bool(item.get("paired", False)),
        trusted=bool(item.get("trusted", False)),
        connected=bool(item.get("connected", False)),
        blocked=bool(item.get("blocked", False)),
        legacy_pairing=bool(item.get("legacy_pairing", False)),
        uuids=uuids,
        manufacturer_data=tuple(
            (str(key), str(value)) for key, value in manufacturer.items()
        ),
        service_data=tuple(
            (str(key), str(value)) for key, value in service_data.items()
        ),
        metadata=" · ".join(metadata_parts) or "Aucune métadonnée annoncée",
    )


def _channel_band(item: Mapping[str, Any]) -> str:
    channel = item.get("channel")
    band = str(item.get("band") or "INCONNU")
    return f"Canal {channel} · {band}" if channel is not None else band


def _backend_error_text(error: Mapping[str, Any]) -> str:
    context = tuple(
        str(value)
        for value in (
            error.get("code"),
            error.get("backend"),
            error.get("operation"),
        )
        if value
    )
    message = str(error.get("message") or "Erreur réseau")
    return f"{' · '.join(context)} · {message}" if context else message


def _joined(value: object) -> str:
    items = tuple(str(item) for item in _sequence(value) if str(item))
    return " · ".join(items) if items else "Indisponible"


def _safe_signal(value: object) -> int:
    try:
        return max(0, min(100, int(value)))
    except (TypeError, ValueError):
        return 0


def _optional_int(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _optional_bool(value: object) -> bool | None:
    return value if isinstance(value, bool) else None


def _mapping(value: object) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _mappings(value: object) -> tuple[Mapping[str, Any], ...]:
    return tuple(_mapping(item) for item in _sequence(value))


def _sequence(value: object) -> Sequence[Any]:
    return value if isinstance(value, Sequence) and not isinstance(value, (str, bytes)) else ()
