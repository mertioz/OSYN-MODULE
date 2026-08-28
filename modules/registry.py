import logging
from collections.abc import Iterable

from modules.base import ModuleReport, ModuleStatus, OSYNModule


class DuplicateModuleError(ValueError):
    """Signale qu'un identifiant est deja present dans le registre."""


class ModuleRegistry:
    """Registre central et tolerant aux erreurs pour les modules OSYN."""

    def __init__(self, modules: Iterable[OSYNModule] = ()) -> None:
        self._modules: dict[str, OSYNModule] = {}
        self._logger = logging.getLogger("osyn.modules")
        for module in modules:
            self.register(module)

    def register(self, module: OSYNModule) -> None:
        if module.identifier in self._modules:
            raise DuplicateModuleError(
                f"Le module '{module.identifier}' est deja enregistre"
            )
        self._modules[module.identifier] = module

    def get(self, identifier: str) -> OSYNModule:
        try:
            return self._modules[identifier]
        except KeyError as exc:
            raise KeyError(f"Module inconnu : {identifier}") from exc

    def all(self) -> tuple[OSYNModule, ...]:
        return tuple(self._modules.values())

    def refresh(self, identifier: str) -> ModuleReport:
        module = self.get(identifier)
        try:
            report = module.diagnose()
            if not isinstance(report, ModuleReport):
                raise TypeError("diagnose() doit retourner un ModuleReport")
            if report.identifier != module.identifier:
                raise ValueError("Le rapport utilise un identifiant de module different")
            return report
        except Exception as exc:  # Un pilote ne doit jamais arreter le registre.
            self._logger.error(
                "Diagnostic impossible pour le module %s : %s",
                identifier,
                exc,
            )
            return module.report(
                ModuleStatus.ERROR,
                message=f"{type(exc).__name__}: {exc}",
            )

    def refresh_all(self) -> tuple[ModuleReport, ...]:
        return tuple(self.refresh(identifier) for identifier in self._modules)

    def states(self) -> dict[str, ModuleStatus]:
        return {
            report.identifier: report.status for report in self.refresh_all()
        }

    def __len__(self) -> int:
        return len(self._modules)
