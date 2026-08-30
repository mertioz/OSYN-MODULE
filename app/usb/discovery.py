from __future__ import annotations

import os
from collections.abc import Iterable
from datetime import datetime, timezone
from pathlib import Path

from app.usb.models import USBDevice, USBDiscoveryIssue, USBInterface, USBInventory


DEFAULT_USB_ROOT = Path("/sys/bus/usb/devices")
DEFAULT_TTY_ROOT = Path("/sys/class/tty")
DEFAULT_BLOCK_ROOT = Path("/sys/class/block")
DEFAULT_DEV_ROOT = Path("/dev")
DEFAULT_MOUNTINFO = Path("/proc/self/mountinfo")
MAX_USB_DEVICES = 64
MAX_CLASS_ENTRIES = 512
MAX_ATTRIBUTE_CHARS = 512


class USBDiscovery:
    """Enumerate current Linux USB state without opening a device node."""

    def __init__(
        self,
        *,
        usb_root: str | Path = DEFAULT_USB_ROOT,
        tty_root: str | Path = DEFAULT_TTY_ROOT,
        block_root: str | Path = DEFAULT_BLOCK_ROOT,
        dev_root: str | Path = DEFAULT_DEV_ROOT,
        mountinfo_path: str | Path = DEFAULT_MOUNTINFO,
    ) -> None:
        self.usb_root = Path(usb_root)
        self.tty_root = Path(tty_root)
        self.block_root = Path(block_root)
        self.dev_root = Path(dev_root)
        self.mountinfo_path = Path(mountinfo_path)

    def discover(self) -> USBInventory:
        timestamp = datetime.now(timezone.utc).isoformat(timespec="seconds").replace(
            "+00:00", "Z"
        )
        if not self.usb_root.is_dir():
            return USBInventory(
                available=False,
                discovered_at=timestamp,
                metadata={"backend": "linux-sysfs", "passive": True},
            )
        issues: list[USBDiscoveryIssue] = []
        devices: list[USBDevice] = []
        try:
            candidates = sorted(self.usb_root.iterdir(), key=lambda item: item.name)
        except OSError as exc:
            return USBInventory(
                available=True,
                discovered_at=timestamp,
                errors=(self._issue("sysfs.usb", exc),),
                metadata={"backend": "linux-sysfs", "passive": True},
            )
        mounts = _read_mounts(self.mountinfo_path)
        tty_nodes = _class_nodes(self.tty_root, self.dev_root)
        block_nodes = _class_nodes(self.block_root, self.dev_root)
        for candidate in candidates:
            if len(devices) >= MAX_USB_DEVICES:
                issues.append(
                    USBDiscoveryIssue(
                        "sysfs.usb",
                        f"inventaire limité à {MAX_USB_DEVICES} périphériques",
                        "InventoryLimit",
                    )
                )
                break
            if candidate.name.startswith("usb") or ":" in candidate.name:
                continue
            if not (candidate / "idVendor").is_file() or not (candidate / "idProduct").is_file():
                continue
            try:
                devices.append(self._device(candidate, mounts, tty_nodes, block_nodes))
            except Exception as exc:
                issues.append(self._issue(candidate.name, exc))
        return USBInventory(
            available=True,
            discovered_at=timestamp,
            devices=tuple(devices),
            errors=tuple(issues),
            metadata={
                "backend": "linux-sysfs",
                "passive": True,
                "recursive": False,
                "limit": MAX_USB_DEVICES,
            },
        )

    def _device(
        self,
        path: Path,
        mounts: dict[str, tuple[str, ...]],
        tty_nodes: tuple[tuple[Path, str], ...],
        block_nodes: tuple[tuple[Path, str], ...],
    ) -> USBDevice:
        resolved = path.resolve(strict=True)
        vendor_id = _read_hex(path / "idVendor", required=True)
        product_id = _read_hex(path / "idProduct", required=True)
        assert vendor_id is not None and product_id is not None
        interfaces = self._interfaces(path)
        serial_ports = tuple(
            dict.fromkeys(
                (*_nodes_for_device(tty_nodes, resolved), *self._interface_tty_nodes(path))
            )
        )
        block_devices = _nodes_for_device(block_nodes, resolved)
        mount_points = tuple(
            dict.fromkeys(
                point
                for node in block_devices
                for source, points in mounts.items()
                if _mount_source_matches(source, node)
                for point in points
            )
        )
        device_nodes = tuple(dict.fromkeys((*serial_ports, *block_devices)))
        identifier = _device_identifier(
            path.name,
            _read_int(path / "busnum"),
            _read_int(path / "devnum"),
            _read_text(path / "serial"),
        )
        return USBDevice(
            identifier=identifier,
            sysfs_name=path.name,
            sysfs_path=str(resolved),
            bus_number=_read_int(path / "busnum"),
            device_number=_read_int(path / "devnum"),
            vendor_id=vendor_id,
            product_id=product_id,
            manufacturer=_read_text(path / "manufacturer"),
            product=_read_text(path / "product"),
            serial_number=_read_text(path / "serial"),
            class_code=_read_hex(path / "bDeviceClass"),
            subclass_code=_read_hex(path / "bDeviceSubClass"),
            protocol_code=_read_hex(path / "bDeviceProtocol"),
            speed_mbps=_read_text(path / "speed"),
            interfaces=interfaces,
            device_nodes=device_nodes,
            serial_ports=serial_ports,
            block_devices=block_devices,
            mount_points=mount_points,
        )

    def _interfaces(self, device_path: Path) -> tuple[USBInterface, ...]:
        candidates = self._interface_paths(device_path)
        interfaces = []
        for name, path in sorted(candidates.items()):
            driver_path = path / "driver"
            driver = None
            try:
                if driver_path.exists():
                    driver = driver_path.resolve().name
            except OSError:
                driver = None
            driver = driver or _uevent_value(path / "uevent", "DRIVER")
            interfaces.append(
                USBInterface(
                    name=name,
                    number=_read_hex(path / "bInterfaceNumber"),
                    class_code=_read_hex(path / "bInterfaceClass"),
                    subclass_code=_read_hex(path / "bInterfaceSubClass"),
                    protocol_code=_read_hex(path / "bInterfaceProtocol"),
                    driver=driver,
                )
            )
        return tuple(interfaces)

    def _interface_tty_nodes(self, device_path: Path) -> tuple[str, ...]:
        nodes = []
        try:
            for interface in self._interface_paths(device_path).values():
                tty_root = interface / "tty"
                if not tty_root.is_dir():
                    continue
                for entry in sorted(tty_root.iterdir(), key=lambda item: item.name):
                    nodes.append(str(self.dev_root / entry.name))
        except OSError:
            return tuple(nodes)
        return tuple(dict.fromkeys(nodes))

    def _interface_paths(self, device_path: Path) -> dict[str, Path]:
        candidates: dict[str, Path] = {}
        try:
            for item in self.usb_root.glob(f"{device_path.name}:*"):
                candidates[item.name] = item
        except OSError:
            pass
        for parent in (device_path, device_path / "interfaces"):
            try:
                for item in parent.iterdir():
                    if (item / "bInterfaceClass").is_file():
                        candidates[item.name] = item
            except OSError:
                continue
        return candidates

    @staticmethod
    def _issue(backend: str, error: Exception) -> USBDiscoveryIssue:
        return USBDiscoveryIssue(backend, str(error) or type(error).__name__, type(error).__name__)


