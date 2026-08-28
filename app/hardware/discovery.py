import logging
import platform
from collections.abc import Callable, Iterable
from datetime import datetime, timezone
from typing import Any

from app.hardware.inventory import (
    HardwareDiscoveryIssue,
    HardwareInventory,
    SerialDevice,
)


PortProvider = Callable[[], Iterable[Any]]


def _pyserial_ports() -> Iterable[Any]:
    try:
        from serial.tools import list_ports
    except ImportError as exc:
        raise RuntimeError("pyserial n'est pas installe") from exc
    return list_ports.comports()


def _optional_text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _optional_int(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _normalize_port(port: Any) -> SerialDevice:
    return SerialDevice(
        device=_optional_text(getattr(port, "device", None)),
        name=_optional_text(getattr(port, "name", None)),
        description=_optional_text(getattr(port, "description", None)),
        hwid=_optional_text(getattr(port, "hwid", None)),
        vid=_optional_int(getattr(port, "vid", None)),
        pid=_optional_int(getattr(port, "pid", None)),
        serial_number=_optional_text(getattr(port, "serial_number", None)),
        manufacturer=_optional_text(getattr(port, "manufacturer", None)),
        product=_optional_text(getattr(port, "product", None)),
        location=_optional_text(getattr(port, "location", None)),
        interface=_optional_text(getattr(port, "interface", None)),
    )


def _utc_timestamp(now: datetime) -> str:
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return now.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


class SerialDiscovery:
    """Inventorie les ports exposes par pyserial sans jamais les ouvrir."""

    def __init__(
        self,
        port_provider: PortProvider = _pyserial_ports,
        now_provider: Callable[[], datetime] | None = None,
        platform_provider: Callable[[], str] = platform.platform,
    ) -> None:
        self._port_provider = port_provider
        self._now_provider = now_provider or (lambda: datetime.now(timezone.utc))
        self._platform_provider = platform_provider
        self._logger = logging.getLogger("osyn.hardware.discovery")

    def discover(self, enabled: bool = True) -> HardwareInventory:
        devices: list[SerialDevice] = []
        issues: list[HardwareDiscoveryIssue] = []
        try:
            timestamp = _utc_timestamp(self._now_provider())
        except Exception as exc:
            issues.append(self._issue("clock", exc))
            timestamp = _utc_timestamp(datetime.now(timezone.utc))
        try:
            current_platform = self._platform_provider()
        except Exception as exc:
            issues.append(self._issue("platform", exc))
            current_platform = "unknown"

        if not enabled:
            self._logger.info("Decouverte materielle desactivee")
            return HardwareInventory(
                discovered_at=timestamp,
                platform=current_platform,
                discovery_enabled=False,
                errors=tuple(issues),
                metadata={"backend": "pyserial", "passive": True},
            )

        try:
            iterator = iter(self._port_provider())
            while True:
                try:
                    port = next(iterator)
                except StopIteration:
                    break
                except Exception as exc:
                    issues.append(self._issue("pyserial", exc))
                    break

                try:
                    devices.append(_normalize_port(port))
                except Exception as exc:
                    issues.append(self._issue("pyserial.port", exc))
        except Exception as exc:
            issues.append(self._issue("pyserial", exc))

        if issues:
            for issue in issues:
                self._logger.warning(
                    "Erreur de decouverte %s (%s) : %s",
                    issue.backend,
                    issue.error_type,
                    issue.message,
                )
        self._logger.info(
            "Decouverte materielle terminee : %d port(s), %d erreur(s)",
            len(devices),
            len(issues),
        )
        return HardwareInventory(
            discovered_at=timestamp,
            platform=current_platform,
            discovery_enabled=True,
            serial_devices=tuple(devices),
            errors=tuple(issues),
            metadata={"backend": "pyserial", "passive": True},
        )

    @staticmethod
    def _issue(backend: str, error: Exception) -> HardwareDiscoveryIssue:
        return HardwareDiscoveryIssue(
            backend=backend,
            error_type=type(error).__name__,
            message=str(error),
        )
