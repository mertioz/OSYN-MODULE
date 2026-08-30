from __future__ import annotations

import threading
from pathlib import Path
from typing import Any, Callable

from app.devices.filesystems import (
    DeviceDirectory,
    DeviceFilesystemRouter,
    DeviceOperationError,
    ExecutionResult,
    TransferResult,
)
from app.devices.models import DeviceCapability
from app.microcontrol.ownership import PicoTransportCoordinator, PicoTransportMode
from app.runtime.jobs import JobContext
from app.runtime.models import JobRecord, LogicalResource
from app.runtime.service import RuntimeService


class DeviceFilesystemService:
    """Async device file operations with a small shared UI cache."""

    def __init__(
        self,
        runtime: RuntimeService,
        router: DeviceFilesystemRouter,
        *,
        transport_ownership: PicoTransportCoordinator | None = None,
    ) -> None:
        self.runtime = runtime
        self.router = router
        self.transport_ownership = transport_ownership or PicoTransportCoordinator()
        self._listings: dict[str, DeviceDirectory] = {}
        self._lock = threading.RLock()

    def snapshot(self) -> dict[str, Any]:
        sources = self.router.sources()
        connected = {source.device_id for source in sources}
        with self._lock:
            listings = {
                key: value
                for key, value in self._listings.items()
                if key in connected
            }
            self._listings = listings
        return {
            "sources": [source.to_dict() for source in sources],
            "listings": {
                key: {
                    "device_id": value.device_id,
                    "path": value.path,
                    "truncated": value.truncated,
                    "error": value.error,
                    "warnings": [warning.to_dict() for warning in value.warnings],
                    "entries": [
                        {
                            "name": entry.name,
                            "path": entry.path,
                            "kind": entry.kind,
                            "size_bytes": entry.size_bytes,
                        }
                        for entry in value.entries
                    ],
                }
                for key, value in listings.items()
            },
        }

    def open_route(self, identifier: str):
        return self.router.open_route(identifier)

    def submit_list(self, identifier: str, path: str = "/") -> JobRecord:
        def job(context: JobContext) -> dict[str, Any]:
            context.progress(1, 3, "Connexion au stockage de l'appareil")
            with self.transport_ownership.reserve(
                identifier,
                context.job_id,
                PicoTransportMode.MAINTENANCE,
            ):
                device, adapter = self.router.adapter_for(identifier)
                context.check_cancelled()
                listing = adapter.list(device, path, context)
                self._ensure_connected(identifier)
            with self._lock:
                self._listings[identifier] = listing
            context.progress(3, 3, "Dossier de l'appareil chargé")
            return {
                "operation": "device.files.list",
                "device_id": identifier,
                "path": listing.path,
                "count": len(listing.entries),
                "truncated": listing.truncated,
            }

        return self._submit("device.files.list", job)

    def submit_upload(
        self,
        identifier: str,
        local_path: str | Path,
        remote_path: str,
        *,
        required_capability: DeviceCapability = DeviceCapability.FILE_TRANSFER,
    ) -> JobRecord:
        source = Path(local_path)

        def job(context: JobContext) -> dict[str, Any]:
            with self.transport_ownership.reserve(
                identifier,
                context.job_id,
                PicoTransportMode.MAINTENANCE,
            ):
                device, adapter = self.router.adapter_for(identifier)
                if required_capability not in device.capabilities:
                    raise DeviceOperationError(
                        "ACTION_UNSUPPORTED",
                        "le transfert demandé n'est pas validé pour cet appareil",
                    )
                context.progress(1, 3, "Envoi explicite vers l'appareil")
                transfer = adapter.upload(device, source, remote_path, context)
                written, warnings = _transfer_values(transfer)
                self._ensure_connected(identifier)
            context.progress(3, 3, "Fichier envoyé")
            return {
                "operation": "device.files.upload",
                "device_id": identifier,
                "remote_path": remote_path,
                "bytes": written,
                "executed": False,
                "warnings": warnings,
            }

        return self._submit("device.files.upload", job)

    def submit_download(
        self, identifier: str, remote_path: str, local_path: str | Path
    ) -> JobRecord:
        target = Path(local_path)

        def job(context: JobContext) -> dict[str, Any]:
            with self.transport_ownership.reserve(
                identifier,
                context.job_id,
                PicoTransportMode.MAINTENANCE,
            ):
                device, adapter = self.router.adapter_for(identifier)
                context.progress(1, 3, "Téléchargement explicite depuis l'appareil")
                transfer = adapter.download(device, remote_path, target, context)
                written, warnings = _transfer_values(transfer)
                self._ensure_connected(identifier)
            context.progress(3, 3, "Fichier téléchargé")
            return {
                "operation": "device.files.download",
                "device_id": identifier,
                "local_path": str(target),
                "bytes": written,
                "warnings": warnings,
            }

        return self._submit("device.files.download", job)

    def submit_run_python(self, identifier: str, local_path: str | Path) -> JobRecord:
        source = Path(local_path)

        def job(context: JobContext) -> dict[str, Any]:
            with self.transport_ownership.reserve(
                identifier,
                context.job_id,
                PicoTransportMode.MAINTENANCE,
            ):
                device, adapter = self.router.adapter_for(identifier)
                if DeviceCapability.RUN_PYTHON not in device.capabilities:
                    raise DeviceOperationError(
                        "ACTION_UNSUPPORTED",
                        "l'exécution Python n'est pas validée pour cet appareil",
                    )
                context.progress(1, 2, "Exécution explicite sur le contrôleur")
                execution = adapter.run_python(device, source, context)
                output, warnings = _execution_values(execution)
                self._ensure_connected(identifier)
            context.progress(2, 2, "Exécution terminée")
            return {
                "operation": "device.python.run",
                "device_id": identifier,
                "output": output[-4096:],
                "warnings": warnings,
            }

        return self._submit("device.python.run", job)

    def _ensure_connected(self, identifier: str) -> None:
        if self.router.registry.get(identifier, require_connected=True) is None:
            raise DeviceOperationError("DEVICE_DISCONNECTED", "appareil débranché pendant l'opération")

    def _submit(
        self, name: str, function: Callable[[JobContext], dict[str, Any]]
    ) -> JobRecord:
        if any(
            not record.state.terminal and record.name.startswith("device.")
            for record in self.runtime.jobs_manager.list()
        ):
            raise RuntimeError("une opération appareil est déjà en cours")
        return self.runtime.submit_job(
            name,
            function,
            resources=(LogicalResource.PICO, LogicalResource.USB),
        )


def _transfer_values(value: TransferResult | int) -> tuple[int, list[dict[str, Any]]]:
    if isinstance(value, TransferResult):
        return (
            value.bytes_transferred,
            [warning.to_dict() for warning in value.warnings],
        )
    return int(value), []


def _execution_values(
    value: ExecutionResult | str,
) -> tuple[str, list[dict[str, Any]]]:
    if isinstance(value, ExecutionResult):
        return value.output, [warning.to_dict() for warning in value.warnings]
    return str(value), []
