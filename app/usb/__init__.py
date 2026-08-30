"""Passive USB inventory and explicit capability-specific controls.

Public classes are resolved lazily so the shared device model may consume the
USB data classes without creating an import cycle.
"""

from typing import Any


__all__ = ["USBActionController", "USBDiscovery", "USBService"]


def __getattr__(name: str) -> Any:
    if name == "USBActionController":
        from app.usb.controller import USBActionController

        return USBActionController
    if name == "USBDiscovery":
        from app.usb.discovery import USBDiscovery

        return USBDiscovery
    if name == "USBService":
        from app.usb.service import USBService

        return USBService
    raise AttributeError(name)
