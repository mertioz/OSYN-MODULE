from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

from app.devices.filesystems import DeviceOperationError, MpremoteFilesystem
from app.devices.models import DeviceCapability, DeviceState
from app.devices.registry import SharedDeviceRegistry
from app.microcontrol.models import ControllerCommand, ControllerView
from app.runtime.jobs import JobContext
from app.runtime.models import JobRecord, LogicalResource
from app.runtime.service import RuntimeService


class MicrocontrolService:
    """Explicit controller validation; discovery alone never opens a port."""

    def __init__(
        self,
        runtime: RuntimeService,
        devices: SharedDeviceRegistry,
        *,
        adapter: MpremoteFilesystem | None = None,
    ) -> None:
        self.runtime = runtime
        self.devices = devices
        self.adapter = adapter or MpremoteFilesystem()
        self._reconnections: dict[str, int] = {}
        self._protocol_errors: dict[str, int] = {}
        self._lock = threading.RLock()

    def snapshot(self) -> dict[str, Any]:
        records = tuple(
            device
            for device in self.devices.list(include_disconnected=True)
            if (
                device.capabilities
                & {
                    DeviceCapability.MICROCONTROL_CANDIDATE,
                    DeviceCapability.MICROCONTROL,
                }
                or "pico" in device.name.casefold()
            )
        )
        controllers = tuple(self._view(device.identifier) for device in records)
        current = next(
            (item for item in controllers if item.validated and item.connected),
            next((item for item in controllers if item.connected), None),
        )
        if current is None:
            current = ControllerView(
                None,
                "Raspberry Pi Pico 2 W",
                "OFFLINE",
                False,
                False,
                "Indisponible",
                "Aucune",
                "Non connecté",
            )
        return {
            "status": current.state,
            "current": current.to_dict(),
            "controllers": [item.to_dict() for item in controllers],
            "protocol": {
                "name": "osyn-pico",
                "version": 1,
                "implemented": False,
                "planned_commands": [command.value for command in ControllerCommand],
            },
        }

    def reconnect(self, identifier: str) -> JobRecord:
        record = self.devices.get(identifier, require_connected=True)
        if record is None:
            raise DeviceOperationError("DEVICE_DISCONNECTED", "contrôleur déconnecté")
        if DeviceCapability.RECONNECT not in record.capabilities:
            raise DeviceOperationError(
                "ACTION_UNSUPPORTED",
                "ce contrôleur ne prend pas en charge la validation MicroPython",
            )

        def job(context: JobContext) -> dict[str, Any]:
            context.progress(1, 3, "Connexion explicite au contrôleur")
            current = self.devices.get(identifier, require_connected=True)
            if current is None:
                raise DeviceOperationError("DEVICE_DISCONNECTED", "contrôleur déconnecté")
            try:
                info = self.adapter.probe(current, context)
            except Exception:
                with self._lock:
                    self._protocol_errors[identifier] = self._protocol_errors.get(identifier, 0) + 1
                raise
            context.check_cancelled()
            if self.devices.get(identifier, require_connected=True) is None:
                raise DeviceOperationError("DEVICE_DISCONNECTED", "contrôleur débranché pendant la connexion")
            validated = self.devices.enhance(
                identifier,
                capabilities={
                    DeviceCapability.MICROCONTROL,
                    DeviceCapability.REMOTE_FILESYSTEM,
                    DeviceCapability.FILE_TRANSFER,
                    DeviceCapability.PYTHON_TRANSFER,
                    DeviceCapability.RUN_PYTHON,
                    DeviceCapability.RECONNECT,
                },
                state=DeviceState.READY,
                metadata={"microcontrol": info},
            )
            with self._lock:
                self._reconnections[identifier] = self._reconnections.get(identifier, 0) + 1
            context.progress(3, 3, "Contrôleur MicroPython prêt")
            bus = getattr(self.runtime, "events_bus", None)
            if bus is not None:
                bus.publish(
                    "microcontrol.ready",
                    source="microcontrol",
                    payload={"device_id": identifier, "name": validated.name},
                    persist=False,
                )
            return {
                "operation": "microcontrol.reconnect",
                "device_id": identifier,
                "validated": True,
                "runtime": info.get("runtime"),
            }

        return self._submit("microcontrol.reconnect", job)

    def _view(self, identifier: str) -> ControllerView:
        device = self.devices.get(identifier)
        if device is None:
            raise LookupError(identifier)
        validated = DeviceCapability.MICROCONTROL in device.capabilities
        candidate = DeviceCapability.MICROCONTROL_CANDIDATE in device.capabilities
        info = device.metadata.get("microcontrol", {})
        info = info if isinstance(info, dict) else {}
        with self._lock:
            reconnects = self._reconnections.get(identifier, 0)
            errors = self._protocol_errors.get(identifier, 0)
        state = (
            "OFFLINE"
            if not device.connected
            else "READY" if validated else "CANDIDATE" if candidate else "DETECTED"
        )
        ports = device.endpoints.get("serial", ())
        return ControllerView(
            identifier,
            device.name,
            state,
            device.connected,
            validated,
            str(info.get("firmware") or "À valider"),
            f"USB · {ports[0]}" if ports else "USB",
            "Prêt"
            if validated
            else "Validation explicite disponible"
            if candidate and device.connected
            else "Détecté comme USB générique"
            if device.connected
            else "Non connecté",
            tuple(sorted(value.value for value in device.capabilities)),
            {
                "usb_identity": device.metadata.get("source_id"),
                "current_port": ports[0] if ports else None,
                "serial_number": device.serial_number,
                "protocol_version": None,
                "uptime": None,
                "cpu_frequency": None,
                "memory": None,
                "reconnection_count": reconnects,
                "protocol_errors": errors,
                "stable_identity": device.identifier,
            },
        )

    def _submit(
        self, name: str, function: Callable[[JobContext], dict[str, Any]]
    ) -> JobRecord:
        if any(
            not record.state.terminal and LogicalResource.PICO.value in record.resources
            for record in self.runtime.jobs_manager.list()
        ):
            raise RuntimeError("une action Microcontrol est déjà en cours")
        return self.runtime.submit_job(name, function, resources=(LogicalResource.PICO,))
