from __future__ import annotations

from dataclasses import dataclass


WINDOW_WIDTH = 1024
WINDOW_HEIGHT = 600
MIN_WINDOW_WIDTH = WINDOW_WIDTH
MIN_WINDOW_HEIGHT = WINDOW_HEIGHT
HEADER_HEIGHT = 68
DOCK_HEIGHT = 98
DOCK_SIDE_MARGIN = 28
DOCK_GAP = 8
MIN_TOUCH_TARGET = 72

BACKGROUND = "#080B10"
SIDEBAR = "#0D1219"
SURFACE = "#111720"
SURFACE_ALT = "#19222D"
BORDER = "#26313D"
TEXT = "#F4F7FA"
TEXT_SOFT = "#C5CED8"
MUTED = "#8392A3"
ACCENT = "#43C7F4"
ACCENT_DARK = "#123342"
BLUE = "#6BA7FF"
BLUE_DARK = "#172D49"
GREEN = "#45D991"
GREEN_DARK = "#16382C"
AMBER = "#F2C15B"
AMBER_DARK = "#3C321B"
RED = "#FF7078"
RED_DARK = "#451E25"
VIOLET = "#B29AFF"
VIOLET_DARK = "#30284B"
SLATE = "#A0ADBA"
SLATE_DARK = "#26313B"


@dataclass(frozen=True, slots=True)
class ThemePalette:
    identifier: str
    label: str
    background: str
    header: str
    surface: str
    surface_alt: str
    border: str
    text: str
    text_soft: str
    muted: str
    accent: str
    accent_dark: str


THEME_PALETTES = {
    "osyn": ThemePalette(
        "osyn", "OSYN Cyan", BACKGROUND, SIDEBAR, SURFACE, SURFACE_ALT,
        BORDER, TEXT, TEXT_SOFT, MUTED, ACCENT, ACCENT_DARK,
    ),
    "graphite": ThemePalette(
        "graphite", "Graphite", "#0B0D10", "#101318", "#15191F", "#20262E",
        "#303843", "#F1F3F5", "#C9CED4", "#8E99A6", "#A9BAC8", "#25303A",
    ),
    "midnight": ThemePalette(
        "midnight", "Midnight Blue", "#070A12", "#0B1020", "#11182A", "#19243A",
        "#283957", "#F3F6FC", "#C5CDE0", "#8291AE", "#69A7FF", "#172E50",
    ),
}


def theme_palette(identifier: str) -> ThemePalette:
    return THEME_PALETTES.get(identifier, THEME_PALETTES["osyn"])


@dataclass(frozen=True, slots=True)
class ShellLayout:
    width: int
    height: int
    header_height: int
    content_height: int
    dock_height: int
    dock_item_width: int
    dock_items: int

    @property
    def touch_friendly(self) -> bool:
        return self.dock_item_width >= 120 and self.dock_height >= MIN_TOUCH_TARGET


def shell_layout(width: int = WINDOW_WIDTH, height: int = WINDOW_HEIGHT, dock_items: int = 6) -> ShellLayout:
    if width < 1 or height < 1 or dock_items < 1:
        raise ValueError("dimensions de layout invalides")
    available = width - (DOCK_SIDE_MARGIN * 2) - (DOCK_GAP * (dock_items - 1))
    item_width = max(0, available // dock_items)
    return ShellLayout(
        width=width,
        height=height,
        header_height=HEADER_HEIGHT,
        content_height=max(0, height - HEADER_HEIGHT - DOCK_HEIGHT),
        dock_height=DOCK_HEIGHT,
        dock_item_width=item_width,
        dock_items=dock_items,
    )


@dataclass(frozen=True, slots=True)
class StatusVisual:
    key: str
    label: str
    foreground: str
    background: str


_STATUS_VISUALS = {
    "READY": StatusVisual("READY", "PRÊT", ACCENT, ACCENT_DARK),
    "AVAILABLE": StatusVisual("AVAILABLE", "DISPONIBLE", GREEN, GREEN_DARK),
    "UNKNOWN": StatusVisual("UNKNOWN", "INCONNU", AMBER, AMBER_DARK),
    "UNAVAILABLE": StatusVisual("UNAVAILABLE", "INDISPONIBLE", SLATE, SLATE_DARK),
    "DISABLED": StatusVisual("DISABLED", "DÉSACTIVÉ", MUTED, SURFACE_ALT),
    "ERROR": StatusVisual("ERROR", "ERREUR", RED, RED_DARK),
    "QUEUED": StatusVisual("QUEUED", "EN ATTENTE", AMBER, AMBER_DARK),
    "RUNNING": StatusVisual("RUNNING", "EN COURS", BLUE, BLUE_DARK),
    "STOPPING": StatusVisual("STOPPING", "ARRÊT…", AMBER, AMBER_DARK),
    "SUCCEEDED": StatusVisual("SUCCEEDED", "TERMINÉ", GREEN, GREEN_DARK),
    "FAILED": StatusVisual("FAILED", "ÉCHEC", RED, RED_DARK),
    "CANCELLED": StatusVisual("CANCELLED", "ANNULÉ", MUTED, SURFACE_ALT),
    "TIMED OUT": StatusVisual("TIMED_OUT", "TIMEOUT", RED, RED_DARK),
    "SIMULATION": StatusVisual("SIMULATION", "SIMULATION", VIOLET, VIOLET_DARK),
}


def normalize_status(value: object, default: str = "UNKNOWN") -> str:
    if isinstance(value, str):
        normalized = value.strip().upper()
        if normalized:
            return normalized
    return default


def status_visual(value: object) -> StatusVisual:
    normalized = normalize_status(value)
    return _STATUS_VISUALS.get(normalized, _STATUS_VISUALS["UNKNOWN"])


def all_status_visuals() -> tuple[StatusVisual, ...]:
    return tuple(_STATUS_VISUALS.values())
