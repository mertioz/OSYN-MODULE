"""Shared connected-device domain used by every OSYN surface."""

from app.devices.models import (
    DeviceAction,
    DeviceCapability,
    DeviceDelta,
    DeviceRecord,
    DeviceState,
)
from app.devices.registry import SharedDeviceRegistry

__all__ = [
    "DeviceAction",
    "DeviceCapability",
    "DeviceDelta",
    "DeviceRecord",
    "DeviceState",
    "SharedDeviceRegistry",
]
