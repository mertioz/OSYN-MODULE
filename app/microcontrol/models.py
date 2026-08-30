from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Mapping


class ControllerCommand(str, Enum):
    """Versionable future OSYN Pico protocol surface."""

    PING = "ping"
    GET_INFO = "get_info"
    GET_HEALTH = "get_health"
    GET_CAPABILITIES = "get_capabilities"
    REBOOT = "reboot"
    CONFIG_GET = "config_get"
    CONFIG_SET = "config_set"


@dataclass(frozen=True, slots=True)
class ControllerModuleView:
    identifier: str
    name: str
    state: str
    detail: str

    def to_dict(self) -> dict[str, str]:
        return {
            "id": self.identifier,
            "name": self.name,
            "state": self.state,
            "detail": self.detail,
        }


@dataclass(frozen=True, slots=True)
class ControllerView:
    device_id: str | None
    name: str
    state: str
    connected: bool
    validated: bool
    firmware: str
    connection: str
    health: str
    capabilities: tuple[str, ...] = ()
    diagnostics: Mapping[str, Any] = field(default_factory=dict)
    mode: str = "OFFLINE"
    modules: tuple[ControllerModuleView, ...] = ()
    hardware_test_supported: bool = False
    restart_supported: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "device_id": self.device_id,
            "name": self.name,
            "state": self.state,
            "connected": self.connected,
            "validated": self.validated,
            "firmware": self.firmware,
            "connection": self.connection,
            "health": self.health,
            "capabilities": list(self.capabilities),
            "diagnostics": dict(self.diagnostics),
            "mode": self.mode,
            "modules": [module.to_dict() for module in self.modules],
            "hardware_test_supported": self.hardware_test_supported,
            "restart_supported": self.restart_supported,
        }


@dataclass(frozen=True, slots=True)
class MicrocontrolUIState:
    connected: bool
    primary_actions: tuple[str, ...]
    maintenance_actions: tuple[str, ...]
    advanced_visible: bool


def microcontrol_ui_state(
    controller: Mapping[str, Any],
    *,
    advanced: bool = False,
) -> MicrocontrolUIState:
    connected = bool(controller.get("connected", False))
    primary = ["details"]
    if bool(controller.get("hardware_test_supported", False)):
        primary.insert(0, "hardware_test")
    if bool(controller.get("restart_supported", False)):
        primary.insert(1 if primary and primary[0] == "hardware_test" else 0, "restart")
    raw_capabilities = controller.get("capabilities", ())
    capability_values = (
        raw_capabilities
        if isinstance(raw_capabilities, (tuple, list, set, frozenset))
        else ()
    )
    capabilities = {
        str(value)
        for value in capability_values
        if isinstance(value, str)
    }
    maintenance = []
    if connected and "remote_filesystem" in capabilities:
        maintenance.append("remote_filesystem")
    if connected:
        maintenance.append("device_details")
    maintenance.append("developer_diagnostics")
    return MicrocontrolUIState(
        connected,
        tuple(primary),
        tuple(maintenance),
        advanced,
    )
