import unittest

from app.network.command import CommandResult
from app.network.models import (
    BluetoothPairingRequest,
    PairingMode,
    SecretText,
)
from app.network.bluez import (
    BlueZBackend,
    parse_bluetooth_controller,
    parse_bluetooth_device,
    parse_scan_addresses,
)


class FakeRunner:
    def __init__(self, outputs=()):
        self.outputs = list(outputs)
        self.calls = []

    def run(self, args, **kwargs):
        self.calls.append((tuple(args), dict(kwargs)))
        output = self.outputs.pop(0) if self.outputs else ""
        if isinstance(output, Exception):
            raise output
        return CommandResult(output)


class BlueZParsingTests(unittest.TestCase):
    def test_controller_state_is_parsed(self):
        controller = parse_bluetooth_controller(
            "Controller B8:27:EB:11:22:33 osyn [default]\n"
            "\tName: osyn\n\tAlias: OSYN Bluetooth\n\tPowered: yes\n"
            "\tDiscoverable: no\n\tPairable: yes\n\tDiscovering: no\n"
        )

        self.assertEqual(controller.address, "B8:27:EB:11:22:33")
        self.assertEqual(controller.name, "OSYN Bluetooth")
        self.assertTrue(controller.powered)
        self.assertTrue(controller.pairable)

    def test_device_properties_and_advertised_metadata_are_parsed(self):
        device = parse_bluetooth_device(
            "Device AA:BB:CC:DD:EE:FF\n"
            "\tName: Sensor\n\tAlias: Capteur BLE\n\tAddressType: random\n"
            "\tRSSI: -61\n\tPaired: yes\n\tTrusted: no\n\tConnected: yes\n"
            "\tUUID: Generic Access Profile (00001800-0000-1000-8000-00805f9b34fb)\n"
            "\tManufacturerData Key: 0x004c\n\tManufacturerData Value: 01 02 03\n"
            "\tServiceData Key: 0000180f-0000-1000-8000-00805f9b34fb\n"
            "\tServiceData Value: 64\n"
        )

        self.assertEqual(device.name, "Capteur BLE")
        self.assertEqual(device.device_type, "BLE")
        self.assertEqual(device.rssi, -61)
        self.assertTrue(device.paired)
        self.assertTrue(device.connected)
        self.assertIn("0x004c", device.manufacturer_data)
        self.assertEqual(len(device.uuids), 1)

    def test_scan_collects_classic_and_ble_addresses(self):
        devices = parse_scan_addresses(
            "[NEW] Device 11:22:33:44:55:66 Headphones\n"
            "[CHG] Device AA:BB:CC:DD:EE:FF Sensor\n"
            "[CHG] Device AA:BB:CC:DD:EE:FF RSSI: -70\n"
        )

        self.assertEqual(
            devices,
            (
                ("11:22:33:44:55:66", "Headphones"),
                ("AA:BB:CC:DD:EE:FF", "Sensor"),
            ),
        )


class BlueZActionTests(unittest.TestCase):
    def test_bounded_scan_uses_both_transports_and_enriches_devices(self):
        runner = FakeRunner(
            (
                "[NEW] Device AA:BB:CC:DD:EE:FF Sensor\n",
                "Device AA:BB:CC:DD:EE:FF Sensor\n",
                "Device AA:BB:CC:DD:EE:FF\nAlias: Sensor\nAddressType: random\nRSSI: -55\n",
            )
        )
        backend = BlueZBackend(runner)

        devices = backend.scan(5)

        self.assertEqual(len(devices), 1)
        self.assertEqual(devices[0].device_type, "BLE")
        self.assertIn("scan", runner.calls[0][0])
        self.assertIn("on", runner.calls[0][0])
        self.assertLessEqual(runner.calls[0][1]["timeout"], 9)

    def test_pin_pairing_uses_masked_stdin_not_argv(self):
        runner = FakeRunner(("Pairing successful",))
        backend = BlueZBackend(runner)
        secret = SecretText("0420")

        result = backend.pair(
            BluetoothPairingRequest(
                "AA:BB:CC:DD:EE:FF",
                PairingMode.PIN,
                True,
                secret,
            )
        )

        command, kwargs = runner.calls[0]
        self.assertNotIn("0420", command)
        self.assertEqual(kwargs["secret_format"], "{}\n")
        self.assertEqual(secret.reveal(), "")
        self.assertEqual(result["status"], "PAIRED")

    def test_confirmation_and_just_works_send_explicit_yes(self):
        runner = FakeRunner(("ok", "ok"))
        backend = BlueZBackend(runner)
        for mode in (PairingMode.CONFIRM, PairingMode.JUST_WORKS):
            backend.pair(
                BluetoothPairingRequest(
                    "AA:BB:CC:DD:EE:FF",
                    mode,
                    True,
                )
            )

        self.assertEqual(runner.calls[0][1]["input_text"], "yes\n")
        self.assertEqual(runner.calls[1][1]["input_text"], "yes\n")

    def test_rejected_pairing_is_noop(self):
        runner = FakeRunner()
        result = BlueZBackend(runner).pair(
            BluetoothPairingRequest(
                "AA:BB:CC:DD:EE:FF",
                PairingMode.CONFIRM,
                False,
            )
        )
        self.assertEqual(result["status"], "CANCELLED")
        self.assertEqual(runner.calls, [])

    def test_trust_connect_disconnect_remove_and_power_are_explicit(self):
        runner = FakeRunner(("ok", "ok", "ok", "ok", "ok"))
        backend = BlueZBackend(runner)
        backend.set_powered(True)
        backend.trust("AA:BB:CC:DD:EE:FF", True)
        backend.connect("AA:BB:CC:DD:EE:FF", True)
        backend.connect("AA:BB:CC:DD:EE:FF", False)
        backend.remove("AA:BB:CC:DD:EE:FF")

        commands = [call[0] for call in runner.calls]
        self.assertIn("power", commands[0])
        self.assertIn("trust", commands[1])
        self.assertIn("connect", commands[2])
        self.assertIn("disconnect", commands[3])
        self.assertIn("remove", commands[4])

    def test_pairing_request_validates_address_and_passkey(self):
        with self.assertRaises(ValueError):
            BluetoothPairingRequest("invalid", PairingMode.JUST_WORKS, True)
        with self.assertRaises(ValueError):
            BluetoothPairingRequest(
                "AA:BB:CC:DD:EE:FF",
                PairingMode.PASSKEY,
                True,
                SecretText("not-numeric"),
            )


if __name__ == "__main__":
    unittest.main()
