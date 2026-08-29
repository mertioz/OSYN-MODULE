import unittest

from app.network.command import CommandResult
from app.network.models import (
    BluetoothRadioState,
    BluetoothPairingConfirmation,
    BluetoothPairingRequest,
    PairingMode,
    SecretText,
)
from app.network.errors import NetworkBackendError
from app.network.bluez import (
    BlueZBackend,
    parse_bluetooth_controller,
    parse_bluetooth_device,
    parse_bluetooth_rfkill,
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
            "\tPowerState: on\n\tDiscoverable: no\n\tPairable: yes\n"
            "\tDiscovering: no\n"
        )

        self.assertEqual(controller.address, "B8:27:EB:11:22:33")
        self.assertEqual(controller.name, "OSYN Bluetooth")
        self.assertTrue(controller.powered)
        self.assertTrue(controller.pairable)
        self.assertEqual(controller.power_state, "on")
        self.assertEqual(controller.state, BluetoothRadioState.POWERED_ON)

    def test_rfkill_soft_and_hard_states_are_parsed_separately(self):
        soft = parse_bluetooth_rfkill(
            "0: hci0: Bluetooth\n\tSoft blocked: yes\n\tHard blocked: no\n"
        )
        hard = parse_bluetooth_rfkill(
            "0: hci0: Bluetooth\n\tSoft blocked: no\n\tHard blocked: yes\n"
        )

        self.assertTrue(soft.available)
        self.assertTrue(soft.soft_blocked)
        self.assertFalse(soft.hard_blocked)
        self.assertFalse(hard.soft_blocked)
        self.assertTrue(hard.hard_blocked)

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
    def test_interactive_confirmation_waits_for_explicit_matching_response(self):
        class ConfirmationRunner(FakeRunner):
            accepted = None

            def run(self, args, **kwargs):
                self.calls.append((tuple(args), dict(kwargs)))
                self.accepted = kwargs["confirmation"]("654321")
                return CommandResult("Pairing successful")

        runner = ConfirmationRunner()
        confirmation = BluetoothPairingConfirmation()
        confirmation.respond(True)

        result = BlueZBackend(runner).pair(
            BluetoothPairingRequest(
                "AA:BB:CC:DD:EE:FF",
                PairingMode.CONFIRM,
                True,
                confirmation=confirmation,
            )
        )

        _command, kwargs = runner.calls[0]
        self.assertIsNone(kwargs["input_text"])
        self.assertTrue(callable(kwargs["confirmation"]))
        self.assertTrue(runner.accepted)
        self.assertEqual(confirmation.poll_challenge(), "654321")
        self.assertNotIn("654321", repr(confirmation))
        self.assertEqual(result["status"], "PAIRED")

    def test_status_reports_soft_block_instead_of_generic_powered_off(self):
        runner = FakeRunner(
            (
                "Controller B8:27:EB:11:22:33 osyn [default]\n"
                "\tPowered: no\n\tPowerState: off-blocked\n",
                "0: hci0: Bluetooth\n\tSoft blocked: yes\n\tHard blocked: no\n",
                "",
            )
        )

        status = BlueZBackend(runner).status()

        self.assertEqual(status["controller"]["state"], "SOFT_BLOCKED")
        self.assertTrue(status["controller"]["soft_blocked"])
        self.assertFalse(status["controller"]["hard_blocked"])

    def test_status_uses_authoritative_filtered_device_states(self):
        device = "Device AA:BB:CC:DD:EE:FF Headphones\n"
        runner = FakeRunner(
            (
                "Controller B8:27:EB:11:22:33 osyn [default]\n\tPowered: yes\n",
                "0: hci0: Bluetooth\nSoft blocked: no\nHard blocked: no\n",
                device,
                device,
                device,
                device,
            )
        )

        status = BlueZBackend(runner).status()
        current = status["devices"][0]

        self.assertTrue(current["paired"])
        self.assertTrue(current["trusted"])
        self.assertTrue(current["connected"])
        self.assertEqual(
            [call[0][-1] for call in runner.calls[-3:]],
            ["Paired", "Trusted", "Connected"],
        )

    def test_filtered_state_failure_is_nonfatal_and_visible(self):
        device = "Device AA:BB:CC:DD:EE:FF Headphones\n"
        runner = FakeRunner(
            (
                "Controller B8:27:EB:11:22:33 osyn [default]\n\tPowered: yes\n",
                "0: hci0: Bluetooth\nSoft blocked: no\nHard blocked: no\n",
                device,
                NetworkBackendError("COMMAND_FAILED", "BlueZ", "devices.paired", "unsupported filter"),
                "",
                "",
            )
        )

        status = BlueZBackend(runner).status()

        self.assertEqual(status["status"], "AVAILABLE")
        self.assertEqual(status["device_state_errors"][0]["message"], "unsupported filter")

    def test_status_reports_hard_block_separately(self):
        runner = FakeRunner(
            (
                "Controller B8:27:EB:11:22:33 osyn [default]\n"
                "\tPowered: no\n\tPowerState: off-blocked\n",
                "0: hci0: Bluetooth\n\tSoft blocked: no\n\tHard blocked: yes\n",
                "",
            )
        )

        status = BlueZBackend(runner).status()

        self.assertEqual(status["controller"]["state"], "HARD_BLOCKED")
        self.assertFalse(status["controller"]["soft_blocked"])
        self.assertTrue(status["controller"]["hard_blocked"])

    def test_blocked_power_state_is_unavailable_when_rfkill_cannot_classify_it(self):
        runner = FakeRunner(
            (
                "Controller B8:27:EB:11:22:33 osyn [default]\n"
                "\tPowered: no\n\tPowerState: off-blocked\n",
                NetworkBackendError(
                    "BACKEND_UNAVAILABLE",
                    "BlueZ",
                    "controller.rfkill_status",
                    "rfkill absent",
                ),
                "",
            )
        )

        status = BlueZBackend(runner).status()

        self.assertEqual(status["controller"]["state"], "UNAVAILABLE")
        self.assertEqual(status["rfkill"]["error"]["code"], "BACKEND_UNAVAILABLE")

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
        self.assertEqual(command[command.index("--agent") + 1], "KeyboardOnly")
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
        self.assertEqual(
            runner.calls[0][0][runner.calls[0][0].index("--agent") + 1],
            "DisplayYesNo",
        )
        self.assertEqual(
            runner.calls[1][0][runner.calls[1][0].index("--agent") + 1],
            "NoInputNoOutput",
        )

    def test_passkey_pairing_uses_numeric_secret_on_stdin(self):
        runner = FakeRunner(("Pairing successful",))
        secret = SecretText("123456")

        result = BlueZBackend(runner).pair(
            BluetoothPairingRequest(
                "AA:BB:CC:DD:EE:FF",
                PairingMode.PASSKEY,
                True,
                secret,
            )
        )

        command, kwargs = runner.calls[0]
        self.assertEqual(command[command.index("--agent") + 1], "KeyboardOnly")
        self.assertNotIn("123456", command)
        self.assertEqual(kwargs["secret_format"], "{}\n")
        self.assertEqual(secret.reveal(), "")
        self.assertEqual(result["status"], "PAIRED")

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
        runner = FakeRunner(
            (
                "0: hci0: Bluetooth\nSoft blocked: no\nHard blocked: no\n",
                "ok",
                "ok",
                "ok",
                "ok",
                "ok",
            )
        )
        backend = BlueZBackend(runner)
        backend.set_powered(True)
        backend.trust("AA:BB:CC:DD:EE:FF", True)
        backend.connect("AA:BB:CC:DD:EE:FF", True)
        backend.connect("AA:BB:CC:DD:EE:FF", False)
        backend.remove("AA:BB:CC:DD:EE:FF")

        commands = [call[0] for call in runner.calls]
        self.assertEqual(commands[0][:3], ("rfkill", "list", "bluetooth"))
        self.assertIn("power", commands[1])
        self.assertIn("trust", commands[2])
        self.assertIn("connect", commands[3])
        self.assertIn("disconnect", commands[4])
        self.assertIn("remove", commands[5])

    def test_explicit_soft_unblock_rechecks_state(self):
        runner = FakeRunner(
            (
                "0: hci0: Bluetooth\nSoft blocked: yes\nHard blocked: no\n",
                "",
                "0: hci0: Bluetooth\nSoft blocked: no\nHard blocked: no\n",
            )
        )

        result = BlueZBackend(runner).unblock_soft()

        self.assertEqual(result["status"], "UNBLOCKED")
        self.assertEqual(
            runner.calls[1][0],
            ("rfkill", "unblock", "bluetooth"),
        )

    def test_hard_block_is_never_overridden(self):
        runner = FakeRunner(
            ("0: hci0: Bluetooth\nSoft blocked: no\nHard blocked: yes\n",)
        )

        with self.assertRaises(NetworkBackendError) as raised:
            BlueZBackend(runner).unblock_soft()

        self.assertEqual(raised.exception.code, "HARD_BLOCKED")
        self.assertEqual(len(runner.calls), 1)
        self.assertNotIn("unblock", runner.calls[0][0])

    def test_power_on_does_not_bypass_any_rfkill_block(self):
        for blocked_line, expected_code in (
            ("Soft blocked: yes\nHard blocked: no\n", "SOFT_BLOCKED"),
            ("Soft blocked: no\nHard blocked: yes\n", "HARD_BLOCKED"),
        ):
            with self.subTest(expected_code=expected_code):
                runner = FakeRunner((blocked_line,))

                with self.assertRaises(NetworkBackendError) as raised:
                    BlueZBackend(runner).set_powered(True)

                self.assertEqual(raised.exception.code, expected_code)
                self.assertEqual(len(runner.calls), 1)
                self.assertEqual(
                    runner.calls[0][0],
                    ("rfkill", "list", "bluetooth"),
                )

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
        with self.assertRaises(ValueError):
            BluetoothPairingRequest(
                "AA:BB:CC:DD:EE:FF",
                PairingMode.JUST_WORKS,
                True,
                confirmation=BluetoothPairingConfirmation(),
            )


if __name__ == "__main__":
    unittest.main()
