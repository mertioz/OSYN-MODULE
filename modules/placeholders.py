from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from modules.base import ModuleReport, ModuleStatus, OSYNModule
from modules.registry import ModuleRegistry


@dataclass(frozen=True, slots=True)
class ModuleDefinition:
    identifier: str
    display_name: str
    description: str


DEFAULT_MODULES = (
    ModuleDefinition("pico", "Pico 2 W", "Controleur auxiliaire Raspberry Pi Pico"),
    ModuleDefinition("proxmark", "Proxmark3", "Interface Proxmark3 RFID/NFC"),
    ModuleDefinition("subghz", "Sub-GHz", "Interface radio Sub-GHz"),
    ModuleDefinition("infrared", "Infrarouge", "Interface infrarouge"),
    ModuleDefinition("ibutton", "iButton", "Interface de lecture iButton"),
)
DISCOVERABLE_MODULES = {"pico", "proxmark"}


class PlaceholderModule(OSYNModule):
    """Declaration sans acces materiel, remplacee plus tard par un vrai pilote."""

    def __init__(self, definition: ModuleDefinition, enabled: bool) -> None:
        super().__init__(
            definition.identifier,
            definition.display_name,
            definition.description,
        )
        self.enabled = enabled

    def diagnose(self) -> ModuleReport:
        if not self.enabled:
            return self.report(
                ModuleStatus.DISABLED,
                message="Module desactive dans la configuration",
                metadata={"driver": "not_configured"},
            )
        return self.report(
            ModuleStatus.UNAVAILABLE,
            message="Aucun pilote materiel n'est encore configure",
            metadata={"driver": "not_configured"},
        )


class DiscoverablePlaceholderModule(OSYNModule):
    """Placeholder prudent pouvant signaler un candidat non valide."""

    def __init__(
        self,
        definition: ModuleDefinition,
        enabled: bool,
        candidates: Sequence[Mapping[str, Any]] = (),
        discovery_enabled: bool = True,
        discovery_error_count: int = 0,
    ) -> None:
        super().__init__(
            definition.identifier,
            definition.display_name,
            definition.description,
        )
        self.enabled = enabled
        self.candidates = tuple(dict(candidate) for candidate in candidates)
        self.discovery_enabled = discovery_enabled
        self.discovery_error_count = discovery_error_count

    def diagnose(self) -> ModuleReport:
        metadata: dict[str, Any] = {
            "driver": "not_configured",
            "candidate_count": len(self.candidates),
            "validation": "driver_handshake_required",
            "discovery_error_count": self.discovery_error_count,
        }
        if not self.enabled:
            return self.report(
                ModuleStatus.DISABLED,
                message="Module desactive dans la configuration",
                metadata=metadata,
            )
        if self.candidates:
            metadata["candidates"] = [dict(candidate) for candidate in self.candidates]
            return self.report(
                ModuleStatus.UNKNOWN,
                message=(
                    "Candidat materiel detecte ; pilote et handshake encore requis"
                ),
                metadata=metadata,
            )
        if not self.discovery_enabled:
            message = "Decouverte materielle desactivee"
        elif self.discovery_error_count:
            message = "Aucun candidat ; decouverte materielle incomplete"
        else:
            message = "Aucun peripherique candidat detecte"
        return self.report(
            ModuleStatus.UNAVAILABLE,
            message=message,
            metadata=metadata,
        )


def build_default_registry(
    module_settings: Mapping[str, bool],
    candidates: Mapping[str, Sequence[Mapping[str, Any]]] | None = None,
    discovery_enabled: bool = True,
    discovery_error_count: int = 0,
) -> ModuleRegistry:
    registry = ModuleRegistry()
    candidate_map = candidates or {}
    for definition in DEFAULT_MODULES:
        if definition.identifier in DISCOVERABLE_MODULES:
            module = DiscoverablePlaceholderModule(
                definition,
                enabled=module_settings.get(definition.identifier, False),
                candidates=candidate_map.get(definition.identifier, ()),
                discovery_enabled=discovery_enabled,
                discovery_error_count=discovery_error_count,
            )
        else:
            module = PlaceholderModule(
                definition,
                enabled=module_settings.get(definition.identifier, False),
            )
        registry.register(module)
    return registry