def _class_nodes(class_root: Path, dev_root: Path) -> tuple[tuple[Path, str], ...]:
    if not class_root.is_dir():
        return ()
    nodes: list[tuple[Path, str]] = []
    try:
        entries: Iterable[Path] = sorted(class_root.iterdir(), key=lambda item: item.name)
    except OSError:
        return ()
    for index, entry in enumerate(entries):
        if index >= MAX_CLASS_ENTRIES:
            break
        try:
            resolved = entry.resolve(strict=True)
        except OSError:
            continue
        nodes.append((resolved, str(dev_root / entry.name)))
    return tuple(nodes)


def _nodes_for_device(
    nodes: tuple[tuple[Path, str], ...],
    device_path: Path,
) -> tuple[str, ...]:
    matched = []
    interface_prefix = f"{device_path.name}:"
    for resolved, node in nodes:
        try:
            relative = resolved.relative_to(device_path)
        except ValueError:
            continue
        if not relative.parts or not relative.parts[0].startswith(interface_prefix):
            continue
        matched.append(node)
    return tuple(matched)


def _read_mounts(path: Path) -> dict[str, tuple[str, ...]]:
    result: dict[str, list[str]] = {}
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return {}
    for line in lines[:4096]:
        before, separator, after = line.partition(" - ")
        if not separator:
            continue
        left = before.split()
        right = after.split()
        if len(left) < 5 or len(right) < 2:
            continue
        source = _unescape_mount(right[1])
        mount_point = _unescape_mount(left[4])
        if source.startswith("/dev/"):
            result.setdefault(source, []).append(mount_point)
    return {key: tuple(dict.fromkeys(values)) for key, values in result.items()}


def _read_text(path: Path) -> str | None:
    try:
        value = path.read_text(encoding="utf-8", errors="replace")[:MAX_ATTRIBUTE_CHARS].strip()
    except OSError:
        return None
    return value or None


def _uevent_value(path: Path, key: str) -> str | None:
    value = _read_text(path)
    if value is None:
        return None
    prefix = f"{key}="
    return next(
        (line[len(prefix):].strip() for line in value.splitlines() if line.startswith(prefix)),
        None,
    )


def _read_int(path: Path) -> int | None:
    value = _read_text(path)
    if value is None:
        return None
    try:
        return int(value, 10)
    except ValueError:
        return None


def _read_hex(path: Path, *, required: bool = False) -> int | None:
    value = _read_text(path)
    if value is None:
        if required:
            raise ValueError(f"attribut requis absent : {path.name}")
        return None
    try:
        parsed = int(value, 16)
    except ValueError as exc:
        if required:
            raise ValueError(f"attribut hexadécimal invalide : {path.name}") from exc
        return None
    return parsed if 0 <= parsed <= 0xFFFF else None


def _device_identifier(
    sysfs_name: str,
    bus_number: int | None,
    device_number: int | None,
    serial_number: str | None,
) -> str:
    identity = serial_number or sysfs_name
    return f"usb:{bus_number or 0:03d}:{device_number or 0:03d}:{identity}"


def _is_relative_to(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
        return True
    except ValueError:
        return False


def _unescape_mount(value: str) -> str:
    return (
        value.replace("\\040", " ")
        .replace("\\011", "\t")
        .replace("\\012", "\n")
        .replace("\\134", "\\")
    )


def _mount_source_matches(source: str, block_device: str) -> bool:
    if source == block_device:
        return True
    if not source.startswith(block_device):
        return False
    suffix = source[len(block_device):]
    return suffix.isdigit() or (suffix.startswith("p") and suffix[1:].isdigit())
