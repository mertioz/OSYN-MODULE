from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class ScreenId(str, Enum):
    DASHBOARD = "dashboard"
    MODULES = "modules"
    NETWORK = "network"
    JOBS = "jobs"
    EVENTS = "events"
    SYSTEM = "system"


@dataclass(frozen=True, slots=True)
class NavigationItem:
    screen: ScreenId
    label: str
    marker: str


NAVIGATION_ITEMS = (
    NavigationItem(ScreenId.DASHBOARD, "Dashboard", "01"),
    NavigationItem(ScreenId.MODULES, "Modules", "02"),
    NavigationItem(ScreenId.NETWORK, "Réseau", "03"),
    NavigationItem(ScreenId.JOBS, "Jobs", "04"),
    NavigationItem(ScreenId.EVENTS, "Événements", "05"),
    NavigationItem(ScreenId.SYSTEM, "Système", "06"),
)


class NavigationState:
    def __init__(self, initial: ScreenId | str = ScreenId.DASHBOARD) -> None:
        self._current = ScreenId(initial)

    @property
    def current(self) -> ScreenId:
        return self._current

    def select(self, screen: ScreenId | str) -> bool:
        selected = ScreenId(screen)
        changed = selected is not self._current
        self._current = selected
        return changed
