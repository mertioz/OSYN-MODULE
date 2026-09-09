from __future__ import annotations

from dataclasses import dataclass, field, replace
from enum import Enum
from types import MappingProxyType
from typing import Any, Mapping


class DeviceState(str, Enum):
    """Physical/validated lifecycle without guessing hardware availability."""

    CONNECTED = "CONNECTED"
    CANDIDATE = "CANDIDATE"
    READY = "READY"
    DISCONNECTED = "DISCONNECTED"
    ERROR = "ERROR"


class DeviceCapability(str, Enum):
    DETAILS = "details"
    SERIAL_CONSOLE = "serial_console"
    LOCAL_FILESYSTEM = "local_filesystem"
    REMOTE_FILESYSTEM = "remote_filesystem"
    MICROCONTROL_CANDIDATE = "microcontrol_candidate"
    MICROCONTROL = "microcontrol"
    OSYN_CONTROLLER = "osyn_controller"
    STATUS_LED = "status_led"
    BUZZER = "buzzer"
    FILE_TRANSFER = "file_transfer"
    PYTHON_TRANSFER = "python_transfer"
    RUN_PYTHON = "run_python"
    RECONNECT = "reconnect"
    PROXMARK_CANDIDATE = "proxmark_candidate"
    RFID_LF = "rfid_lf"
    RFID_HF = "rfid_hf"
    SUBGHZ_433 = "subghz_433"
    SUBGHZ_868_915 = "subghz_868_915"
    INFRARED = "infrared"


class DeviceAction(str, Enum):
    OPEN = "open"
    DETAILS = "details"
    MICROCONTROL = "microcontrol"
    SEND_PYTHON = "send_python"
    SEND_FILES = "send_files"
    RUN_PYTHON = "run_python"
    RECONNECT = "reconnect"
    SERIAL_CONSOLE = "serial_console"


@dataclass(frozen=True, slots=True)
class DeviceRecord:
    """One shared device identity, independent from its current port number."""

    identifier: str
    name: str
    connection: str
    state: DeviceState = DeviceState.CONNECTED
    manufacturer: str | None = None
    product: str | None = None
    serial_number: str | None = None
    capabilities: frozenset[DeviceCapability] = field(
        default_factory=lambda: frozenset({DeviceCapability.DETAILS})
    )
    endpoints: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.identifier.strip() or not self.name.strip():
            raise ValueError("un appareil doit avoir une identité et un nom")
        capabilities = frozenset(self.capabilities) | {DeviceCapability.DETAILS}
        endpoints = {
            str(key): tuple(str(value) for value in values)
            for key, values in dict(self.endpoints).items()
        }
        object.__setattr__(self, "capabilities", capabilities)
        object.__setattr__(self, "endpoints", MappingProxyType(endpoints))
        object.__setattr__(self, "metadata", MappingProxyType(dict(self.metadata)))

    @property
    def connected(self) -> bool:
        return self.state is not DeviceState.DISCONNECTED

    @property
    def actions(self) -> tuple[DeviceAction, ...]:
        if not self.connected:
            return (DeviceAction.DETAILS,)
        values: list[DeviceAction] = []
        if self.capabilities & {
            DeviceCapability.LOCAL_FILESYSTEM,
            DeviceCapability.REMOTE_FILESYSTEM,
        }:
            values.append(DeviceAction.OPEN)
        if (
            DeviceCapability.SERIAL_CONSOLE in self.capabilities
            and DeviceAction.OPEN not in values
            and DeviceCapability.MICROCONTROL_CANDIDATE not in self.capabilities
        ):
            values.append(DeviceAction.SERIAL_CONSOLE)
        if DeviceCapability.MICROCONTROL in self.capabilities:
            values.append(DeviceAction.MICROCONTROL)
        if DeviceCapability.PYTHON_TRANSFER in self.capabilities:
            values.append(DeviceAction.SEND_PYTHON)
        if DeviceCapability.FILE_TRANSFER in self.capabilities:
            values.append(DeviceAction.SEND_FILES)
        if DeviceCapability.RUN_PYTHON in self.capabilities:
            values.append(DeviceAction.RUN_PYTHON)
        if DeviceCapability.RECONNECT in self.capabilities:
            values.append(DeviceAction.RECONNECT)
        if (
            DeviceCapability.SERIAL_CONSOLE in self.capabilities
            and DeviceAction.SERIAL_CONSOLE not in values
        ):
            values.append(DeviceAction.SERIAL_CONSOLE)
        values.append(DeviceAction.DETAILS)
        return tuple(values)

    def with_state(self, state: DeviceState) -> DeviceRecord:
        return replace(self, state=state)

    def with_capabilities(
        self,
        capabilities: set[DeviceCapability] | frozenset[DeviceCapability],
        *,
        state: DeviceState | None = None,
        metadata: Mapping[str, Any] | None = None,
    ) -> DeviceRecord:
        return replace(
            self,
            capabilities=frozenset(capabilities),
            state=state or self.state,
            metadata={**dict(self.metadata), **dict(metadata or {})},
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.identifier,
            "name": self.name,
            "connection": self.connection,
            "state": self.state.value,
            "connected": self.connected,
            "manufacturer": self.manufacturer,
            "product": self.product,
            "serial_number": self.serial_number,
            "capabilities": sorted(value.value for value in self.capabilities),
            "actions": [value.value for value in self.actions],
            "endpoints": {key: list(values) for key, values in self.endpoints.items()},
            "metadata": dict(self.metadata),
        }


@dataclass(frozen=True, slots=True)
class DeviceDelta:
    revision: int
    added: tuple[DeviceRecord, ...] = ()
    removed: tuple[DeviceRecord, ...] = ()
    changed: tuple[DeviceRecord, ...] = ()

    @property
    def empty(self) -> bool:
        return not (self.added or self.removed or self.changed)
