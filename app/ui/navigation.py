from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class ScreenId(str, Enum):
    HOME = "home"
    FILES = "files"
    PYTHON = "python"
    NETWORK = "network"
    WIRELESS = "wireless"
    USB = "usb"
    SETTINGS = "settings"


@dataclass(frozen=True, slots=True)
class NavigationItem:
    screen: ScreenId
    label: str
    marker: str


NAVIGATION_ITEMS = (
    NavigationItem(ScreenId.FILES, "Files", "▤"),
    NavigationItem(ScreenId.PYTHON, "Python", ">_"),
    NavigationItem(ScreenId.NETWORK, "Network", "⌁"),
    NavigationItem(ScreenId.WIRELESS, "Wireless", "◌"),
    NavigationItem(ScreenId.USB, "USB", "USB"),
    NavigationItem(ScreenId.SETTINGS, "Settings", "⚙"),
)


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
