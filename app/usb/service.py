from __future__ import annotations

import copy
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from app.devices.hotplug import HotplugEvent, UdevMonitor
from app.devices.registry import SharedDeviceRegistry
from app.devices.models import DeviceCapability
from app.microcontrol.ownership import (
    PicoTransportCoordinator,
    PicoTransportLease,
    PicoTransportMode,
)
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
        device_registry: SharedDeviceRegistry | None = None,
        hotplug_monitor: UdevMonitor | None = None,
        transport_ownership: PicoTransportCoordinator | None = None,
    ) -> None:
        self.runtime = runtime
        self.discovery = discovery or USBDiscovery()
        self.handlers = handlers or USBHandlerRegistry()
        self.serial = serial_session or USBSerialSession()
        self.serial.on_change = lambda: self.runtime.events_bus.changed("usb")
        self.devices = device_registry or SharedDeviceRegistry()
        self.transport_ownership = transport_ownership or PicoTransportCoordinator()
        self._lock = threading.RLock()
        self._last_devices: tuple[str, ...] = ()
        self._cached: dict[str, Any] = {
            "status": "INITIALIZING",
            "available": False,
            "discovered_at": "—",
            "devices": [],
            "errors": [],
            "hotplug": {"added": [], "removed": []},
            "hotplug_backend": {"running": False, "error": None},
        }
        self._executor = ThreadPoolExecutor(
            max_workers=1,
            thread_name_prefix="osyn-device-refresh",
        )
        self._refresh_pending = False
        self._started = False
        self._closed = False
        self._hotplug_timer: threading.Timer | None = None
        self._hotplug_monitor = hotplug_monitor or UdevMonitor(self._on_hotplug)
        self._serial_transport_lease: PicoTransportLease | None = None

    def start(self) -> None:
        """Start one event source and one asynchronous initial inventory."""

        with self._lock:
            if self._closed or self._started:
                return
            self._started = True
        self._hotplug_monitor.start()
        self.request_refresh()

    def request_refresh(self) -> bool:
        with self._lock:
            if self._closed or self._refresh_pending:
                return False
            self._refresh_pending = True
        try:
            self._executor.submit(self._refresh_worker)
        except RuntimeError:
            with self._lock:
                self._refresh_pending = False
            return False
        return True

    def snapshot(self) -> dict[str, Any]:
        # Direct/CLI consumers retain the historical synchronous behavior. The UI
        # calls start() first, so it only reads the cache and never enumerates here.
        with self._lock:
            started = self._started
            closed = self._closed
        if not started and not closed:
            return self.refresh_now()
        with self._lock:
            payload = copy.deepcopy(self._cached)
        payload["serial"] = self.serial.snapshot()
        payload["shared"] = self.devices.snapshot()
        payload["hotplug_backend"] = {
            "running": self._hotplug_monitor.running,
            "error": self._hotplug_monitor.error,
        }
        return payload

    def refresh_now(self) -> dict[str, Any]:
        try:
            inventory = self.discovery.discover()
        except Exception as exc:
            payload = {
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
            }
            with self._lock:
                self._cached = payload
            return {**copy.deepcopy(payload), "serial": self.serial.snapshot(), "shared": self.devices.snapshot()}
        devices = tuple(self.handlers.describe(device) for device in inventory.devices)
        ports = {port for device in devices for port in device.serial_ports}
        self.serial.reconcile_ports(ports)
        if not self.serial.connected:
            self._release_serial_transport()
        identifiers = tuple(device.identifier for device in devices)
        delta = self.devices.replace_usb(devices)
        with self._lock:
            previous = self._last_devices
            self._last_devices = identifiers
        payload = inventory.to_dict()
        payload["devices"] = [device.to_dict() for device in devices]
        payload["hotplug"] = {
            "added": [identifier for identifier in identifiers if identifier not in previous],
            "removed": [identifier for identifier in previous if identifier not in identifiers],
        }
        payload["shared"] = self.devices.snapshot()
        payload["serial"] = self.serial.snapshot()
        payload["hotplug_backend"] = {
            "running": self._hotplug_monitor.running,
            "error": self._hotplug_monitor.error,
        }
        with self._lock:
            self._cached = {
                key: copy.deepcopy(value)
                for key, value in payload.items()
                if key not in {"serial", "shared"}
            }
        self._publish_delta(delta)
        return payload

    def submit_serial_connect(self, settings: SerialSettings) -> JobRecord:
        if self.serial.connected:
            raise RuntimeError("une session série OSYN est déjà connectée")
        device_id = self._pico_device_for_port(settings.port)

        def job(context: JobContext) -> dict[str, Any]:
            context.progress(1, 3, "Ouverture explicite du port série")
            lease = (
                self.transport_ownership.acquire(
                    device_id,
                    f"usb.serial:{settings.port}",
                    PicoTransportMode.SERIAL_CONSOLE,
                )
                if device_id is not None
                else None
            )
            try:
                self.serial.connect(settings)
                with self._lock:
                    self._serial_transport_lease = lease
            except Exception:
                if lease is not None:
                    lease.close()
                raise
            try:
                context.check_cancelled()
            except Exception:
                self.serial.disconnect("Connexion annulée")
                self._release_serial_transport()
                raise
            context.progress(2, 3, "Démarrage de la réception bornée")
            context.progress(3, 3, "Session série connectée")
            return {"operation": "usb.serial.connect", **settings.to_dict()}

        resources = (
            (LogicalResource.USB, LogicalResource.PICO)
            if device_id is not None
            else (LogicalResource.USB,)
        )
        return self._submit("usb.serial.connect", job, resources=resources)

    def submit_serial_disconnect(self) -> JobRecord:
        def job(context: JobContext) -> dict[str, Any]:
            context.progress(1, 2, "Fermeture de la session série")
            self.serial.disconnect()
            self._release_serial_transport()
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
        with self._lock:
            if self._closed:
                return
            self._closed = True
            timer = self._hotplug_timer
            self._hotplug_timer = None
        if timer is not None:
            timer.cancel()
        self._hotplug_monitor.stop()
        self._executor.shutdown(wait=True, cancel_futures=True)
        self.serial.disconnect()
        self._release_serial_transport()

    def _refresh_worker(self) -> None:
        try:
            self.refresh_now()
        finally:
            with self._lock:
                self._refresh_pending = False

    def _on_hotplug(self, _event: HotplugEvent) -> None:
        """Coalesce USB/tty/block bursts so sysfs is read only after it settles."""

        with self._lock:
            if self._closed:
                return
            if self._hotplug_timer is not None and self._hotplug_timer.is_alive():
                return
            self._hotplug_timer = threading.Timer(0.25, self._finish_hotplug_batch)
            self._hotplug_timer.daemon = True
            self._hotplug_timer.start()

    def _finish_hotplug_batch(self) -> None:
        with self._lock:
            self._hotplug_timer = None
            if self._closed:
                return
        self.request_refresh()

    def _publish_delta(self, delta) -> None:
        bus = getattr(self.runtime, "events_bus", None)
        publish = getattr(bus, "publish", None)
        if not callable(publish):
            return
        for event_type, records in (
            ("device.connected", delta.added),
            ("device.disconnected", delta.removed),
        ):
            for record in records:
                publish(
                    event_type,
                    source="devices",
                    payload={
                        "device_id": record.identifier,
                        "name": record.name,
                        "connection": record.connection,
                        "state": record.state.value,
                    },
                    persist=False,
                )

    def _submit_write(self, name: str, writer: Callable[[], int]) -> JobRecord:
        def job(context: JobContext) -> dict[str, Any]:
            context.progress(1, 2, "Transmission série explicite")
            context.check_cancelled()
            written = writer()
            context.progress(2, 2, "Transmission terminée")
            return {"operation": name, "written": written}

        return self._submit(name, job)

    def _submit(
        self,
        name: str,
        job: Callable[[JobContext], dict[str, Any]],
        *,
        resources: tuple[LogicalResource, ...] = (LogicalResource.USB,),
    ) -> JobRecord:
        if any(
            not record.state.terminal and LogicalResource.USB.value in record.resources
            for record in self.runtime.jobs_manager.list()
        ):
            raise RuntimeError("une action USB est déjà en cours ou en attente")
        return self.runtime.submit_job(name, job, resources=resources)

    def _pico_device_for_port(self, port: str) -> str | None:
        for device in self.devices.list():
            if port not in device.endpoints.get("serial", ()):
                continue
            # The existing identity lease also protects a Proxmark opened in
            # the advanced USB console from a concurrent Tools client.
            return device.identifier
        return None

    def _release_serial_transport(self) -> None:
        with self._lock:
            lease = self._serial_transport_lease
            self._serial_transport_lease = None
        if lease is not None:
            lease.close()
