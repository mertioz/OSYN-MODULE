from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any, Mapping


@dataclass(frozen=True, slots=True)
class USBInterface:
    name: str
    number: int | None
    class_code: int | None
    subclass_code: int | None
    protocol_code: int | None
    driver: str | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "number": self.number,
            "class": self.class_code,
            "subclass": self.subclass_code,
            "protocol": self.protocol_code,
            "driver": self.driver,
        }


@dataclass(frozen=True, slots=True)
class USBDevice:
    identifier: str
    sysfs_name: str
    sysfs_path: str
    bus_number: int | None
    device_number: int | None
    vendor_id: int
    product_id: int
    manufacturer: str | None = None
    product: str | None = None
    serial_number: str | None = None
    class_code: int | None = None
    subclass_code: int | None = None
    protocol_code: int | None = None
    speed_mbps: str | None = None
    interfaces: tuple[USBInterface, ...] = ()
    device_nodes: tuple[str, ...] = ()
    serial_ports: tuple[str, ...] = ()
    block_devices: tuple[str, ...] = ()
    mount_points: tuple[str, ...] = ()
    capabilities: tuple[str, ...] = ()
    handlers: tuple[str, ...] = ()
    connected: bool = True

    @property
    def display_name(self) -> str:
        return self.product or self.manufacturer or f"USB {self.vendor_id:04X}:{self.product_id:04X}"

    def with_support(
        self,
        capabilities: tuple[str, ...],
        handlers: tuple[str, ...],
    ) -> USBDevice:
        return replace(self, capabilities=capabilities, handlers=handlers)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.identifier,
            "sysfs_name": self.sysfs_name,
            "sysfs_path": self.sysfs_path,
            "bus_number": self.bus_number,
            "device_number": self.device_number,
            "vendor_id": self.vendor_id,
            "product_id": self.product_id,
            "vendor_id_hex": f"{self.vendor_id:04X}",
            "product_id_hex": f"{self.product_id:04X}",
            "manufacturer": self.manufacturer,
            "product": self.product,
            "serial_number": self.serial_number,
            "class": self.class_code,
            "subclass": self.subclass_code,
            "protocol": self.protocol_code,
            "speed_mbps": self.speed_mbps,
            "interfaces": [item.to_dict() for item in self.interfaces],
            "device_nodes": list(self.device_nodes),
            "serial_ports": list(self.serial_ports),
            "block_devices": list(self.block_devices),
            "mount_points": list(self.mount_points),
            "capabilities": list(self.capabilities),
            "handlers": list(self.handlers),
            "connected": self.connected,
            "display_name": self.display_name,
        }


@dataclass(frozen=True, slots=True)
class USBDiscoveryIssue:
    backend: str
    message: str
    error_type: str

    def to_dict(self) -> dict[str, str]:
        return {
            "backend": self.backend,
            "message": self.message,
            "error_type": self.error_type,
        }


@dataclass(frozen=True, slots=True)
class USBInventory:
    available: bool
    discovered_at: str
    devices: tuple[USBDevice, ...] = ()
    errors: tuple[USBDiscoveryIssue, ...] = ()
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "devices", tuple(self.devices))
        object.__setattr__(self, "errors", tuple(self.errors))
        object.__setattr__(self, "metadata", dict(self.metadata))

    @property
    def status(self) -> str:
        if not self.available:
            return "UNAVAILABLE"
        if self.errors and self.devices:
            return "PARTIAL"
        if self.errors:
            return "ERROR"
        return "AVAILABLE"

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "available": self.available,
            "discovered_at": self.discovered_at,
            "devices": [device.to_dict() for device in self.devices],
            "errors": [error.to_dict() for error in self.errors],
            "metadata": dict(self.metadata),
        }
