from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class ScreenId(str, Enum):
    HOME = "home"
    FILES = "files"
    PYTHON = "python"
    NETWORK = "network"
    WIRELESS = "wireless"
    MICROCONTROL = "microcontrol"
    DEVICES = "devices"
    USB = "devices"  # compatibility alias for older integrations
    SETTINGS = "settings"
    MORE = "more"


@dataclass(frozen=True, slots=True)
class NavigationItem:
    screen: ScreenId
    label: str
    marker: str


NAVIGATION_ITEMS = (
    NavigationItem(ScreenId.FILES, "Fichiers", "▤"),
    NavigationItem(ScreenId.PYTHON, "Python", ">_"),
    NavigationItem(ScreenId.NETWORK, "Réseau", "⌁"),
    NavigationItem(ScreenId.DEVICES, "Appareils", "◈"),
    NavigationItem(ScreenId.MORE, "Plus", "•••"),
)


SECONDARY_ITEMS = (
    NavigationItem(ScreenId.WIRELESS, "Signaux radio", "◌"),
    NavigationItem(ScreenId.MICROCONTROL, "Contrôleur Pico", "µC"),
    NavigationItem(ScreenId.SETTINGS, "Réglages", "⚙"),
)

SECTION_ITEMS = (*NAVIGATION_ITEMS[:3], *SECONDARY_ITEMS[:2], NAVIGATION_ITEMS[3], SECONDARY_ITEMS[2])


class NavigationState:
    def __init__(self, initial: ScreenId | str = ScreenId.HOME) -> None:
        self._current = ScreenId(initial)

    @property
    def current(self) -> ScreenId:
        return self._current

    def select(self, screen: ScreenId | str) -> bool:
        selected = ScreenId(screen)
        changed = selected is not self._current
        self._current = selected
        return changed
