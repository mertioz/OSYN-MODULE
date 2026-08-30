from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Mapping

from app.devices.models import DeviceCapability


class SignalAction(str, Enum):
    LISTEN = "listen"
    CAPTURE = "capture"
    ANALYZE = "analyze"
    SAVE = "save"
    REPLAY = "replay"
    EMULATE = "emulate"
    WRITE = "write"


@dataclass(frozen=True, slots=True)
class WirelessBackend:
    identifier: str
    name: str
    family: str
    required_capabilities: frozenset[DeviceCapability]
    supported_actions: frozenset[SignalAction]
    description: str


@dataclass(frozen=True, slots=True)
class SignalCapture:
    identifier: str
    backend_id: str
    name: str
    metadata: Mapping[str, Any] = field(default_factory=dict)
    protected: bool = False
    replay_supported: bool = False


def available_capture_actions(
    backend: WirelessBackend,
    capture: SignalCapture,
) -> tuple[SignalAction, ...]:
    values = [
        action
        for action in (SignalAction.ANALYZE, SignalAction.SAVE)
        if action in backend.supported_actions
    ]
    if capture.protected:
        return tuple(values)
    if capture.replay_supported and SignalAction.REPLAY in backend.supported_actions:
        values.append(SignalAction.REPLAY)
    return tuple(values)
