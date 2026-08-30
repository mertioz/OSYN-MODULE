from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True, slots=True)
class DeviceView:
    identifier: str
    name: str
    connection: str
    state: str
    connected: bool
    manufacturer: str
    product: str
    serial_number: str
    capabilities: tuple[str, ...]
    actions: tuple[str, ...]
    serial_ports: tuple[str, ...]
    mount_points: tuple[str, ...]
    metadata: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class DeviceCenterView:
    revision: int
    devices: tuple[DeviceView, ...]

    def find(self, identifier: str) -> DeviceView | None:
        return next((item for item in self.devices if item.identifier == identifier), None)


@dataclass(frozen=True, slots=True)
class DeviceFileEntryView:
    name: str
    path: str
    kind: str
    size_bytes: int | None


@dataclass(frozen=True, slots=True)
class DeviceDirectoryView:
    device_id: str
    path: str
    entries: tuple[DeviceFileEntryView, ...]
    truncated: bool
    error: str
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class DeviceSourceView:
    device_id: str
    name: str
    kind: str
    target: str
    connected: bool


@dataclass(frozen=True, slots=True)
class DeviceFilesView:
    sources: tuple[DeviceSourceView, ...]
    listings: Mapping[str, DeviceDirectoryView]


@dataclass(frozen=True, slots=True)
class MicrocontrolView:
    status: str
    current: Mapping[str, Any]
    controllers: tuple[Mapping[str, Any], ...]
    protocol: Mapping[str, Any]


@dataclass(frozen=True, slots=True)
class WirelessBackendView:
    identifier: str
    name: str
    family: str
    description: str
    state: str
    available: bool
    device_ids: tuple[str, ...]
    actions: tuple[str, ...]
    missing_capabilities: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class WirelessCenterView:
    status: str
    backends: tuple[WirelessBackendView, ...]
    capture_count: int
    session_count: int
    safety: Mapping[str, Any]


def build_device_center_view(payload: Mapping[str, Any] | None) -> DeviceCenterView:
    root = _mapping(payload)
    devices = []
    for item in _mappings(root.get("devices")):
        endpoints = _mapping(item.get("endpoints"))
        devices.append(
            DeviceView(
                identifier=str(item.get("id") or "device"),
                name=str(item.get("name") or "Appareil"),
                connection=str(item.get("connection") or "Inconnue"),
                state=str(item.get("state") or "UNKNOWN").upper(),
                connected=bool(item.get("connected", False)),
                manufacturer=str(item.get("manufacturer") or "—"),
                product=str(item.get("product") or "—"),
                serial_number=str(item.get("serial_number") or "—"),
                capabilities=tuple(str(value) for value in _sequence(item.get("capabilities"))),
                actions=tuple(str(value) for value in _sequence(item.get("actions"))),
                serial_ports=tuple(str(value) for value in _sequence(endpoints.get("serial"))),
                mount_points=tuple(str(value) for value in _sequence(endpoints.get("mount"))),
                metadata=dict(_mapping(item.get("metadata"))),
            )
        )
    return DeviceCenterView(_integer(root.get("revision")), tuple(devices))


def build_device_files_view(payload: Mapping[str, Any] | None) -> DeviceFilesView:
    root = _mapping(payload)
    sources = tuple(
        DeviceSourceView(
            str(item.get("device_id") or "device"),
            str(item.get("name") or "Appareil"),
            str(item.get("kind") or "unknown"),
            str(item.get("target") or "/"),
            bool(item.get("connected", False)),
        )
        for item in _mappings(root.get("sources"))
    )
    listings = {}
    for identifier, value in _mapping(root.get("listings")).items():
        item = _mapping(value)
        listings[str(identifier)] = DeviceDirectoryView(
            str(item.get("device_id") or identifier),
            str(item.get("path") or "/"),
            tuple(
                DeviceFileEntryView(
                    str(entry.get("name") or "item"),
                    str(entry.get("path") or "/"),
                    str(entry.get("kind") or "file"),
                    _integer_or_none(entry.get("size_bytes")),
                )
                for entry in _mappings(item.get("entries"))
            ),
            bool(item.get("truncated", False)),
            str(item.get("error") or ""),
            tuple(
                str(warning.get("message") or warning.get("code") or "Avertissement")
                for warning in _mappings(item.get("warnings"))
            ),
        )
    return DeviceFilesView(sources, listings)


def build_microcontrol_view(payload: Mapping[str, Any] | None) -> MicrocontrolView:
    root = _mapping(payload)
    return MicrocontrolView(
        str(root.get("status") or "OFFLINE").upper(),
        dict(_mapping(root.get("current"))),
        tuple(dict(item) for item in _mappings(root.get("controllers"))),
        dict(_mapping(root.get("protocol"))),
    )


def build_wireless_center_view(payload: Mapping[str, Any] | None) -> WirelessCenterView:
    root = _mapping(payload)
    return WirelessCenterView(
        str(root.get("status") or "UNAVAILABLE").upper(),
        tuple(
            WirelessBackendView(
                str(item.get("id") or "backend"),
                str(item.get("name") or "Backend"),
                str(item.get("family") or "Signal"),
                str(item.get("description") or ""),
                str(item.get("state") or "UNAVAILABLE").upper(),
                bool(item.get("available", False)),
                tuple(str(value) for value in _sequence(item.get("device_ids"))),
                tuple(str(value) for value in _sequence(item.get("actions"))),
                tuple(str(value) for value in _sequence(item.get("missing_capabilities"))),
            )
            for item in _mappings(root.get("backends"))
        ),
        len(_sequence(root.get("captures"))),
        len(_sequence(root.get("sessions"))),
        dict(_mapping(root.get("safety"))),
    )


def _mapping(value: object) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _sequence(value: object) -> Sequence[Any]:
    return value if isinstance(value, Sequence) and not isinstance(value, (str, bytes)) else ()


def _mappings(value: object) -> tuple[Mapping[str, Any], ...]:
    return tuple(_mapping(item) for item in _sequence(value))


def _integer(value: object) -> int:
    if isinstance(value, bool):
        return 0
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _integer_or_none(value: object) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None
