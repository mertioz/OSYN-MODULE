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
        }
