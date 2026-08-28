from dataclasses import dataclass, field
from typing import Any, Mapping


@dataclass(frozen=True, slots=True)
class SerialDevice:
    """Representation normalisee d'un port serie/USB passivement decouvert."""

    device: str | None = None
    name: str | None = None
    description: str | None = None
    hwid: str | None = None
    vid: int | None = None
    pid: int | None = None
    serial_number: str | None = None
    manufacturer: str | None = None
    product: str | None = None
    location: str | None = None
    interface: str | None = None

    def sort_key(self) -> tuple[str, ...]:
        values = (
            self.device,
            self.name,
            self.description,
            self.hwid,
            str(self.vid) if self.vid is not None else None,
            str(self.pid) if self.pid is not None else None,
            self.serial_number,
        )
        return tuple((value or "").casefold() for value in values)

    def searchable_values(self) -> tuple[str, ...]:
        values = (
            self.device,
            self.name,
            self.description,
            self.hwid,
            self.serial_number,
            self.manufacturer,
            self.product,
            self.location,
            self.interface,
        )
        return tuple(value for value in values if value is not None)

    def to_dict(self) -> dict[str, Any]:
        return {
            "device": self.device,
            "name": self.name,
            "description": self.description,
            "hwid": self.hwid,
            "vid": self.vid,
            "pid": self.pid,
            "serial_number": self.serial_number,
            "manufacturer": self.manufacturer,
            "product": self.product,
            "location": self.location,
            "interface": self.interface,
        }


@dataclass(frozen=True, slots=True)
class HardwareDiscoveryIssue:
    backend: str
    error_type: str
    message: str

    def to_dict(self) -> dict[str, str]:
        return {
            "backend": self.backend,
            "error_type": self.error_type,
            "message": self.message,
        }


@dataclass(frozen=True, slots=True)
class HardwareInventory:
    discovered_at: str
    platform: str
    discovery_enabled: bool
    serial_devices: tuple[SerialDevice, ...] = ()
    errors: tuple[HardwareDiscoveryIssue, ...] = ()
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "serial_devices",
            tuple(sorted(self.serial_devices, key=SerialDevice.sort_key)),
        )
        object.__setattr__(self, "errors", tuple(self.errors))
        object.__setattr__(self, "metadata", dict(self.metadata))

    @property
    def status(self) -> str:
        if not self.discovery_enabled:
            return "DISABLED"
        if self.errors and self.serial_devices:
            return "PARTIAL"
        if self.errors:
            return "ERROR"
        return "COMPLETE"

    def to_dict(self) -> dict[str, Any]:
        return {
            "discovered_at": self.discovered_at,
            "platform": self.platform,
            "discovery_enabled": self.discovery_enabled,
            "status": self.status,
            "serial_port_count": len(self.serial_devices),
            "serial_devices": [device.to_dict() for device in self.serial_devices],
            "errors": [error.to_dict() for error in self.errors],
            "metadata": dict(self.metadata),
        }
