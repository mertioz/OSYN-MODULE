from __future__ import annotations

from dataclasses import dataclass
from collections.abc import Mapping
from typing import Protocol

from app.hardware.inventory import SerialDevice
from app.hardware.matching import DeviceMatcher
from app.usb.models import USBDevice


SERIAL = "SERIAL"
STORAGE = "STORAGE"
HID = "HID"
KNOWN_DEVICE = "KNOWN DEVICE"
PICO_CANDIDATE = "PICO CANDIDATE"
MICROPYTHON_CANDIDATE = "MICROPYTHON CANDIDATE"
PROXMARK_CANDIDATE = "PROXMARK CANDIDATE"
UNSUPPORTED_CONTROL = "UNSUPPORTED CONTROL"


@dataclass(frozen=True, slots=True)
class HandlerSupport:
    capabilities: tuple[str, ...]
    control_supported: bool


class USBDeviceHandler(Protocol):
    identifier: str

    def inspect(self, device: USBDevice) -> HandlerSupport | None: ...


class SerialUSBHandler:
    identifier = "generic-usb-serial"

    def inspect(self, device: USBDevice) -> HandlerSupport | None:
        serial_drivers = {"cdc_acm", "usbserial", "ftdi_sio", "cp210x", "ch341", "pl2303"}
        serial_class = any(item.class_code in {0x02, 0x0A} for item in device.interfaces)
        serial_driver = any(item.driver in serial_drivers for item in device.interfaces)
        if not device.serial_ports and not serial_class and not serial_driver:
            return None
        return HandlerSupport((SERIAL,), bool(device.serial_ports))


class StorageUSBHandler:
    identifier = "mounted-mass-storage"

    def inspect(self, device: USBDevice) -> HandlerSupport | None:
        storage_class = any(item.class_code == 0x08 for item in device.interfaces)
        if not storage_class and not device.block_devices:
            return None
        return HandlerSupport((STORAGE,), bool(device.mount_points))


class HIDUSBHandler:
    identifier = "hid-descriptor"

    def inspect(self, device: USBDevice) -> HandlerSupport | None:
        if not any(item.class_code == 0x03 for item in device.interfaces):
            return None
        return HandlerSupport((HID,), False)


class MicroPythonUSBHandler:
    identifier = "micropython-cdc-candidate"

    def inspect(self, device: USBDevice) -> HandlerSupport | None:
        manufacturer = (device.manufacturer or "").strip().casefold()
        cdc = any(
            item.class_code in {0x02, 0x0A}
            and item.driver in {None, "cdc_acm"}
            for item in device.interfaces
        )
        if "micropython" not in manufacturer or not cdc or not device.serial_ports:
            return None
        return HandlerSupport(
            (KNOWN_DEVICE, MICROPYTHON_CANDIDATE),
            False,
        )


class ProfileUSBHandler:
    identifier = "configured-device-profiles"

    def __init__(self, profiles: Mapping[str, DeviceMatcher]) -> None:
        self._profiles = dict(profiles)

    def inspect(self, device: USBDevice) -> HandlerSupport | None:
        candidate = SerialDevice(
            device=device.serial_ports[0] if device.serial_ports else None,
            description=device.display_name,
            vid=device.vendor_id,
            pid=device.product_id,
            serial_number=device.serial_number,
            manufacturer=device.manufacturer,
            product=device.product,
            location=device.sysfs_name,
        )
        matched = tuple(
            name.casefold()
            for name, matcher in self._profiles.items()
            if matcher.matches(candidate)
        )
        if not matched:
            return None
        capabilities = [KNOWN_DEVICE]
        if "pico" in matched:
            capabilities.append(PICO_CANDIDATE)
        if "proxmark" in matched:
            capabilities.append(PROXMARK_CANDIDATE)
        return HandlerSupport(tuple(capabilities), False)


class USBHandlerRegistry:
    """Extensible matcher boundary for capability-specific USB support."""

    def __init__(self, handlers: tuple[USBDeviceHandler, ...] | None = None) -> None:
        self._handlers: list[USBDeviceHandler] = list(
            handlers
            or (
                SerialUSBHandler(),
                StorageUSBHandler(),
                HIDUSBHandler(),
                MicroPythonUSBHandler(),
            )
        )

    def register(self, handler: USBDeviceHandler) -> None:
        if any(item.identifier == handler.identifier for item in self._handlers):
            raise ValueError(f"handler USB déjà enregistré : {handler.identifier}")
        self._handlers.append(handler)

    def describe(self, device: USBDevice) -> USBDevice:
        capabilities: list[str] = []
        handlers: list[str] = []
        control_supported = False
        for handler in self._handlers:
            try:
                support = handler.inspect(device)
            except Exception:
                continue
            if support is None:
                continue
            handlers.append(handler.identifier)
            capabilities.extend(support.capabilities)
            control_supported = control_supported or support.control_supported
        if not control_supported:
            capabilities.append(UNSUPPORTED_CONTROL)
        return device.with_support(
            tuple(dict.fromkeys(capabilities)),
            tuple(dict.fromkeys(handlers)),
        )
