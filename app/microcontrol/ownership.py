from __future__ import annotations

import threading
from contextlib import contextmanager
from dataclasses import dataclass
from enum import Enum
from typing import Any, Iterator


class PicoTransportMode(str, Enum):
    CONTROLLER = "controller"
    MAINTENANCE = "maintenance"
    SERIAL_CONSOLE = "serial_console"


class PicoTransportBusyError(RuntimeError):
    def __init__(
        self,
        device_id: str,
        requested_mode: PicoTransportMode,
        active_mode: PicoTransportMode,
    ) -> None:
        super().__init__(
            f"transport Pico occupé par le mode {active_mode.value}; "
            f"fermez-le avant {requested_mode.value}"
        )
        self.device_id = device_id
        self.requested_mode = requested_mode
        self.active_mode = active_mode

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": "PICO_TRANSPORT_BUSY",
            "message": str(self),
            "backend": "pico-transport",
            "operation": self.requested_mode.value,
            "retryable": True,
            "details": {
                "device_id": self.device_id,
                "active_mode": self.active_mode.value,
            },
        }


@dataclass(slots=True)
class _Ownership:
    owner: str
    mode: PicoTransportMode
    count: int = 1


class PicoTransportLease:
    def __init__(
        self,
        coordinator: PicoTransportCoordinator,
        device_id: str,
        owner: str,
        mode: PicoTransportMode,
    ) -> None:
        self._coordinator = coordinator
        self.device_id = device_id
        self.owner = owner
        self.mode = mode
        self._closed = False

    def close(self) -> None:
        if not self._closed:
            self._coordinator.release(self.device_id, self.owner, self.mode)
            self._closed = True

    def __enter__(self) -> PicoTransportLease:
        return self

    def __exit__(self, *_args: object) -> None:
        self.close()


class PicoTransportCoordinator:
    """Persistent single-owner guard for each shared Pico identity."""

    def __init__(self) -> None:
        self._owners: dict[str, _Ownership] = {}
        self._lock = threading.RLock()

    def acquire(
        self,
        device_id: str,
        owner: str,
        mode: PicoTransportMode | str,
    ) -> PicoTransportLease:
        if not isinstance(device_id, str) or not device_id.strip():
            raise ValueError("identité Pico requise")
        if not isinstance(owner, str) or not owner.strip():
            raise ValueError("propriétaire transport requis")
        selected = PicoTransportMode(mode)
        with self._lock:
            active = self._owners.get(device_id)
            if active is None:
                self._owners[device_id] = _Ownership(owner, selected)
            elif active.owner == owner and active.mode is selected:
                active.count += 1
            else:
                raise PicoTransportBusyError(
                    device_id,
                    selected,
                    active.mode,
                )
        return PicoTransportLease(self, device_id, owner, selected)

    def release(
        self,
        device_id: str,
        owner: str,
        mode: PicoTransportMode | str,
    ) -> bool:
        selected = PicoTransportMode(mode)
        with self._lock:
            active = self._owners.get(device_id)
            if active is None:
                return False
            if active.owner != owner or active.mode is not selected:
                return False
            active.count -= 1
            if active.count <= 0:
                del self._owners[device_id]
            return True

    @contextmanager
    def reserve(
        self,
        device_id: str,
        owner: str,
        mode: PicoTransportMode | str,
    ) -> Iterator[PicoTransportLease]:
        lease = self.acquire(device_id, owner, mode)
        try:
            yield lease
        finally:
            lease.close()

    def snapshot(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            return {
                device_id: {
                    "owner": active.owner,
                    "mode": active.mode.value,
                    "count": active.count,
                }
                for device_id, active in sorted(self._owners.items())
            }
