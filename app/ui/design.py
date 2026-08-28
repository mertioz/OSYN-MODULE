from __future__ import annotations

from dataclasses import dataclass


WINDOW_WIDTH = 1024
WINDOW_HEIGHT = 600
MIN_WINDOW_WIDTH = WINDOW_WIDTH
MIN_WINDOW_HEIGHT = WINDOW_HEIGHT

BACKGROUND = "#0B1016"
SIDEBAR = "#0E151D"
SURFACE = "#121B25"
SURFACE_ALT = "#182431"
BORDER = "#263544"
TEXT = "#F3F6F8"
TEXT_SOFT = "#C4CDD6"
MUTED = "#8291A1"
ACCENT = "#42D6B5"
ACCENT_DARK = "#173E3A"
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
class StatusVisual:
    key: str
    label: str
    foreground: str
    background: str


_STATUS_VISUALS = {
    "AVAILABLE": StatusVisual("AVAILABLE", "DISPONIBLE", GREEN, GREEN_DARK),
    "UNKNOWN": StatusVisual("UNKNOWN", "INCONNU", AMBER, AMBER_DARK),
    "UNAVAILABLE": StatusVisual("UNAVAILABLE", "INDISPONIBLE", SLATE, SLATE_DARK),
    "DISABLED": StatusVisual("DISABLED", "DÉSACTIVÉ", MUTED, SURFACE_ALT),
    "ERROR": StatusVisual("ERROR", "ERREUR", RED, RED_DARK),
    "QUEUED": StatusVisual("QUEUED", "EN ATTENTE", AMBER, AMBER_DARK),
    "RUNNING": StatusVisual("RUNNING", "EN COURS", BLUE, BLUE_DARK),
    "SUCCEEDED": StatusVisual("SUCCEEDED", "TERMINÉ", GREEN, GREEN_DARK),
    "FAILED": StatusVisual("FAILED", "ÉCHEC", RED, RED_DARK),
    "CANCELLED": StatusVisual("CANCELLED", "ANNULÉ", MUTED, SURFACE_ALT),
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
