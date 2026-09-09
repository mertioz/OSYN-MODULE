from __future__ import annotations

import threading
from collections import deque
from collections.abc import Iterable, Mapping
from typing import Any

from app.devices.models import DeviceCapability, DeviceDelta, DeviceRecord, DeviceState
from app.usb.models import USBDevice


MAX_DISCONNECTED_DEVICES = 32


def stable_usb_identity(device: USBDevice) -> str:
    """Prefer serial/physical topology so tty and bus numbers may change safely."""

    prefix = f"usb:{device.vendor_id:04x}:{device.product_id:04x}"
    if device.serial_number and device.serial_number.strip():
        return f"{prefix}:serial:{device.serial_number.strip().casefold()}"
    physical_path = device.sysfs_name.strip() or device.sysfs_path.strip()
    if physical_path:
        return f"{prefix}:path:{physical_path.casefold()}"
    return f"{prefix}:source:{device.identifier.casefold()}"


def device_from_usb(device: USBDevice) -> DeviceRecord:
    legacy = set(device.capabilities)
    capabilities = {DeviceCapability.DETAILS}
    if "SERIAL" in legacy and device.serial_ports:
        capabilities.add(DeviceCapability.SERIAL_CONSOLE)
    if "STORAGE" in legacy and device.mount_points:
        capabilities.add(DeviceCapability.LOCAL_FILESYSTEM)
    if "PICO CANDIDATE" in legacy or "MICROPYTHON CANDIDATE" in legacy:
        capabilities.update(
            {
                DeviceCapability.MICROCONTROL_CANDIDATE,
                DeviceCapability.RECONNECT,
            }
        )
    if "PROXMARK CANDIDATE" in legacy:
        capabilities.add(DeviceCapability.PROXMARK_CANDIDATE)
    state = (
        DeviceState.CANDIDATE
        if capabilities & {
            DeviceCapability.MICROCONTROL_CANDIDATE,
            DeviceCapability.PROXMARK_CANDIDATE,
        }
        else DeviceState.CONNECTED
    )
    return DeviceRecord(
        identifier=stable_usb_identity(device),
        name=device.display_name,
        connection="USB",
        state=state,
        manufacturer=device.manufacturer,
        product=device.product,
        serial_number=device.serial_number,
        capabilities=frozenset(capabilities),
        endpoints={
            "serial": device.serial_ports,
            "block": device.block_devices,
            "mount": device.mount_points,
        },
        metadata={
            **device.to_dict(),
            "source_id": device.identifier,
            "stable_id": stable_usb_identity(device),
        },
    )


class SharedDeviceRegistry:
    """Single owner for device identity and lifecycle across all UI sections."""

    def __init__(self, *, disconnected_capacity: int = MAX_DISCONNECTED_DEVICES) -> None:
        if disconnected_capacity < 1:
            raise ValueError("disconnected_capacity doit être positif")
        self._capacity = disconnected_capacity
        self._devices: dict[str, DeviceRecord] = {}
        self._disconnected_order: deque[str] = deque()
        self._revision = 0
        self._lock = threading.RLock()

    @property
    def revision(self) -> int:
        with self._lock:
            return self._revision

    def replace_usb(self, devices: Iterable[USBDevice]) -> DeviceDelta:
        incoming = {record.identifier: record for record in map(device_from_usb, devices)}
        with self._lock:
            previous_connected = {
                key: value
                for key, value in self._devices.items()
                if value.connection == "USB" and value.connected
            }
            added: list[DeviceRecord] = []
            removed: list[DeviceRecord] = []
            changed: list[DeviceRecord] = []
            for identifier, record in incoming.items():
                previous = self._devices.get(identifier)
                if previous is not None:
                    record = self._preserve_validated_state(previous, record)
                self._devices[identifier] = record
                if previous is None or not previous.connected:
                    added.append(record)
                elif previous != record:
                    changed.append(record)
            for identifier, previous in previous_connected.items():
                if identifier in incoming:
                    continue
                disconnected = previous.with_state(DeviceState.DISCONNECTED)
                self._devices[identifier] = disconnected
                removed.append(disconnected)
                self._disconnected_order.append(identifier)
            self._trim_disconnected()
            if added or removed or changed:
                self._revision += 1
            return DeviceDelta(
                self._revision,
                tuple(added),
                tuple(removed),
                tuple(changed),
            )

    def enhance(
        self,
        identifier: str,
        *,
        capabilities: Iterable[DeviceCapability],
        state: DeviceState = DeviceState.READY,
        metadata: Mapping[str, Any] | None = None,
    ) -> DeviceRecord:
        with self._lock:
            record = self._require(identifier)
            if not record.connected:
                raise LookupError("appareil déconnecté")
            updated = record.with_capabilities(
                set(record.capabilities) | set(capabilities),
                state=state,
                metadata=metadata,
            )
            self._devices[identifier] = updated
            if updated != record:
                self._revision += 1
            return updated

    def get(self, identifier: str, *, require_connected: bool = False) -> DeviceRecord | None:
        with self._lock:
            record = self._devices.get(identifier)
            if record is None or (require_connected and not record.connected):
                return None
            return record

    def list(self, *, include_disconnected: bool = False) -> tuple[DeviceRecord, ...]:
        with self._lock:
            values = tuple(self._devices.values())
        return tuple(
            sorted(
                (value for value in values if include_disconnected or value.connected),
                key=lambda value: (not value.connected, value.name.casefold(), value.identifier),
            )
        )

    def snapshot(self, *, include_disconnected: bool = False) -> dict[str, Any]:
        devices = self.list(include_disconnected=include_disconnected)
        with self._lock:
            revision = self._revision
        return {
            "revision": revision,
            "devices": [device.to_dict() for device in devices],
            "connected": sum(device.connected for device in devices),
        }

    def _require(self, identifier: str) -> DeviceRecord:
        record = self._devices.get(identifier)
        if record is None:
            raise LookupError("appareil introuvable")
        return record

    def revoke(self, identifier: str, capabilities: Iterable[DeviceCapability], *, metadata=None) -> None:
        """Invalidate previously validated capabilities after a lost handshake."""
        with self._lock:
            record = self._devices.get(identifier)
            if record is None:
                return
            updated = record.with_capabilities(set(record.capabilities) - set(capabilities),
                state=DeviceState.CANDIDATE if record.connected else DeviceState.DISCONNECTED,
                metadata=metadata)
            if updated != record:
                self._devices[identifier] = updated
                self._revision += 1

    @staticmethod
    def _preserve_validated_state(
        previous: DeviceRecord, current: DeviceRecord
    ) -> DeviceRecord:
        if previous.state is not DeviceState.READY:
            return current
        dynamic = {
            DeviceCapability.REMOTE_FILESYSTEM,
            DeviceCapability.MICROCONTROL,
            DeviceCapability.OSYN_CONTROLLER,
            DeviceCapability.STATUS_LED,
            DeviceCapability.BUZZER,
            DeviceCapability.FILE_TRANSFER,
            DeviceCapability.PYTHON_TRANSFER,
            DeviceCapability.RUN_PYTHON,
        }
        return current.with_capabilities(
            set(current.capabilities) | (set(previous.capabilities) & dynamic),
            state=DeviceState.READY,
            metadata={**dict(previous.metadata), **dict(current.metadata)},
        )

    def _trim_disconnected(self) -> None:
        while len(self._disconnected_order) > self._capacity:
            identifier = self._disconnected_order.popleft()
            record = self._devices.get(identifier)
            if record is not None and not record.connected:
                self._devices.pop(identifier, None)
