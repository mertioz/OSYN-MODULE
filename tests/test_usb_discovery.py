import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from app.ui.usb_viewmodels import build_usb_center_view
from app.usb.discovery import USBDiscovery, _nodes_for_device
from app.usb.handlers import (
    HID,
    SERIAL,
    STORAGE,
    UNSUPPORTED_CONTROL,
    KNOWN_DEVICE,
    MICROPYTHON_CANDIDATE,
    ProfileUSBHandler,
    USBHandlerRegistry,
)
from app.hardware.matching import DeviceMatcher
from app.usb.models import USBDevice, USBInterface, USBInventory
from app.usb.service import USBService
from app.usb.serial_session import USBSerialSession


def write(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value, encoding="utf-8")


class USBDiscoveryTests(unittest.TestCase):
    def test_child_tty_is_not_attributed_to_parent_usb_hub(self):
        parent = Path(self.temporary.name) / "physical" / "1-1"
        child = parent / "1-1.3"
        tty_path = child / "1-1.3:1.0" / "tty" / "ttyACM0"
        nodes = ((tty_path, "/dev/ttyACM0"),)

        self.assertEqual(_nodes_for_device(nodes, parent), ())
        self.assertEqual(
            _nodes_for_device(nodes, child),
            ("/dev/ttyACM0",),
        )

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        base = Path(self.temporary.name)
        self.usb = base / "usb"
        self.tty = base / "tty"
        self.block = base / "block"
        self.dev = base / "dev"
        self.mountinfo = base / "mountinfo"
        for path in (self.usb, self.tty, self.block, self.dev):
            path.mkdir()
        self.mountinfo.write_text("", encoding="utf-8")

    def discovery(self) -> USBDiscovery:
        return USBDiscovery(
            usb_root=self.usb,
            tty_root=self.tty,
            block_root=self.block,
            dev_root=self.dev,
            mountinfo_path=self.mountinfo,
        )

    def add_device(
        self,
        name: str,
        *,
        serial: str,
        product: str = "OSYN Serial",
        interface_class: str = "02",
    ) -> Path:
        device = self.usb / name
        device.mkdir()
        values = {
            "idVendor": "2e8a",
            "idProduct": "000a",
            "busnum": "1",
            "devnum": str(len(tuple(self.usb.iterdir()))),
            "manufacturer": "Raspberry Pi",
            "product": product,
            "serial": serial,
            "bDeviceClass": "00",
            "bDeviceSubClass": "00",
            "bDeviceProtocol": "00",
            "speed": "480",
        }
        for key, value in values.items():
            write(device / key, value)
        interface = device / "interfaces" / "1.0"
        interface.mkdir(parents=True)
        write(interface / "bInterfaceNumber", "00")
        write(interface / "bInterfaceClass", interface_class)
        write(interface / "bInterfaceSubClass", "02")
        write(interface / "bInterfaceProtocol", "01")
        write(interface / "uevent", "DRIVER=cdc_acm\n")
        tty_index = len(tuple(self.usb.glob("*/interfaces/1.0"))) - 1
        (interface / "tty" / f"ttyACM{tty_index}").mkdir(parents=True)
        return device

    def test_missing_sysfs_is_clean_zero_device_state(self):
        inventory = USBDiscovery(usb_root=self.usb / "missing").discover()

        self.assertFalse(inventory.available)
        self.assertEqual(inventory.devices, ())
        self.assertEqual(inventory.status, "UNAVAILABLE")

    def test_reads_identity_class_driver_and_serial_mapping(self):
        self.add_device("1-1", serial="PICO-A")

        inventory = self.discovery().discover()
        device = USBHandlerRegistry().describe(inventory.devices[0])

        self.assertEqual((device.vendor_id, device.product_id), (0x2E8A, 0x000A))
        self.assertEqual(device.serial_number, "PICO-A")
        self.assertEqual(device.interfaces[0].class_code, 0x02)
        self.assertEqual(device.interfaces[0].driver, "cdc_acm")
        self.assertTrue(device.serial_ports[0].endswith("ttyACM0"))
        self.assertIn(SERIAL, device.capabilities)
        self.assertNotIn(UNSUPPORTED_CONTROL, device.capabilities)

    def test_duplicate_vid_pid_devices_keep_distinct_bus_serial_identity(self):
        self.add_device("1-1", serial="PICO-A")
        self.add_device("1-2", serial="PICO-B")

        devices = self.discovery().discover().devices

        self.assertEqual(len(devices), 2)
        self.assertEqual({item.vendor_id for item in devices}, {0x2E8A})
        self.assertEqual({item.serial_number for item in devices}, {"PICO-A", "PICO-B"})
        self.assertEqual(len({item.identifier for item in devices}), 2)

    def test_permission_denied_becomes_inventory_error(self):
        with patch("app.usb.discovery.Path.iterdir", side_effect=PermissionError("denied")):
            inventory = self.discovery().discover()

        self.assertEqual(inventory.devices, ())
        self.assertEqual(inventory.status, "ERROR")
        self.assertEqual(inventory.errors[0].error_type, "PermissionError")


