from dataclasses import dataclass
from typing import Mapping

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


def build_default_registry(module_settings: Mapping[str, bool]) -> ModuleRegistry:
    registry = ModuleRegistry()
    for definition in DEFAULT_MODULES:
        registry.register(
            PlaceholderModule(
                definition,
                enabled=module_settings.get(definition.identifier, False),
            )
        )
    return registry
