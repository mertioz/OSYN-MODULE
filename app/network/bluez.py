from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Any

from app.network.command import CommandExecutor, SubprocessCommandRunner
from app.network.errors import NetworkBackendError
from app.network.models import (
    BluetoothController,
    BluetoothDevice,
    BluetoothPairingRequest,
    PairingMode,
    normalize_mac,
)


ANSI_PATTERN = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
DEVICE_PATTERN = re.compile(
    r"(?:Device|\[NEW\]\s+Device|\[CHG\]\s+Device)\s+"
    r"((?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2})(?:\s+(.+))?"
)
RSSI_PATTERN = re.compile(
    r"(?:\[CHG\]\s+Device\s+)?((?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2})\s+RSSI:\s*(-?\d+)"
)
MAX_BLUETOOTH_DEVICES = 24
MAX_ENRICHED_DEVICES = 8


@dataclass(frozen=True, slots=True)
class BluetoothRfkillState:
    available: bool
    soft_blocked: bool
    hard_blocked: bool

    def to_dict(self) -> dict[str, bool]:
        return {
            "available": self.available,
            "soft_blocked": self.soft_blocked,
            "hard_blocked": self.hard_blocked,
        }


def parse_bluetooth_controller(value: str) -> BluetoothController:
    address: str | None = None
    name = "Bluetooth"
    properties: dict[str, str] = {}
    for raw_line in _clean(value).splitlines():
        line = raw_line.strip()
        if line.startswith("Controller "):
            fields = line.split(maxsplit=2)
            if len(fields) >= 2:
                try:
                    address = normalize_mac(fields[1])
                except ValueError:
                    address = None
            if len(fields) == 3:
                name = fields[2]
        elif ":" in line:
            key, item = line.split(":", 1)
            properties[key.strip()] = item.strip()
    return BluetoothController(
        address=address,
        name=properties.get("Alias") or properties.get("Name") or name,
        powered=_boolean(properties.get("Powered")),
        discovering=_boolean(properties.get("Discovering")),
        pairable=_boolean(properties.get("Pairable")),
        discoverable=_boolean(properties.get("Discoverable")),
        power_state=(properties.get("PowerState") or None),
    )


def parse_bluetooth_rfkill(value: str) -> BluetoothRfkillState:
    soft_states: list[bool] = []
    hard_states: list[bool] = []
    for raw_line in _clean(value).splitlines():
        line = raw_line.strip()
        if ":" not in line:
            continue
        key, item = line.split(":", 1)
        if key.strip().casefold() == "soft blocked":
            soft_states.append(_boolean(item))
        elif key.strip().casefold() == "hard blocked":
            hard_states.append(_boolean(item))
    return BluetoothRfkillState(
        available=bool(soft_states or hard_states),
        soft_blocked=any(soft_states),
        hard_blocked=any(hard_states),
    )


def parse_bluetooth_device(value: str, address: str | None = None) -> BluetoothDevice:
    properties: dict[str, str] = {}
    uuids: list[str] = []
    manufacturer: dict[str, str] = {}
    service_data: dict[str, str] = {}
    resolved_address = address
    current_metadata: tuple[str, str] | None = None
    for raw_line in _clean(value).splitlines():
        line = raw_line.strip()
        match = DEVICE_PATTERN.search(line)
        if match and resolved_address is None:
            resolved_address = match.group(1)
        if ":" not in line:
            continue
        key, item = line.split(":", 1)
        key = key.strip()
        item = item.strip()
        if key == "UUID":
            uuid_value = item.rsplit("(", 1)[-1].rstrip(")") if "(" in item else item
            if uuid_value:
                uuids.append(uuid_value)
        elif key in {"ManufacturerData Key", "ManufacturerData.Key"}:
            current_metadata = ("manufacturer", item)
        elif key in {"ServiceData Key", "ServiceData.Key"}:
            current_metadata = ("service", item)
        elif key in {"ManufacturerData Value", "ManufacturerData.Value", "ServiceData Value", "ServiceData.Value"}:
            if current_metadata is not None:
                target = manufacturer if current_metadata[0] == "manufacturer" else service_data
                target[current_metadata[1]] = item[:256]
        else:
            properties[key] = item
    if resolved_address is None:
        raise ValueError("adresse Bluetooth absente")
    address_type = properties.get("AddressType", "").casefold()
    has_class = bool(properties.get("Class"))
    if address_type == "random" and not has_class:
        device_type = "BLE"
    elif has_class and address_type != "random":
        device_type = "CLASSIC"
    elif address_type or has_class:
        device_type = "DUAL"
    else:
        device_type = "UNKNOWN"
    return BluetoothDevice(
        address=resolved_address,
        name=properties.get("Alias") or properties.get("Name") or resolved_address,
        rssi=_optional_int(properties.get("RSSI")),
        device_type=device_type,
        icon=properties.get("Icon"),
        paired=_boolean(properties.get("Paired")),
        trusted=_boolean(properties.get("Trusted")),
        connected=_boolean(properties.get("Connected")),
        blocked=_boolean(properties.get("Blocked")),
        legacy_pairing=_boolean(properties.get("LegacyPairing")),
        uuids=tuple(dict.fromkeys(uuids)),
        manufacturer_data=manufacturer,
        service_data=service_data,
    )


