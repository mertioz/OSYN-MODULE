import json
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import Mock

from app.hardware.discovery import SerialDiscovery


FIXED_TIME = datetime(2026, 8, 28, 12, 30, tzinfo=timezone.utc)


def make_port(**overrides):
    values = {
        "device": "COM7",
        "name": "COM7",
        "description": "USB Serial Device",
        "hwid": "USB VID:PID=1234:5678",
        "vid": 0x1234,
        "pid": 0x5678,
        "serial_number": "SERIAL-1",
        "manufacturer": "OSYN Test",
        "product": "Virtual CDC",
        "location": "1-2",
        "interface": "CDC Data",
    }
    values.update(overrides)
    return SimpleNamespace(**values)


class SerialDiscoveryTests(unittest.TestCase):
    def discovery(self, provider):
        return SerialDiscovery(
            port_provider=provider,
            now_provider=lambda: FIXED_TIME,
            platform_provider=lambda: "TestOS-armv7l",
        )

    def test_zero_ports_returns_complete_empty_inventory(self):
        inventory = self.discovery(lambda: []).discover()

        self.assertEqual(inventory.status, "COMPLETE")
        self.assertEqual(inventory.serial_devices, ())
        self.assertEqual(inventory.errors, ())
        self.assertEqual(inventory.discovered_at, "2026-08-28T12:30:00Z")

    def test_normalizes_all_available_port_metadata(self):
        inventory = self.discovery(lambda: [make_port()]).discover()

        device = inventory.serial_devices[0]

        self.assertEqual(device.device, "COM7")
        self.assertEqual(device.vid, 0x1234)
        self.assertEqual(device.pid, 0x5678)
        self.assertEqual(device.serial_number, "SERIAL-1")
        self.assertEqual(device.interface, "CDC Data")

    def test_accepts_all_optional_metadata_as_none(self):
        port = make_port(
            name=None,
            description=None,
            hwid=None,
            vid=None,
            pid=None,
            serial_number=None,
            manufacturer=None,
            product=None,
            location=None,
            interface=None,
        )

        device = self.discovery(lambda: [port]).discover().serial_devices[0]

        self.assertIsNone(device.description)
        self.assertIsNone(device.vid)
        self.assertIsNone(device.manufacturer)

    def test_sorts_multiple_ports_deterministically(self):
        ports = [
            make_port(device="/dev/ttyUSB9", name="ttyUSB9"),
            make_port(device="/dev/ttyACM0", name="ttyACM0"),
            make_port(device="COM2", name="COM2"),
        ]

        inventory = self.discovery(lambda: ports).discover()

        self.assertEqual(
            [device.device for device in inventory.serial_devices],
            ["/dev/ttyACM0", "/dev/ttyUSB9", "COM2"],
        )

    def test_backend_exception_is_non_fatal(self):
        def failing_provider():
            raise OSError("backend indisponible")

        inventory = self.discovery(failing_provider).discover()

        self.assertEqual(inventory.status, "ERROR")
        self.assertEqual(inventory.serial_devices, ())
        self.assertEqual(inventory.errors[0].error_type, "OSError")
        self.assertIn("backend indisponible", inventory.errors[0].message)

    def test_iterator_error_keeps_devices_already_discovered(self):
        def unstable_ports():
            yield make_port(device="COM1")
            raise OSError("enumeration interrompue")

        inventory = self.discovery(unstable_ports).discover()

        self.assertEqual(inventory.status, "PARTIAL")
        self.assertEqual(len(inventory.serial_devices), 1)
        self.assertEqual(len(inventory.errors), 1)

    def test_disabled_discovery_does_not_call_backend(self):
        provider = Mock(side_effect=AssertionError("ne doit pas etre appele"))

        inventory = self.discovery(provider).discover(enabled=False)

        self.assertEqual(inventory.status, "DISABLED")
        provider.assert_not_called()

    def test_discovery_never_opens_a_port(self):
        port = make_port()
        port.open = Mock()

        self.discovery(lambda: [port]).discover()

        port.open.assert_not_called()

    def test_inventory_is_json_serializable(self):
        inventory = self.discovery(lambda: [make_port()]).discover()

        serialized = json.dumps(inventory.to_dict())
        restored = json.loads(serialized)

        self.assertEqual(restored["serial_port_count"], 1)
        self.assertEqual(restored["platform"], "TestOS-armv7l")
        self.assertTrue(restored["metadata"]["passive"])

    def test_discovery_logs_useful_completion_event(self):
        with self.assertLogs("osyn.hardware.discovery", level="INFO") as captured:
            self.discovery(lambda: [make_port()]).discover()

        self.assertTrue(
            any("1 port(s), 0 erreur(s)" in line for line in captured.output)
        )

    def test_platform_metadata_failure_is_non_fatal(self):
        discovery = SerialDiscovery(
            port_provider=lambda: [],
            now_provider=lambda: FIXED_TIME,
            platform_provider=Mock(side_effect=OSError("plateforme inconnue")),
        )

        inventory = discovery.discover()

        self.assertEqual(inventory.platform, "unknown")
        self.assertEqual(inventory.errors[0].backend, "platform")


if __name__ == "__main__":
    unittest.main()
