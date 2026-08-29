from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
from queue import Empty, Full, Queue
from threading import Event
from typing import Any, Mapping


MAC_PATTERN = re.compile(r"^(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}$")


def normalize_mac(value: str) -> str:
    normalized = value.strip().upper()
    if not MAC_PATTERN.fullmatch(normalized):
        raise ValueError("adresse MAC invalide")
    return normalized


class PairingMode(str, Enum):
    JUST_WORKS = "just_works"
    CONFIRM = "confirm"
    PIN = "pin"
    PASSKEY = "passkey"


class BluetoothRadioState(str, Enum):
    POWERED_OFF = "POWERED_OFF"
    SOFT_BLOCKED = "SOFT_BLOCKED"
    HARD_BLOCKED = "HARD_BLOCKED"
    UNAVAILABLE = "UNAVAILABLE"
    POWERED_ON = "POWERED_ON"


@dataclass(slots=True, repr=False)
class SecretText:
    _value: str

    def __post_init__(self) -> None:
        if (
            not isinstance(self._value, str)
            or not self._value
            or any(character in self._value for character in ("\0", "\r", "\n"))
        ):
            raise ValueError("secret vide ou contenant un caractere interdit")

    def reveal(self) -> str:
        return self._value

    def clear(self) -> None:
        self._value = ""

    def __repr__(self) -> str:
        return "SecretText(<redacted>)"


@dataclass(frozen=True, slots=True)
class WifiAccessPoint:
    ssid: str
    bssid: str
    signal: int
    frequency_mhz: int | None
    channel: int | None
    band: str
    security: str
    active: bool = False
    saved: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "ssid": self.ssid,
            "bssid": self.bssid,
            "signal": self.signal,
            "frequency_mhz": self.frequency_mhz,
            "channel": self.channel,
            "band": self.band,
            "security": self.security,
            "active": self.active,
            "saved": self.saved,
        }


@dataclass(frozen=True, slots=True)
class SavedNetwork:
    name: str
    uuid: str
    network_type: str
    interface: str | None
    autoconnect: bool
    ssid: str | None = None
    ipv4_method: str | None = None
    ipv4_addresses: tuple[str, ...] = ()
    ipv4_gateway: str | None = None
    dns: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "uuid": self.uuid,
            "type": self.network_type,
            "interface": self.interface,
            "autoconnect": self.autoconnect,
            "ssid": self.ssid,
            "ipv4_method": self.ipv4_method,
            "ipv4_addresses": list(self.ipv4_addresses),
            "ipv4_gateway": self.ipv4_gateway,
            "dns": list(self.dns),
        }


@dataclass(frozen=True, slots=True)
class NetworkInterface:
    name: str
    interface_type: str
    state: str
    connection: str | None
    mac: str | None = None
    ipv4: tuple[str, ...] = ()
    ipv6: tuple[str, ...] = ()
    gateway4: str | None = None
    gateway6: str | None = None
    dns: tuple[str, ...] = ()
    routes: tuple[str, ...] = ()
    ip_method: str = "unknown"

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "type": self.interface_type,
            "state": self.state,
            "connection": self.connection,
            "mac": self.mac,
            "ipv4": list(self.ipv4),
            "ipv6": list(self.ipv6),
            "gateway4": self.gateway4,
            "gateway6": self.gateway6,
            "dns": list(self.dns),
            "routes": list(self.routes),
            "ip_method": self.ip_method,
        }


@dataclass(frozen=True, slots=True)
class BluetoothController:
    address: str | None
    name: str
    powered: bool
    discovering: bool
    pairable: bool
    discoverable: bool
    power_state: str | None = None
    rfkill_available: bool = False
    soft_blocked: bool = False
    hard_blocked: bool = False

    @property
    def state(self) -> BluetoothRadioState:
        if self.address is None:
            return BluetoothRadioState.UNAVAILABLE
        if self.hard_blocked:
            return BluetoothRadioState.HARD_BLOCKED
        if self.soft_blocked:
            return BluetoothRadioState.SOFT_BLOCKED
        if self.power_state == "off-blocked" and not self.rfkill_available:
            return BluetoothRadioState.UNAVAILABLE
        if self.powered:
            return BluetoothRadioState.POWERED_ON
        return BluetoothRadioState.POWERED_OFF

    def to_dict(self) -> dict[str, Any]:
        return {
            "address": self.address,
            "name": self.name,
            "powered": self.powered,
            "discovering": self.discovering,
            "pairable": self.pairable,
            "discoverable": self.discoverable,
            "power_state": self.power_state,
            "rfkill_available": self.rfkill_available,
            "soft_blocked": self.soft_blocked,
            "hard_blocked": self.hard_blocked,
            "state": self.state.value,
        }


