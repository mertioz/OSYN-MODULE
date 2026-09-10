from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

from app.devices.filesystems import (
    DeviceOperationError,
    MpremoteFilesystem,
    normalize_mpremote_cleanup,
)
from app.devices.models import DeviceCapability, DeviceState
from app.devices.registry import SharedDeviceRegistry
from app.microcontrol.models import (
    ControllerCommand,
    ControllerModuleView,
    ControllerView,
)
from app.microcontrol.ownership import PicoTransportCoordinator, PicoTransportMode
from app.microcontrol.protocol_client import ControllerHandshake, PicoControllerClient, ControllerProtocolError
from app.microcontrol.modules import module_views
from app.protocols.pico_commands import PicoCommand, validate_buzzer_tone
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
        transport_ownership: PicoTransportCoordinator | None = None,
        controller_client: PicoControllerClient | None = None,
        recovery_delay: float = 0.75,
    ) -> None:
        if not 0 <= recovery_delay <= 5:
            raise ValueError("délai de récupération contrôleur invalide")
        self.runtime = runtime
        self.devices = devices
        self.adapter = adapter or MpremoteFilesystem()
        self.transport_ownership = transport_ownership or PicoTransportCoordinator()
        self.controller_client = controller_client or PicoControllerClient()
        self.recovery_delay = recovery_delay
        self._reconnections: dict[str, int] = {}
        self._protocol_errors: dict[str, int] = {}
        self._controller_errors: dict[str, dict[str, Any]] = {}
        self._module_health: dict[str, dict[str, Any]] = {}
        self._lock = threading.RLock()
        self.on_connected = None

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
            (item for item in controllers if item.controller_ready and item.connected),
            next(
                (item for item in controllers if item.validated and item.connected),
                next((item for item in controllers if item.connected), None),
            ),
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
                mode="OFFLINE",
                modules=_controller_modules("OFFLINE"),
            )
        return {
            "status": current.state,
            "current": current.to_dict(),
            "controllers": [item.to_dict() for item in controllers],
            "protocol": {
                "name": "osyn-pico",
                "version": 1,
                "implemented": bool(current.controller_ready),
                "planned_commands": [command.value for command in ControllerCommand],
            },
            "transport_ownership": self.transport_ownership.snapshot(),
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
            with self.transport_ownership.reserve(
                identifier,
                context.job_id,
                PicoTransportMode.MAINTENANCE,
            ):
                self.invalidate_controller(identifier)
                current = self.devices.get(identifier, require_connected=True)
                if current is None:
                    raise DeviceOperationError("DEVICE_DISCONNECTED", "contrôleur déconnecté")
                try:
                    info = self.adapter.probe(current, context)
                except Exception as exc:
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

    def connect_controller(self, identifier: str, *, expected_controller_id: str | None = None) -> JobRecord:
        device = self.devices.get(identifier, require_connected=True)
        if device is None:
            raise DeviceOperationError("DEVICE_DISCONNECTED", "contrôleur déconnecté")
        if not device.endpoints.get("serial", ()):
            raise DeviceOperationError(
                "CONTROLLER_UNAVAILABLE",
                "aucun endpoint série pour le contrôleur",
            )

        def job(context: JobContext) -> dict[str, Any]:
            context.progress(1, 4, "Ouverture exclusive du contrôleur OSYN")
            with self.transport_ownership.reserve(
                identifier,
                context.job_id,
                PicoTransportMode.CONTROLLER,
            ):
                current = self.devices.get(identifier, require_connected=True)
                if current is None:
                    raise DeviceOperationError("DEVICE_DISCONNECTED", "contrôleur déconnecté")
                try:
                    handshake = self.controller_client.handshake(current)
                    if expected_controller_id and handshake.info.get("device_id") != expected_controller_id:
                        raise ControllerProtocolError("CONTROLLER_ID_MISMATCH", "identité du Pico différente de celle enregistrée")
                except Exception as exc:
                    self.invalidate_controller(identifier)
                    with self._lock:
                        self._protocol_errors[identifier] = self._protocol_errors.get(identifier, 0) + 1
                        serializer = getattr(exc, "to_dict", None)
                        payload = serializer() if callable(serializer) else {}
                        self._controller_errors[identifier] = {
                            "code": str(
                                payload.get("code") or type(exc).__name__
                                if isinstance(payload, dict)
                                else type(exc).__name__
                            ),
                            "message": str(exc),
                        }
                    raise
            context.progress(3, 4, "Validation des capacités contrôleur")
            if self.devices.get(identifier, require_connected=True) is None:
                raise DeviceOperationError(
                    "DEVICE_DISCONNECTED",
                    "contrôleur débranché pendant le handshake",
                )
            updated = self._apply_handshake(identifier, handshake)
            context.progress(4, 4, "Contrôleur OSYN prêt")
            return {
                "operation": "microcontrol.controller.connect",
                "device_id": identifier,
                "controller_ready": True,
                "firmware_version": handshake.info.get("firmware_version"),
                "capabilities": list(handshake.capabilities),
                "stable_identity": updated.identifier,
            }

        return self._submit("microcontrol.controller.connect", job)

    def recover_controller(self, identifier: str) -> JobRecord:
        device = self.devices.get(identifier, require_connected=True)
        if device is None:
            raise DeviceOperationError("DEVICE_DISCONNECTED", "contrôleur déconnecté")
        if DeviceCapability.MICROCONTROL not in device.capabilities:
            raise DeviceOperationError(
                "MAINTENANCE_UNAVAILABLE",
                "MicroPython doit être validé avant la relance du contrôleur",
            )

        def job(context: JobContext) -> dict[str, Any]:
            context.progress(1, 5, "Redémarrage MicroPython en mode maintenance")
            with self.transport_ownership.reserve(
                identifier,
                context.job_id,
                PicoTransportMode.MAINTENANCE,
            ):
                current = self.devices.get(identifier, require_connected=True)
                if current is None:
                    raise DeviceOperationError("DEVICE_DISCONNECTED", "contrôleur déconnecté")
                reset_result = self.adapter.reset_runtime(current, context)
            context.progress(2, 5, "Attente du firmware contrôleur")
            context.sleep(self.recovery_delay)
            with self.transport_ownership.reserve(
                identifier,
                context.job_id,
                PicoTransportMode.CONTROLLER,
            ):
                current = self.devices.get(identifier, require_connected=True)
                if current is None:
                    raise DeviceOperationError("DEVICE_DISCONNECTED", "contrôleur déconnecté")
                handshake = self.controller_client.handshake(current)
            if reset_result.returncode:
                reset_result = normalize_mpremote_cleanup(
                    reset_result,
                    evidence=lambda _value: True,
                )
            updated = self._apply_handshake(identifier, handshake)
            context.progress(5, 5, "Contrôleur OSYN relancé")
            return {
                "operation": "microcontrol.controller.recover",
                "device_id": identifier,
                "controller_ready": True,
                "stable_identity": updated.identifier,
                "warnings": [
                    warning.to_dict() for warning in reset_result.warnings
                ],
            }

        return self._submit("microcontrol.controller.recover", job)

    def hardware_test(self, identifier: str) -> JobRecord:
        return self._controller_command(
            identifier,
            "microcontrol.controller.hardware_test",
            PicoCommand.LED_BLINK,
            {"count": 2, "interval_ms": 120},
        )

    def play_feedback(self, frequency_hz: int, duration_ms: int) -> bool:
        """Ephemeral feedback, called off Tk; never discover, handshake or queue a job.

        Existing explicit Pico/USB jobs take precedence. The same ownership lease
        excludes maintenance and consoles; no per-tap SQLite history is needed.
        """
        payload = validate_buzzer_tone(frequency_hz, duration_ms)
        if self.runtime.jobs_manager.has_active_resources(("pico", "usb")):
            return False
        device = next((item for item in self.devices.list()
                       if item.connected and {DeviceCapability.OSYN_CONTROLLER, DeviceCapability.BUZZER}
                       <= item.capabilities
                       and "buzzer" in item.metadata.get("controller", {}).get("capabilities", ())), None)
        if device is None:
            return False
        with self.transport_ownership.reserve(
            device.identifier, "ui-feedback", PicoTransportMode.CONTROLLER,
        ):
            current = self.devices.get(device.identifier, require_connected=True)
            if current is None or DeviceCapability.BUZZER not in current.capabilities:
                return False
            try:
                self.controller_client.request(current, PicoCommand.BUZZER_TONE, payload)
            except Exception as error:
                self.record_link_failure(device.identifier, error)
                raise
        return True

    def buzzer_test(self, identifier: str, frequency_hz: int, duration_ms: int) -> JobRecord:
        payload = validate_buzzer_tone(frequency_hz, duration_ms)
        device = self.devices.get(identifier, require_connected=True)
        if device is None or DeviceCapability.BUZZER not in device.capabilities:
            raise DeviceOperationError("BUZZER_UNAVAILABLE", "buzzer non validé")
        return self._controller_command(identifier, "microcontrol.controller.buzzer_test",
                                        PicoCommand.BUZZER_TONE, payload)

    def restart_controller(self, identifier: str) -> JobRecord:
        return self._controller_command(
            identifier,
            "microcontrol.controller.restart",
            PicoCommand.SYSTEM_REBOOT,
            {},
        )

    def _view(self, identifier: str) -> ControllerView:
        device = self.devices.get(identifier)
        if device is None:
            raise LookupError(identifier)
        validated = DeviceCapability.MICROCONTROL in device.capabilities
        controller_ready = device.connected and DeviceCapability.OSYN_CONTROLLER in device.capabilities
        candidate = DeviceCapability.MICROCONTROL_CANDIDATE in device.capabilities
        info = device.metadata.get("microcontrol", {})
        info = info if isinstance(info, dict) else {}
        controller = device.metadata.get("controller", {})
        controller = controller if isinstance(controller, dict) else {}
        controller_info = controller.get("info", {})
        controller_info = controller_info if isinstance(controller_info, dict) else {}
        controller_health = controller.get("health", {})
        controller_health = controller_health if isinstance(controller_health, dict) else {}
        controller_capabilities = tuple(
            str(value)
            for value in controller.get("capabilities", ())
            if isinstance(value, str)
        )
        with self._lock:
            reconnects = self._reconnections.get(identifier, 0)
            errors = self._protocol_errors.get(identifier, 0)
            controller_error = dict(self._controller_errors.get(identifier, {}))
        state = (
            "OFFLINE"
            if not device.connected
            else "OSYN_CONTROLLER_READY"
            if controller_ready
            else "INCOMPATIBLE"
            if controller_error.get("code") in {
                "INCOMPATIBLE_PROTOCOL",
                "INCOMPATIBLE_CONTROLLER",
                "WRONG_PROTOCOL",
                "WRONG_VERSION",
            }
            else "ERROR"
            if controller_error
            else "MICROPYTHON"
            if validated
            else "CANDIDATE"
            if candidate
            else "DETECTED"
        )
        ports = device.endpoints.get("serial", ())
        mode = state
        return ControllerView(
            device_id=identifier,
            name=str(controller_info.get("board") or info.get("board") or device.name),
            state=state,
            connected=device.connected,
            validated=validated,
            firmware=str(
                controller_info.get("firmware_version")
                or info.get("controller_firmware")
                or ("OSYN Pico non installé" if validated else "À valider")
            ),
            connection="USB" if device.connected else "Aucune",
            health=(
                str(controller_health.get("status") or "Sain")
                if controller_ready
                else str(controller_error.get("message"))
                if controller_error
                else "Maintenance MicroPython disponible"
                if validated
                else "Validation explicite disponible"
                if candidate and device.connected
                else "Détecté comme USB générique"
                if device.connected
                else "Non connecté"
            ),
            capabilities=tuple(sorted(value.value for value in device.capabilities)),
            diagnostics={
                "usb_identity": device.metadata.get("source_id"),
                "current_port": ports[0] if ports else None,
                "serial_number": device.serial_number,
                "micro_python_version": info.get("firmware"),
                "maintenance_warnings": info.get("warnings", ()),
                "controller_identity": controller_info.get("device_id"),
                "protocol_version": controller_info.get("protocol_version"),
                "uptime": controller_health.get("uptime_ms"),
                "cpu_frequency": (
                    controller_health.get("cpu_frequency_hz")
                    or info.get("cpu_frequency_hz")
                ),
                "memory": {
                    "free": controller_health.get("memory_free") or info.get("memory_free"),
                    "allocated": (
                        controller_health.get("memory_allocated")
                        or info.get("memory_allocated")
                    ),
                },
                "reconnection_count": reconnects,
                "protocol_errors": errors,
                "stable_identity": device.identifier,
                "transport_owner": self.transport_ownership.snapshot().get(identifier),
                "last_controller_error": controller_error or None,
            },
            mode=mode,
            modules=_controller_modules(mode, controller_capabilities, self.module_health(identifier)),
            hardware_test_supported=(
                controller_ready and "status_led" in controller_capabilities
            ),
            restart_supported=controller_ready,
            controller_ready=controller_ready,
        )

    def _submit(
        self, name: str, function: Callable[[JobContext], dict[str, Any]]
    ) -> JobRecord:
        if any(
            not record.state.terminal and LogicalResource.PICO.value in record.resources
            for record in self.runtime.jobs_manager.list()
        ):
            raise RuntimeError("une action Microcontrol est déjà en cours")
        return self.runtime.submit_job(
            name,
            function,
            resources=(LogicalResource.PICO, LogicalResource.USB),
        )

    def _controller_command(
        self,
        identifier: str,
        job_name: str,
        command: PicoCommand,
        payload: dict[str, Any],
    ) -> JobRecord:
        device = self.devices.get(identifier, require_connected=True)
        if device is None:
            raise DeviceOperationError("DEVICE_DISCONNECTED", "contrôleur déconnecté")
        if DeviceCapability.OSYN_CONTROLLER not in device.capabilities:
            raise DeviceOperationError(
                "CONTROLLER_NOT_READY",
                "le firmware contrôleur OSYN n'est pas validé",
            )

        def job(context: JobContext) -> dict[str, Any]:
            context.progress(1, 2, "Commande contrôleur explicite")
            with self.transport_ownership.reserve(
                identifier,
                context.job_id,
                PicoTransportMode.CONTROLLER,
            ):
                current = self.devices.get(identifier, require_connected=True)
                if current is None:
                    raise DeviceOperationError("DEVICE_DISCONNECTED", "contrôleur déconnecté")
                try:
                    result = self.controller_client.request(current, command, payload)
                except Exception as error:
                    self.record_link_failure(identifier, error)
                    raise
            if command is PicoCommand.SYSTEM_REBOOT:
                self.invalidate_controller(identifier)
            context.progress(2, 2, "Commande contrôleur terminée")
            return {
                "operation": job_name,
                "device_id": identifier,
                "command": command.value,
                "result": dict(result),
            }

        return self._submit(job_name, job)

    def _apply_handshake(
        self,
        identifier: str,
        handshake: ControllerHandshake,
    ):
        capabilities = {
            DeviceCapability.MICROCONTROL,
            DeviceCapability.OSYN_CONTROLLER,
            DeviceCapability.RECONNECT,
        }
        if "status_led" in handshake.capabilities:
            capabilities.add(DeviceCapability.STATUS_LED)
        if "buzzer" in handshake.capabilities:
            capabilities.add(DeviceCapability.BUZZER)
        self.devices.revoke(identifier, {DeviceCapability.OSYN_CONTROLLER, DeviceCapability.STATUS_LED, DeviceCapability.BUZZER})
        updated = self.devices.enhance(
            identifier,
            capabilities=capabilities,
            state=DeviceState.READY,
            metadata={"controller": handshake.to_dict()},
        )
        with self._lock:
            self._controller_errors.pop(identifier, None)
            self._module_health.pop(identifier, None)
        if self.on_connected is not None:
            self.on_connected(identifier, handshake)
        self.runtime.events_bus.changed("microcontrol")
        return updated

    def invalidate_controller(self, identifier: str) -> None:
        self.devices.revoke(identifier, {DeviceCapability.OSYN_CONTROLLER, DeviceCapability.STATUS_LED, DeviceCapability.BUZZER},
                            metadata={"controller": {}})
        with self._lock:
            self._module_health.pop(identifier, None)
        self.runtime.events_bus.changed("microcontrol")

    def record_link_failure(self, identifier: str, error: Exception) -> None:
        if isinstance(error, TimeoutError) or getattr(error, "code", "") in {
            "CONTROLLER_UNAVAILABLE", "UNCORRELATED_RESPONSE", "INCOMPATIBLE_PROTOCOL", "INCOMPLETE_WRITE",
        }:
            self.invalidate_controller(identifier)
            with self._lock:
                self._controller_errors[identifier] = {"code": getattr(error, "code", "CONTROLLER_UNAVAILABLE"),
                                                       "message": "Connexion Pico interrompue"}

    def disconnect_controller(self, identifier: str) -> None:
        for job in self.runtime.jobs_manager.list():
            if not job.state.terminal and "pico" in job.resources:
                self.runtime.jobs_manager.cancel(job.id)
        self.invalidate_controller(identifier)

    def check_controller(self, identifier: str) -> JobRecord:
        return self._controller_command(identifier, "microcontrol.controller.health", PicoCommand.SYSTEM_PING, {})

    def module_health(self, identifier: str) -> dict[str, Any]:
        with self._lock:
            return {key: dict(value) for key, value in self._module_health.get(identifier, {}).items()}

    def record_module_health(self, identifier: str, module: str, value: dict[str, Any]) -> None:
        changed = False
        with self._lock:
            # Bound to currently known devices and the configured module set.
            if self.devices.get(identifier, require_connected=True) is not None:
                changed = self._module_health.get(identifier, {}).get(module) != value
                self._module_health.setdefault(identifier, {})[module] = dict(value)
            for key in tuple(self._module_health):
                if self.devices.get(key, require_connected=True) is None:
                    self._module_health.pop(key, None)
        if changed:
            self.runtime.events_bus.changed("microcontrol")


def _controller_modules(mode: str, capabilities: tuple[str, ...] = (), health=None) -> tuple[ControllerModuleView, ...]:
    return tuple(ControllerModuleView(row["id"], row["name"], row["state"], row["detail"],
                                     {key: value for key, value in row.items() if key not in {"id", "name", "state", "detail"}})
                 for row in module_views(mode, capabilities, health))