def parse_scan_addresses(value: str) -> tuple[tuple[str, str], ...]:
    devices: dict[str, str] = {}
    rssi: dict[str, int] = {}
    for line in _clean(value).splitlines():
        rssi_match = RSSI_PATTERN.search(line)
        if rssi_match:
            rssi[rssi_match.group(1).upper()] = int(rssi_match.group(2))
        match = DEVICE_PATTERN.search(line)
        if match:
            address = match.group(1).upper()
            label = (match.group(2) or address).strip()
            if not label.startswith(("RSSI:", "ManufacturerData", "ServiceData")):
                devices[address] = label
    return tuple(devices.items())[:MAX_BLUETOOTH_DEVICES]


class BlueZBackend:
    backend_name = "BlueZ"

    def __init__(self, runner: CommandExecutor | None = None) -> None:
        self._runner = runner or SubprocessCommandRunner()

    def status(self) -> dict[str, Any]:
        controller = parse_bluetooth_controller(
            self._run(("bluetoothctl", "--timeout", "4", "show"), "controller.status", 6)
        )
        rfkill = BluetoothRfkillState(False, False, False)
        rfkill_error = None
        if controller.address:
            try:
                rfkill = self._rfkill_status()
            except NetworkBackendError as exc:
                rfkill_error = exc.to_dict()
            controller = replace(
                controller,
                rfkill_available=rfkill.available,
                soft_blocked=rfkill.soft_blocked,
                hard_blocked=rfkill.hard_blocked,
            )
        devices = (
            self.list_known_devices(limit=12, enrich=False)
            if controller.address
            else ()
        )
        if devices:
            paired, paired_error = self._safe_filtered_addresses("Paired")
            trusted, trusted_error = self._safe_filtered_addresses("Trusted")
            connected, connected_error = self._safe_filtered_addresses("Connected")
            devices = tuple(
                replace(
                    device,
                    paired=device.address in paired if paired is not None else device.paired,
                    trusted=device.address in trusted if trusted is not None else device.trusted,
                    connected=device.address in connected if connected is not None else device.connected,
                )
                for device in devices
            )
            device_state_errors = tuple(
                error
                for error in (paired_error, trusted_error, connected_error)
                if error is not None
            )
        else:
            device_state_errors = ()
        return {
            "status": "AVAILABLE" if controller.address else "UNAVAILABLE",
            "backend": self.backend_name,
            "controller": controller.to_dict(),
            "rfkill": {
                **rfkill.to_dict(),
                **({"error": rfkill_error} if rfkill_error else {}),
            },
            "devices": [item.to_dict() for item in devices],
            **({"device_state_errors": list(device_state_errors)} if device_state_errors else {}),
        }

    def scan(self, duration: int = 8) -> tuple[BluetoothDevice, ...]:
        if not 3 <= duration <= 30:
            raise ValueError("duree de scan Bluetooth attendue entre 3 et 30 secondes")
        output = self._run(
            ("bluetoothctl", "--timeout", str(duration), "scan", "on"),
            "discovery.scan",
            duration + 4,
        )
        discovered = dict(parse_scan_addresses(output))
        devices_output = self._run(
            ("bluetoothctl", "--timeout", "4", "devices"),
            "devices.list",
            6,
        )
        discovered.update(dict(parse_scan_addresses(devices_output)))
        devices: list[BluetoothDevice] = []
        for index, (address, name) in enumerate(
            tuple(discovered.items())[:MAX_BLUETOOTH_DEVICES]
        ):
            if index < MAX_ENRICHED_DEVICES:
                try:
                    devices.append(self.info(address))
                    continue
                except Exception:
                    pass
            devices.append(BluetoothDevice(address=address, name=name))
        return tuple(devices)

    def list_known_devices(
        self,
        limit: int = 24,
        *,
        enrich: bool = True,
    ) -> tuple[BluetoothDevice, ...]:
        if not 1 <= limit <= MAX_BLUETOOTH_DEVICES:
            raise ValueError("limite Bluetooth invalide")
        output = self._run(
            ("bluetoothctl", "--timeout", "4", "devices"),
            "devices.list",
            6,
        )
        devices = []
        for index, (address, name) in enumerate(parse_scan_addresses(output)[:limit]):
            if enrich and index < MAX_ENRICHED_DEVICES:
                try:
                    devices.append(self.info(address))
                    continue
                except Exception:
                    pass
            devices.append(BluetoothDevice(address=address, name=name))
        return tuple(devices)

    def info(self, address: str) -> BluetoothDevice:
        normalized = normalize_mac(address)
        output = self._run(
            ("bluetoothctl", "--timeout", "4", "info", normalized),
            "device.info",
            6,
        )
        return parse_bluetooth_device(output, normalized)

    def _filtered_addresses(self, property_name: str) -> set[str]:
        output = self._run(
            ("bluetoothctl", "--timeout", "4", "devices", property_name),
            f"devices.{property_name.casefold()}",
            6,
        )
        return {address for address, _name in parse_scan_addresses(output)}

    def _safe_filtered_addresses(
        self,
        property_name: str,
    ) -> tuple[set[str] | None, dict[str, Any] | None]:
        try:
            return self._filtered_addresses(property_name), None
        except NetworkBackendError as exc:
            return None, exc.to_dict()

    def set_powered(self, powered: bool) -> dict[str, Any]:
        if powered:
            rfkill = self._require_rfkill_state()
            if rfkill.hard_blocked:
                raise NetworkBackendError(
                    "HARD_BLOCKED",
                    self.backend_name,
                    "controller.power",
                    "Bluetooth est bloque materiellement et ne peut pas etre active par logiciel",
                )
            if rfkill.soft_blocked:
                raise NetworkBackendError(
                    "SOFT_BLOCKED",
                    self.backend_name,
                    "controller.power",
                    "Bluetooth est bloque par logiciel; utilisez l'action de deblocage explicite",
                )
        self._run(
            ("bluetoothctl", "--timeout", "8", "power", "on" if powered else "off"),
            "controller.power",
            10,
        )
        return {"operation": "bluetooth.power", "powered": powered}

    def unblock_soft(self) -> dict[str, Any]:
        rfkill = self._require_rfkill_state()
        if rfkill.hard_blocked:
            raise NetworkBackendError(
                "HARD_BLOCKED",
                self.backend_name,
                "controller.rfkill_unblock",
                "blocage materiel Bluetooth: aucune tentative de contournement logiciel",
            )
        if not rfkill.soft_blocked:
            return {
                "operation": "bluetooth.rfkill_unblock",
                "status": "UNCHANGED",
            }
        self._run(
            ("rfkill", "unblock", "bluetooth"),
            "controller.rfkill_unblock",
            8,
        )
        updated = self._require_rfkill_state()
        if updated.hard_blocked:
            raise NetworkBackendError(
                "HARD_BLOCKED",
                self.backend_name,
                "controller.rfkill_unblock",
                "Bluetooth reste bloque materiellement",
            )
        if updated.soft_blocked:
            raise NetworkBackendError(
                "SOFT_BLOCKED",
                self.backend_name,
                "controller.rfkill_unblock",
                "le blocage logiciel Bluetooth est toujours actif",
                retryable=True,
            )
        return {
            "operation": "bluetooth.rfkill_unblock",
            "status": "UNBLOCKED",
        }

    def pair(self, request: BluetoothPairingRequest) -> dict[str, Any]:
        if not request.accepted:
            if request.secret is not None:
                request.secret.clear()
            return {"operation": "bluetooth.pair", "status": "CANCELLED", "address": request.address}
        capability = {
            PairingMode.JUST_WORKS: "NoInputNoOutput",
            PairingMode.CONFIRM: "DisplayYesNo",
            PairingMode.PIN: "KeyboardOnly",
            PairingMode.PASSKEY: "KeyboardOnly",
        }[request.mode]
        secret = request.secret
        interactive_confirmation = (
            request.confirmation.request
            if request.mode is PairingMode.CONFIRM
            and request.confirmation is not None
            else None
        )
        input_text = (
            None
            if secret is not None or interactive_confirmation is not None
            else "yes\n"
        )
        try:
            self._runner.run(
                (
                    "bluetoothctl",
                    "--agent",
                    capability,
                    "--timeout",
                    "60",
                    "pair",
                    request.address,
                ),
                timeout=65,
                backend=self.backend_name,
                operation="device.pair",
                secret_input=secret,
                secret_format="{}\n",
                input_text=input_text,
                confirmation=interactive_confirmation,
            )
        finally:
            if secret is not None:
                secret.clear()
        return {"operation": "bluetooth.pair", "status": "PAIRED", "address": request.address}

    def trust(self, address: str, trusted: bool) -> dict[str, Any]:
        normalized = normalize_mac(address)
        self._run(
            ("bluetoothctl", "--timeout", "10", "trust" if trusted else "untrust", normalized),
            "device.trust",
            12,
        )
        return {"operation": "bluetooth.trust", "trusted": trusted, "address": normalized}

    def connect(self, address: str, connected: bool) -> dict[str, Any]:
        normalized = normalize_mac(address)
        self._run(
            ("bluetoothctl", "--timeout", "25", "connect" if connected else "disconnect", normalized),
            "device.connect" if connected else "device.disconnect",
            30,
        )
        return {
            "operation": "bluetooth.connect" if connected else "bluetooth.disconnect",
            "connected": connected,
            "address": normalized,
        }

    def remove(self, address: str) -> dict[str, Any]:
        normalized = normalize_mac(address)
        self._run(
            ("bluetoothctl", "--timeout", "12", "remove", normalized),
            "device.remove",
            15,
        )
        return {"operation": "bluetooth.remove", "status": "REMOVED", "address": normalized}

    def _run(self, args: Sequence[str], operation: str, timeout: float) -> str:
        return self._runner.run(
            args,
            timeout=timeout,
            backend=self.backend_name,
            operation=operation,
        ).stdout

    def _rfkill_status(self) -> BluetoothRfkillState:
        return parse_bluetooth_rfkill(
            self._run(
                ("rfkill", "list", "bluetooth"),
                "controller.rfkill_status",
                5,
            )
        )

    def _require_rfkill_state(self) -> BluetoothRfkillState:
        state = self._rfkill_status()
        if not state.available:
            raise NetworkBackendError(
                "RFKILL_UNAVAILABLE",
                self.backend_name,
                "controller.rfkill_status",
                "etat rfkill Bluetooth indisponible",
            )
        return state


def _clean(value: str) -> str:
    return ANSI_PATTERN.sub("", value).replace("\r", "")


def _boolean(value: str | None) -> bool:
    return (value or "").strip().casefold() in {"yes", "true", "1", "on"}


def _optional_int(value: str | None) -> int | None:
    if value is None:
        return None
    try:
        return int(value.strip())
    except ValueError:
        return None