@dataclass(frozen=True, slots=True)
class BluetoothDevice:
    address: str
    name: str
    rssi: int | None = None
    device_type: str = "UNKNOWN"
    icon: str | None = None
    paired: bool = False
    trusted: bool = False
    connected: bool = False
    blocked: bool = False
    legacy_pairing: bool = False
    uuids: tuple[str, ...] = ()
    manufacturer_data: Mapping[str, str] = field(default_factory=dict)
    service_data: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "address", normalize_mac(self.address))
        object.__setattr__(self, "manufacturer_data", dict(self.manufacturer_data))
        object.__setattr__(self, "service_data", dict(self.service_data))

    def to_dict(self) -> dict[str, Any]:
        return {
            "address": self.address,
            "name": self.name,
            "rssi": self.rssi,
            "type": self.device_type,
            "icon": self.icon,
            "paired": self.paired,
            "trusted": self.trusted,
            "connected": self.connected,
            "blocked": self.blocked,
            "legacy_pairing": self.legacy_pairing,
            "uuids": list(self.uuids),
            "manufacturer_data": dict(self.manufacturer_data),
            "service_data": dict(self.service_data),
        }


class BluetoothPairingConfirmation:
    """Ephemeral in-memory handshake for a BlueZ numeric-comparison prompt."""

    def __init__(self) -> None:
        self._challenges: Queue[str] = Queue(maxsize=1)
        self._responses: Queue[bool] = Queue(maxsize=1)
        self._closed = Event()

    @property
    def closed(self) -> bool:
        return self._closed.is_set()

    def request(self, passkey: str, timeout: float = 50) -> bool:
        if not passkey.isdigit() or not 1 <= len(passkey) <= 6:
            raise ValueError("code de confirmation Bluetooth invalide")
        if self.closed:
            return False
        try:
            self._challenges.put(passkey, timeout=min(timeout, 1))
            return self._responses.get(timeout=timeout)
        except (Empty, Full):
            return False

    def poll_challenge(self) -> str | None:
        try:
            return self._challenges.get_nowait()
        except Empty:
            return None

    def respond(self, accepted: bool) -> None:
        if self.closed:
            return
        try:
            self._responses.put_nowait(bool(accepted))
        except Full:
            pass

    def close(self) -> None:
        self._closed.set()
        try:
            self._responses.put_nowait(False)
        except Full:
            pass

    def __repr__(self) -> str:
        return "BluetoothPairingConfirmation(<ephemeral>)"


@dataclass(slots=True, repr=False)
class BluetoothPairingRequest:
    address: str
    mode: PairingMode
    accepted: bool
    secret: SecretText | None = None
    confirmation: BluetoothPairingConfirmation | None = None

    def __post_init__(self) -> None:
        self.address = normalize_mac(self.address)
        if self.mode in {PairingMode.PIN, PairingMode.PASSKEY} and self.secret is None:
            raise ValueError("un PIN ou passkey est requis")
        if self.confirmation is not None and self.mode is not PairingMode.CONFIRM:
            raise ValueError("confirmation interactive reservee au mode confirm")
        if self.mode is PairingMode.PIN and self.secret is not None:
            if len(self.secret.reveal()) > 16:
                raise ValueError("le PIN Bluetooth est limite a 16 caracteres")
        if self.mode is PairingMode.PASSKEY and self.secret is not None:
            value = self.secret.reveal()
            if not value.isdigit() or len(value) > 6 or not 0 <= int(value) <= 999_999:
                raise ValueError("la passkey doit etre comprise entre 000000 et 999999")

    def __repr__(self) -> str:
        return (
            "BluetoothPairingRequest(address={!r}, mode={!r}, accepted={!r}, "
            "secret=<redacted>)"
        ).format(self.address, self.mode, self.accepted)
