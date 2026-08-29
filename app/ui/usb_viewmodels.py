from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class USBInterfaceView:
    name: str
    number: str
    class_code: str
    subclass_code: str
    protocol_code: str
    driver: str


@dataclass(frozen=True, slots=True)
class USBDeviceView:
    identifier: str
    name: str
    manufacturer: str
    product: str
    serial_number: str
    vendor_id: str
    product_id: str
    bus_device: str
    class_code: str
    subclass_code: str
    protocol_code: str
    speed: str
    sysfs_path: str
    interfaces: tuple[USBInterfaceView, ...]
    device_nodes: tuple[str, ...]
    serial_ports: tuple[str, ...]
    block_devices: tuple[str, ...]
    mount_points: tuple[str, ...]
    capabilities: tuple[str, ...]
    handlers: tuple[str, ...]
    connected: bool


@dataclass(frozen=True, slots=True)
class USBSerialRecordView:
    direction: str
    timestamp: str
    text: str
    hex_data: str
    size: int


@dataclass(frozen=True, slots=True)
class USBSerialView:
    connected: bool
    port: str
    baudrate: int
    bytesize: int
    parity: str
    stopbits: float
    records: tuple[USBSerialRecordView, ...]
    error: str
    buffer_bytes: int
    max_rx_bytes: int


@dataclass(frozen=True, slots=True)
class USBCenterView:
    status: str
    available: bool
    discovered_at: str
    devices: tuple[USBDeviceView, ...]
    serial: USBSerialView
    added: tuple[str, ...]
    removed: tuple[str, ...]
    errors: tuple[str, ...]


def build_usb_center_view(payload: Mapping[str, Any] | None) -> USBCenterView:
    root = _mapping(payload)
    serial = _mapping(root.get("serial"))
    settings = _mapping(serial.get("settings"))
    hotplug = _mapping(root.get("hotplug"))
    return USBCenterView(
        status=str(root.get("status") or "UNAVAILABLE").upper(),
        available=bool(root.get("available", False)),
        discovered_at=str(root.get("discovered_at") or "—"),
        devices=tuple(_device(item) for item in _mappings(root.get("devices"))),
        serial=USBSerialView(
            connected=bool(serial.get("connected", False)),
            port=str(settings.get("port") or ""),
            baudrate=_integer(settings.get("baudrate"), 115200),
            bytesize=_integer(settings.get("bytesize"), 8),
            parity=str(settings.get("parity") or "N"),
            stopbits=_float(settings.get("stopbits"), 1.0),
            records=tuple(
                USBSerialRecordView(
                    direction=str(item.get("direction") or "RX"),
                    timestamp=str(item.get("timestamp") or "—"),
                    text=str(item.get("text") or ""),
                    hex_data=str(item.get("hex") or ""),
                    size=_integer(item.get("size"), 0),
                )
                for item in _mappings(serial.get("records"))
            ),
            error=str(serial.get("error") or ""),
            buffer_bytes=_integer(serial.get("buffer_bytes"), 0),
            max_rx_bytes=_integer(serial.get("max_rx_bytes"), 65_536),
        ),
        added=tuple(str(item) for item in _sequence(hotplug.get("added"))),
        removed=tuple(str(item) for item in _sequence(hotplug.get("removed"))),
        errors=tuple(
            str(item.get("message") or item.get("error_type") or "Erreur USB")
            for item in _mappings(root.get("errors"))
        ),
    )


def _device(item: Mapping[str, Any]) -> USBDeviceView:
    return USBDeviceView(
        identifier=str(item.get("id") or "usb-device"),
        name=str(item.get("display_name") or item.get("product") or "Périphérique USB"),
        manufacturer=str(item.get("manufacturer") or "—"),
        product=str(item.get("product") or "—"),
        serial_number=str(item.get("serial_number") or "—"),
        vendor_id=str(item.get("vendor_id_hex") or "????"),
        product_id=str(item.get("product_id_hex") or "????"),
        bus_device=f"{_integer(item.get('bus_number'), 0):03d}:{_integer(item.get('device_number'), 0):03d}",
        class_code=_hex_code(item.get("class")),
        subclass_code=_hex_code(item.get("subclass")),
        protocol_code=_hex_code(item.get("protocol")),
        speed=str(item.get("speed_mbps") or "—"),
        sysfs_path=str(item.get("sysfs_path") or "—"),
        interfaces=tuple(
            USBInterfaceView(
                name=str(interface.get("name") or "interface"),
                number=_hex_code(interface.get("number")),
                class_code=_hex_code(interface.get("class")),
                subclass_code=_hex_code(interface.get("subclass")),
                protocol_code=_hex_code(interface.get("protocol")),
                driver=str(interface.get("driver") or "—"),
            )
            for interface in _mappings(item.get("interfaces"))
        ),
        device_nodes=tuple(str(value) for value in _sequence(item.get("device_nodes"))),
        serial_ports=tuple(str(value) for value in _sequence(item.get("serial_ports"))),
        block_devices=tuple(str(value) for value in _sequence(item.get("block_devices"))),
        mount_points=tuple(str(value) for value in _sequence(item.get("mount_points"))),
        capabilities=tuple(str(value) for value in _sequence(item.get("capabilities"))),
        handlers=tuple(str(value) for value in _sequence(item.get("handlers"))),
        connected=bool(item.get("connected", True)),
    )


def _hex_code(value: object) -> str:
    if isinstance(value, bool) or value is None:
        return "—"
    try:
        return f"0x{int(value):02X}"
    except (TypeError, ValueError):
        return "—"


def _mapping(value: object) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _mappings(value: object) -> tuple[Mapping[str, Any], ...]:
    return tuple(_mapping(item) for item in _sequence(value))


def _sequence(value: object) -> Sequence[Any]:
    return value if isinstance(value, Sequence) and not isinstance(value, (str, bytes)) else ()


def _integer(value: object, default: int) -> int:
    if isinstance(value, bool):
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _float(value: object, default: float) -> float:
    if isinstance(value, bool):
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default
