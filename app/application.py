import logging
from collections import Counter
from collections.abc import Callable, Mapping
from typing import Any

from app.configuration import OSYNConfig
from app.core.system_health import get_system_health
from app.core.system_info import get_system_info
from app.hardware.discovery import SerialDiscovery
from app.hardware.inventory import HardwareInventory, SerialDevice
from app.hardware.matching import match_profiles
from modules.base import ModuleReport, ModuleStatus
from modules.placeholders import build_default_registry
from modules.registry import ModuleRegistry


DiagnosticProvider = Callable[[], Mapping[str, Any]]


class OSYNApplication:
    """Assemble configuration, diagnostics systeme et modules OSYN."""

    def __init__(
        self,
        config: OSYNConfig,
        registry: ModuleRegistry | None = None,
        system_info_provider: DiagnosticProvider = get_system_info,
        system_health_provider: DiagnosticProvider = get_system_health,
        hardware_discovery: SerialDiscovery | None = None,
        hardware_inventory: HardwareInventory | None = None,
        runtime_health_provider: DiagnosticProvider | None = None,
    ) -> None:
        self.config = config
        self._registry = registry
        self._system_info_provider = system_info_provider
        self._system_health_provider = system_health_provider
        self._hardware_discovery = (
            hardware_discovery
            if hardware_discovery is not None
            else SerialDiscovery()
        )
        self._hardware_inventory = hardware_inventory
        self._runtime_health_provider = runtime_health_provider
        self._hardware_candidates: dict[str, tuple[SerialDevice, ...]] | None = None
        self._logger = logging.getLogger("osyn.application")

    @property
    def registry(self) -> ModuleRegistry:
        if self._registry is None:
            inventory = self._get_hardware_inventory()
            candidates = self._get_hardware_candidates()
            self._registry = build_default_registry(
                self.config.modules,
                candidates={
                    name: tuple(device.to_dict() for device in devices)
                    for name, devices in candidates.items()
                },
                discovery_enabled=inventory.discovery_enabled,
                discovery_error_count=len(inventory.errors),
            )
        return self._registry

    def _get_hardware_inventory(self) -> HardwareInventory:
        if self._hardware_inventory is None:
            self._hardware_inventory = self._hardware_discovery.discover(
                enabled=self.config.hardware.discovery_enabled
            )
        return self._hardware_inventory

    def _get_hardware_candidates(self) -> dict[str, tuple[SerialDevice, ...]]:
        if self._hardware_candidates is None:
            inventory = self._get_hardware_inventory()
            self._hardware_candidates = match_profiles(
                inventory.serial_devices,
                self.config.hardware.profiles,
            )
        return self._hardware_candidates

    def _collect(
        self, component: str, provider: DiagnosticProvider
    ) -> dict[str, Any]:
        try:
            result = provider()
            if not isinstance(result, Mapping):
                raise TypeError("le diagnostic doit retourner un mapping")
            return dict(result)
        except Exception as exc:
            self._logger.error("Diagnostic %s impossible : %s", component, exc)
            return {
                "error": {
                    "type": type(exc).__name__,
                    "message": str(exc),
                }
            }

    @staticmethod
    def _module_summary(reports: tuple[ModuleReport, ...]) -> dict[str, Any]:
        counts = Counter(report.status.value for report in reports)
        return {
            "total": len(reports),
            "by_status": {
                status.value: counts.get(status.value, 0) for status in ModuleStatus
            },
        }

    def status(self) -> dict[str, Any]:
        reports = self.registry.refresh_all()
        system = self._collect("systeme", self._system_info_provider)
        health = self._collect("sante", self._system_health_provider)
        core_status = (
            ModuleStatus.ERROR
            if "error" in system or "error" in health
            else ModuleStatus.AVAILABLE
        )
        return {
            "application": {
                "name": "OSYN MODULE V1",
                "device_name": self.config.device_name,
                "status": core_status.value,
            },
            "system": system,
            "health": health,
            "modules": self._module_summary(reports),
        }

    def modules(self) -> dict[str, Any]:
        reports = self.registry.refresh_all()
        return {
            "summary": self._module_summary(reports),
            "modules": [report.to_dict() for report in reports],
        }

    def effective_config(self) -> dict[str, Any]:
        return self.config.to_dict()

    def hardware(self) -> dict[str, Any]:
        inventory = self._get_hardware_inventory()
        candidates = self._get_hardware_candidates()
        candidate_payload = {
            name: [device.to_dict() for device in devices]
            for name, devices in candidates.items()
        }
        return {
            "inventory": inventory.to_dict(),
            "candidates": candidate_payload,
            "summary": {
                "serial_ports": len(inventory.serial_devices),
                "candidate_matches": sum(
                    len(devices) for devices in candidates.values()
                ),
                "profile_candidate_counts": {
                    name: len(devices) for name, devices in candidates.items()
                },
                "validated_devices": 0,
            },
        }

    def doctor(self) -> dict[str, Any]:
        system = self._collect("systeme", self._system_info_provider)
        health = self._collect("sante", self._system_health_provider)
        hardware = self.hardware()
        reports = self.registry.refresh_all()
        runtime = (
            self._collect("runtime", self._runtime_health_provider)
            if self._runtime_health_provider is not None
            else {
                "status": "UNAVAILABLE",
                "message": "runtime non initialise dans ce contexte",
            }
        )
        has_error = (
            "error" in system
            or "error" in health
            or any(report.status is ModuleStatus.ERROR for report in reports)
            or runtime.get("status") == "ERROR"
            or "error" in runtime
        )
        return {
            "overall_status": (
                ModuleStatus.ERROR.value
                if has_error
                else ModuleStatus.AVAILABLE.value
            ),
            "system": system,
            "health": health,
            "hardware": hardware,
            "configuration": self.config.to_dict(),
            "runtime": runtime,
            "module_summary": self._module_summary(reports),
            "modules": [report.to_dict() for report in reports],
        }
