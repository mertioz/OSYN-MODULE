from __future__ import annotations

from typing import Any

from app.devices.models import DeviceCapability
from app.devices.registry import SharedDeviceRegistry
from app.wireless.models import SignalAction, WirelessBackend


DEFAULT_BACKENDS = (
    WirelessBackend(
        "proxmark-lf",
        "Proxmark3 LF",
        "RFID basse fréquence",
        frozenset({DeviceCapability.RFID_LF}),
        frozenset({SignalAction.LISTEN, SignalAction.CAPTURE, SignalAction.ANALYZE, SignalAction.SAVE}),
        "Lecture et analyse via un backend Proxmark validé.",
    ),
    WirelessBackend(
        "proxmark-hf",
        "Proxmark3 HF / NFC",
        "13,56 MHz RFID/NFC",
        frozenset({DeviceCapability.RFID_HF}),
        frozenset({SignalAction.LISTEN, SignalAction.CAPTURE, SignalAction.ANALYZE, SignalAction.SAVE}),
        "Les actions d'émulation ou d'écriture resteront propres au protocole et au matériel.",
    ),
    WirelessBackend(
        "cc1101-433",
        "CC1101 · 433 MHz",
        "Sub-GHz",
        frozenset({DeviceCapability.SUBGHZ_433}),
        frozenset({SignalAction.LISTEN, SignalAction.CAPTURE, SignalAction.ANALYZE, SignalAction.SAVE}),
        "Réception planifiée; aucune transmission arbitraire n'est exposée.",
    ),
    WirelessBackend(
        "cc1101-868",
        "CC1101 · 868/915 MHz",
        "Sub-GHz",
        frozenset({DeviceCapability.SUBGHZ_868_915}),
        frozenset({SignalAction.LISTEN, SignalAction.CAPTURE, SignalAction.ANALYZE, SignalAction.SAVE}),
        "Disponibilité selon module, région et backend explicitement pris en charge.",
    ),
    WirelessBackend(
        "infrared",
        "Infrarouge",
        "IR",
        frozenset({DeviceCapability.INFRARED}),
        frozenset({SignalAction.LISTEN, SignalAction.CAPTURE, SignalAction.ANALYZE, SignalAction.SAVE}),
        "Capture et actions futures limitées aux équipements possédés ou autorisés.",
    ),
)


class WirelessService:
    """Maps shared device capabilities to safe signal backends."""

    def __init__(
        self,
        devices: SharedDeviceRegistry,
        *,
        backends: tuple[WirelessBackend, ...] = DEFAULT_BACKENDS,
    ) -> None:
        self.devices = devices
        self.backends = backends

    def snapshot(self) -> dict[str, Any]:
        records = self.devices.list()
        rows = []
        for backend in self.backends:
            matching = tuple(
                device
                for device in records
                if backend.required_capabilities <= device.capabilities
            )
            rows.append(
                {
                    "id": backend.identifier,
                    "name": backend.name,
                    "family": backend.family,
                    "description": backend.description,
                    "available": bool(matching),
                    "state": "AVAILABLE" if matching else "UNAVAILABLE",
                    "device_ids": [device.identifier for device in matching],
                    "actions": [
                        action.value for action in backend.supported_actions
                    ] if matching else [],
                    "missing_capabilities": sorted(
                        value.value for value in backend.required_capabilities
                    ) if not matching else [],
                }
            )
        return {
            "status": "AVAILABLE" if any(row["available"] for row in rows) else "UNAVAILABLE",
            "backends": rows,
            "captures": [],
            "sessions": [],
            "safety": {
                "explicit_transmit_only": True,
                "protected_access_bypass": False,
                "rolling_code_bypass": False,
                "authorization_required": True,
            },
        }
