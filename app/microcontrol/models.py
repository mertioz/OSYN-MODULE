from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Mapping


class ControllerCommand(str, Enum):
    """Versionable future OSYN Pico protocol surface."""

    PING = "system.ping"
    GET_INFO = "system.get_info"
    GET_HEALTH = "system.get_health"
    GET_CAPABILITIES = "system.get_capabilities"
    REBOOT = "system.reboot"
    LED_GET = "led.get"
    LED_SET = "led.set"
    LED_BLINK = "led.blink"
    BUZZER_TONE = "buzzer.tone"


@dataclass(frozen=True, slots=True)
class ControllerModuleView:
    identifier: str
    name: str
    state: str
    detail: str
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            **dict(self.metadata),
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
    controller_ready: bool = False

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
            "controller_ready": self.controller_ready,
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