class USBHandlerTests(unittest.TestCase):
    def test_micropython_cdc_is_a_candidate_without_claiming_osyn_ready(self):
        device = USBHandlerRegistry().describe(
            self.device(
                manufacturer="MicroPython",
                product="Board in FS mode",
                serial_ports=("/dev/ttyACM7",),
                interfaces=(
                    USBInterface("1-1:1.0", 0, 0x02, 0x02, 0, "cdc_acm"),
                    USBInterface("1-1:1.1", 1, 0x0A, 0, 0, "cdc_acm"),
                ),
            )
        )

        self.assertIn(MICROPYTHON_CANDIDATE, device.capabilities)
        self.assertIn(KNOWN_DEVICE, device.capabilities)
        self.assertNotIn("OSYN CONTROLLER", device.capabilities)

    def device(self, **changes) -> USBDevice:
        values = {
            "identifier": "usb:001:002:test",
            "sysfs_name": "1-1",
            "sysfs_path": "/sys/devices/1-1",
            "bus_number": 1,
            "device_number": 2,
            "vendor_id": 0x1234,
            "product_id": 0x5678,
        }
        values.update(changes)
        return USBDevice(**values)

    def test_mass_storage_hid_and_unsupported_capabilities_are_explicit(self):
        registry = USBHandlerRegistry()
        storage = registry.describe(
            self.device(
                interfaces=(USBInterface("1-1:1.0", 0, 0x08, 0x06, 0x50, "usb-storage"),),
                block_devices=("/dev/sda",),
                mount_points=("/media/osyn/USB",),
            )
        )
        hid = registry.describe(
            self.device(
                interfaces=(USBInterface("1-1:1.0", 0, 0x03, 0x01, 0x01, "usbhid"),),
            )
        )
        unknown = registry.describe(self.device())

        self.assertIn(STORAGE, storage.capabilities)
        self.assertNotIn(UNSUPPORTED_CONTROL, storage.capabilities)
        self.assertEqual(hid.capabilities, (HID, UNSUPPORTED_CONTROL))
        self.assertEqual(unknown.capabilities, (UNSUPPORTED_CONTROL,))

    def test_configured_profile_marks_known_candidate_without_claiming_control(self):
        registry = USBHandlerRegistry()
        registry.register(
            ProfileUSBHandler({"pico": DeviceMatcher(vid=0x1234, pid=0x5678)})
        )

        known = registry.describe(self.device())

        self.assertIn(KNOWN_DEVICE, known.capabilities)
        self.assertIn(UNSUPPORTED_CONTROL, known.capabilities)

    def test_hotplug_and_unplug_deltas_are_reported(self):
        device = self.device(serial_number="ABC")
        inventories = [
            USBInventory(True, "one", ()),
            USBInventory(True, "two", (device,)),
            USBInventory(True, "three", ()),
        ]
        discovery = Mock()
        discovery.discover.side_effect = inventories
        service = USBService(Mock(), discovery=discovery)

        initial = service.snapshot()
        added = service.snapshot()
        removed = service.snapshot()

        self.assertEqual(initial["devices"], [])
        self.assertEqual(added["hotplug"]["added"], [device.identifier])
        self.assertEqual(removed["hotplug"]["removed"], [device.identifier])

    def test_unexpected_discovery_failure_is_normalized(self):
        discovery = Mock()
        discovery.discover.side_effect = OSError("sysfs disappeared")

        snapshot = USBService(Mock(), discovery=discovery).snapshot()

        self.assertEqual(snapshot["status"], "ERROR")
        self.assertEqual(snapshot["devices"], [])
        self.assertIn("sysfs disappeared", snapshot["errors"][0]["message"])

    def test_usb_details_view_preserves_descriptors_and_capabilities(self):
        device = USBHandlerRegistry().describe(
            self.device(
                product="Adapter",
                serial_number="SERIAL-1",
                serial_ports=("/dev/ttyACM0",),
            )
        )
        view = build_usb_center_view(
            {
                "available": True,
                "status": "AVAILABLE",
                "devices": [device.to_dict()],
                "serial": {},
            }
        )

        self.assertEqual(view.devices[0].serial_number, "SERIAL-1")
        self.assertIn(SERIAL, view.devices[0].capabilities)
        self.assertEqual(view.devices[0].serial_ports, ("/dev/ttyACM0",))

    def test_passive_discovery_never_constructs_or_opens_serial_transport(self):
        device = self.device(serial_ports=("/dev/ttyACM0",))
        discovery = Mock()
        discovery.discover.return_value = USBInventory(True, "now", (device,))
        transport_factory = Mock()
        service = USBService(
            Mock(),
            discovery=discovery,
            serial_session=USBSerialSession(transport_factory),
        )

        snapshot = service.snapshot()

        self.assertIn(SERIAL, snapshot["devices"][0]["capabilities"])
        transport_factory.assert_not_called()


if __name__ == "__main__":
    unittest.main()
