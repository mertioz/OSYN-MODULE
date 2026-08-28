import re
from dataclasses import dataclass, field
from typing import Any, Mapping, Pattern

from app.hardware.inventory import SerialDevice


@dataclass(frozen=True, slots=True)
class DeviceMatcher:
    """Criteres cumulatifs permettant d'identifier un candidat materiel."""

    vid: int | None = None
    pid: int | None = None
    serial_number: str | None = None
    manufacturer: str | None = None
    product: str | None = None
    description: str | None = None
    pattern: str | None = None
    _compiled_pattern: Pattern[str] | None = field(
        init=False, default=None, repr=False, compare=False
    )

    def __post_init__(self) -> None:
        for name in ("vid", "pid"):
            value = getattr(self, name)
            if value is not None and (
                isinstance(value, bool)
                or not isinstance(value, int)
                or not 0 <= value <= 0xFFFF
            ):
                raise ValueError(f"{name} doit etre un entier USB entre 0 et 65535")
        for name in (
            "serial_number",
            "manufacturer",
            "product",
            "description",
            "pattern",
        ):
            value = getattr(self, name)
            if value is not None and (
                not isinstance(value, str) or not value.strip()
            ):
                raise ValueError(f"{name} doit etre une chaine non vide")
        if self.pattern is not None:
            try:
                compiled = re.compile(self.pattern, re.IGNORECASE)
            except re.error as exc:
                raise ValueError(f"pattern regex invalide : {exc}") from exc
            object.__setattr__(self, "_compiled_pattern", compiled)

    @property
    def has_criteria(self) -> bool:
        return any(
            value is not None
            for value in (
                self.vid,
                self.pid,
                self.serial_number,
                self.manufacturer,
                self.product,
                self.description,
                self.pattern,
            )
        )

    def matches(self, device: SerialDevice) -> bool:
        if not self.has_criteria:
            return False
        if self.vid is not None and device.vid != self.vid:
            return False
        if self.pid is not None and device.pid != self.pid:
            return False
        if self.serial_number is not None and not self._exact(
            self.serial_number, device.serial_number
        ):
            return False
        if self.manufacturer is not None and not self._contains(
            self.manufacturer, device.manufacturer
        ):
            return False
        if self.product is not None and not self._contains(
            self.product, device.product
        ):
            return False
        if self.description is not None and not self._contains(
            self.description, device.description
        ):
            return False
        if self._compiled_pattern is not None:
            searchable = "\n".join(device.searchable_values())
            if self._compiled_pattern.search(searchable) is None:
                return False
        return True

    @staticmethod
    def _exact(expected: str, actual: str | None) -> bool:
        return actual is not None and expected.casefold() == actual.casefold()

    @staticmethod
    def _contains(expected: str, actual: str | None) -> bool:
        return actual is not None and expected.casefold() in actual.casefold()

    def to_dict(self) -> dict[str, Any]:
        return {
            "vid": self.vid,
            "pid": self.pid,
            "serial_number": self.serial_number,
            "manufacturer": self.manufacturer,
            "product": self.product,
            "description": self.description,
            "pattern": self.pattern,
        }


def match_profiles(
    devices: tuple[SerialDevice, ...],
    profiles: Mapping[str, DeviceMatcher],
) -> dict[str, tuple[SerialDevice, ...]]:
    return {
        name: tuple(device for device in devices if matcher.matches(device))
        for name, matcher in profiles.items()
    }
