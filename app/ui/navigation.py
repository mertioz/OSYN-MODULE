from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class ScreenId(str, Enum):
    HOME = "home"
    FILES = "files"
    PYTHON = "python"
    NETWORK = "network"
    TOOLS = "tools"
    MICROCONTROL = "microcontrol"
    USB = "usb"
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
    NavigationItem(ScreenId.TOOLS, "Outils", "◈"),
    NavigationItem(ScreenId.MORE, "Plus", "•••"),
)


SECONDARY_ITEMS = (
    NavigationItem(ScreenId.MICROCONTROL, "Contrôleur Pico", "µC"),
    NavigationItem(ScreenId.USB, "USB", "↔"),
    NavigationItem(ScreenId.SETTINGS, "Réglages", "⚙"),
)

SECTION_ITEMS = (*NAVIGATION_ITEMS[:4], *SECONDARY_ITEMS)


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
