from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any


DEFAULT_POWER_SUPPLY_ROOT = Path("/sys/class/power_supply")


@dataclass(frozen=True, slots=True)
class BatteryStatus:
    """A real battery exposed by the Linux power-supply subsystem."""

    available: bool = False
    percentage: int | None = None
    state: str = "UNAVAILABLE"
    source: str | None = None
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "available": self.available,
            "percentage": self.percentage,
            "state": self.state,
            "source": self.source,
            "error": self.error,
        }


def read_battery_status(
    power_supply_root: str | Path = DEFAULT_POWER_SUPPLY_ROOT,
) -> BatteryStatus:
    """Read a supported sysfs battery without probing or opening hardware."""

    root = Path(power_supply_root)
    if not root.is_dir():
        return BatteryStatus()
    try:
        candidates = sorted(root.iterdir(), key=lambda path: path.name.casefold())
    except OSError as exc:
        return BatteryStatus(error=f"{type(exc).__name__}: {exc}")

    errors: list[str] = []
    for candidate in candidates:
        try:
            supply_type = _read_text(candidate / "type")
            if supply_type.casefold() != "battery":
                continue
            percentage = int(_read_text(candidate / "capacity"))
            if not 0 <= percentage <= 100:
                raise ValueError("capacity hors limites")
            raw_state = _read_optional_text(candidate / "status")
        except (OSError, UnicodeError, ValueError) as exc:
            errors.append(f"{candidate.name}: {type(exc).__name__}: {exc}")
            continue
        return BatteryStatus(
            available=True,
            percentage=percentage,
            state=_normalize_state(raw_state),
            source=candidate.name,
        )
    return BatteryStatus(error=" · ".join(errors) or None)


def _read_text(path: Path) -> str:
    value = path.read_text(encoding="utf-8", errors="strict").strip()
    if not value:
        raise ValueError(f"valeur vide dans {path.name}")
    return value


def _read_optional_text(path: Path) -> str:
    try:
        return _read_text(path)
    except FileNotFoundError:
        return "Unknown"


def _normalize_state(value: str) -> str:
    normalized = value.strip().replace(" ", "_").upper()
    return normalized or "UNKNOWN"
