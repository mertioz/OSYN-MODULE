from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

from app.runtime.jobs import JobContext
from app.runtime.models import JobRecord, LogicalResource
from app.runtime.service import RuntimeService
from app.usb.discovery import USBDiscovery
from app.usb.handlers import USBHandlerRegistry
from app.usb.serial_session import SerialSettings, USBSerialSession


class USBService:
    """Passive inventory plus explicit, capability-specific USB actions."""

    def __init__(
        self,
        runtime: RuntimeService,
        *,
        discovery: USBDiscovery | None = None,
        handlers: USBHandlerRegistry | None = None,
        serial_session: USBSerialSession | None = None,
    ) -> None:
        self.runtime = runtime
        self.discovery = discovery or USBDiscovery()
        self.handlers = handlers or USBHandlerRegistry()
        self.serial = serial_session or USBSerialSession()
        self._lock = threading.RLock()
        self._last_devices: tuple[str, ...] = ()

    def snapshot(self) -> dict[str, Any]:
        try:
            inventory = self.discovery.discover()
        except Exception as exc:
            return {
                "status": "ERROR",
                "available": False,
                "discovered_at": "—",
                "devices": [],
                "errors": [
                    {
                        "backend": "usb.discovery",
                        "error_type": type(exc).__name__,
                        "message": str(exc) or type(exc).__name__,
                    }
                ],
                "hotplug": {"added": [], "removed": []},
                "serial": self.serial.snapshot(),
            }
        devices = tuple(self.handlers.describe(device) for device in inventory.devices)
        ports = {port for device in devices for port in device.serial_ports}
        self.serial.reconcile_ports(ports)
        identifiers = tuple(device.identifier for device in devices)
        with self._lock:
            previous = self._last_devices
            self._last_devices = identifiers
        payload = inventory.to_dict()
        payload["devices"] = [device.to_dict() for device in devices]
        payload["hotplug"] = {
            "added": [identifier for identifier in identifiers if identifier not in previous],
            "removed": [identifier for identifier in previous if identifier not in identifiers],
        }
        payload["serial"] = self.serial.snapshot()
        return payload

    def submit_serial_connect(self, settings: SerialSettings) -> JobRecord:
        def job(context: JobContext) -> dict[str, Any]:
            context.progress(1, 3, "Ouverture explicite du port série")
            self.serial.connect(settings)
            try:
                context.check_cancelled()
            except Exception:
                self.serial.disconnect("Connexion annulée")
                raise
            context.progress(2, 3, "Démarrage de la réception bornée")
            context.progress(3, 3, "Session série connectée")
            return {"operation": "usb.serial.connect", **settings.to_dict()}

        return self._submit("usb.serial.connect", job)

    def submit_serial_disconnect(self) -> JobRecord:
        def job(context: JobContext) -> dict[str, Any]:
            context.progress(1, 2, "Fermeture de la session série")
            self.serial.disconnect()
            context.progress(2, 2, "Session série fermée")
            return {"operation": "usb.serial.disconnect"}

        return self._submit("usb.serial.disconnect", job)

    def submit_serial_text(self, value: str) -> JobRecord:
        return self._submit_write(
            "usb.serial.send_text",
            lambda: self.serial.send_text(value),
        )

    def submit_serial_hex(self, value: str) -> JobRecord:
        return self._submit_write(
            "usb.serial.send_hex",
            lambda: self.serial.send_hex(value),
        )

    def clear_serial_console(self) -> None:
        self.serial.clear()

    def cancel(self, job_id: str) -> bool:
        return self.runtime.jobs_manager.cancel(job_id)

    def close(self) -> None:
        self.serial.disconnect()

    def _submit_write(self, name: str, writer: Callable[[], int]) -> JobRecord:
        def job(context: JobContext) -> dict[str, Any]:
            context.progress(1, 2, "Transmission série explicite")
            context.check_cancelled()
            written = writer()
            context.progress(2, 2, "Transmission terminée")
            return {"operation": name, "written": written}

        return self._submit(name, job)

    def _submit(self, name: str, job: Callable[[JobContext], dict[str, Any]]) -> JobRecord:
        if any(
            not record.state.terminal and LogicalResource.USB.value in record.resources
            for record in self.runtime.jobs_manager.list()
        ):
            raise RuntimeError("une action USB est déjà en cours ou en attente")
        return self.runtime.submit_job(name, job, resources=(LogicalResource.USB,))
