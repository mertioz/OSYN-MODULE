import logging
from collections import Counter
from collections.abc import Callable, Mapping
from typing import Any

from app.configuration import OSYNConfig
from app.core.system_health import get_system_health
from app.core.system_info import get_system_info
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
    ) -> None:
        self.config = config
        self.registry = (
            registry
            if registry is not None
            else build_default_registry(config.modules)
        )
        self._system_info_provider = system_info_provider
        self._system_health_provider = system_health_provider
        self._logger = logging.getLogger("osyn.application")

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

    def doctor(self) -> dict[str, Any]:
        system = self._collect("systeme", self._system_info_provider)
        health = self._collect("sante", self._system_health_provider)
        reports = self.registry.refresh_all()
        has_error = (
            "error" in system
            or "error" in health
            or any(report.status is ModuleStatus.ERROR for report in reports)
        )
        return {
            "overall_status": (
                ModuleStatus.ERROR.value
                if has_error
                else ModuleStatus.AVAILABLE.value
            ),
            "system": system,
            "health": health,
            "configuration": self.config.to_dict(),
            "module_summary": self._module_summary(reports),
            "modules": [report.to_dict() for report in reports],
        }
