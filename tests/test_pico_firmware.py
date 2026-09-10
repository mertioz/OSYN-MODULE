import io
import unittest
import ast
from pathlib import Path

from app.protocols.pico_commands import PICO_V1_CAPABILITIES, PICO_V1_COMMANDS
from app.protocols.pico_v1 import (
    MAX_MESSAGE_BYTES,
    PROTOCOL_VERSION,
    RequestIdGenerator,
    create_request,
    decode_message,
    encode_message,
)
from firmware.pico_controller.osyn_controller import constants
from firmware.pico_controller.osyn_controller.controller import PicoController
from firmware.pico_controller.osyn_controller.server import (
    BoundedLineReader,
    ControllerServer,
)


class FakeHardware:
    def __init__(self):
        self.led = False
        self.blinks = []
        self.reboots = 0

    def get_info(self):
        return {
            "controller": "osyn-pico",
            "firmware_version": constants.FIRMWARE_VERSION,
            "protocol_version": constants.PROTOCOL_VERSION,
            "board": "Pico 2 W test",
            "platform": "micropython",
            "micropython_version": "1.29.0",
            "device_id": "test-id",
        }

    def get_health(self):
        return {
            "status": "healthy",
            "uptime_ms": 1234,
            "cpu_frequency_hz": 150_000_000,
            "memory_free": 100_000,
            "memory_allocated": 20_000,
        }

    def get_capabilities(self):
        return {"capabilities": list(constants.CAPABILITIES)}

    def led_get(self):
        return self.led

    def led_set(self, state):
        self.led = state
        return self.led

    def led_blink(self, count, interval_ms):
        self.blinks.append((count, interval_ms))
        return {"count": count, "interval_ms": interval_ms, "state": self.led}

    def reboot(self):
        self.reboots += 1


class PicoFirmwareProtocolTests(unittest.TestCase):
    def test_firmware_avoids_dict_unpacking_unsupported_by_target_micropython(self):
        root = Path(__file__).resolve().parents[1] / "firmware/pico_controller"
        for path in root.rglob("*.py"):
            with self.subTest(path=path.name):
                tree = ast.parse(path.read_text(encoding="utf-8"))
                self.assertFalse(any(isinstance(node, ast.Dict) and None in node.keys for node in ast.walk(tree)))

    def setUp(self):
        self.hardware = FakeHardware()
        self.server = ControllerServer(PicoController(self.hardware))
        self.ids = RequestIdGenerator(lambda: "request-1")

    def request(self, command, payload=None):
        request = create_request(command, payload, self.ids)
        encoded, post_action = self.server.process_line(encode_message(request))
        return request, decode_message(encoded), post_action

    def test_firmware_constants_stay_synchronized_with_host_protocol(self):
        self.assertEqual(constants.PROTOCOL_VERSION, PROTOCOL_VERSION)
        self.assertEqual(constants.MAX_MESSAGE_BYTES, MAX_MESSAGE_BYTES)
        self.assertEqual(constants.COMMANDS, PICO_V1_COMMANDS)
        self.assertEqual(constants.CAPABILITIES, PICO_V1_CAPABILITIES)

    def test_ping_is_correlated_and_echoes_optional_sequence(self):
        request, response, post_action = self.request(
            "system.ping", {"sequence": 7}
        )

        self.assertEqual(response.id, request.id)
        self.assertEqual(response.command, request.command)
        self.assertTrue(response.ok)
        self.assertEqual(response.payload, {"status": "ok", "sequence": 7})
        self.assertIsNone(post_action)

    def test_info_health_and_capabilities_declare_only_implemented_v1_hardware(self):
        _request, info, _post = self.request("system.get_info")
        _request, health, _post = self.request("system.get_health")
        _request, capabilities, _post = self.request("system.get_capabilities")

        self.assertEqual(info.payload["controller"], "osyn-pico")
        self.assertEqual(info.payload["firmware_version"], "1.5.0")
        self.assertEqual(health.payload["cpu_frequency_hz"], 150_000_000)
        self.assertEqual(capabilities.payload["capabilities"], list(PICO_V1_CAPABILITIES))
        self.assertNotIn("cc1101", capabilities.payload["capabilities"])

    def test_led_get_set_and_blink_are_bounded(self):
        _request, set_response, _post = self.request("led.set", {"state": True})
        _request, get_response, _post = self.request("led.get")
        _request, blink_response, _post = self.request(
            "led.blink", {"count": 2, "interval_ms": 100}
        )

        self.assertTrue(set_response.payload["state"])
        self.assertTrue(get_response.payload["state"])
        self.assertEqual(blink_response.payload["count"], 2)
        self.assertEqual(self.hardware.blinks, [(2, 100)])

        _request, invalid, _post = self.request(
            "led.blink", {"count": 10, "interval_ms": 1000}
        )
        self.assertFalse(invalid.ok)
        self.assertEqual(invalid.error["code"], "INVALID_ARGUMENT")

    def test_reboot_happens_only_after_response_callback(self):
        _request, response, post_action = self.request("system.reboot")

        self.assertTrue(response.ok)
        self.assertEqual(self.hardware.reboots, 0)
        post_action()
        self.assertEqual(self.hardware.reboots, 1)

    def test_unsupported_and_arbitrary_execution_commands_are_rejected(self):
        for command in ("unknown.command", "python.exec", "eval"):
            with self.subTest(command=command):
                _request, response, _post = self.request(command)
                self.assertFalse(response.ok)
                self.assertEqual(response.error["code"], "UNSUPPORTED_COMMAND")
                self.assertEqual(response.id, "request-1")
                self.assertEqual(response.command, command)

    def test_malformed_input_returns_bounded_structured_error(self):
        encoded, post_action = self.server.process_line("{invalid")
        response = decode_message(encoded)

        self.assertFalse(response.ok)
        self.assertEqual(response.error["code"], "MALFORMED_JSON")
        self.assertIsNone(post_action)
        self.assertLessEqual(len(encoded), MAX_MESSAGE_BYTES)

    def test_wrong_version_and_payload_shape_are_rejected(self):
        request = create_request("system.ping", id_generator=self.ids).to_dict()
        request["version"] = 2
        encoded, _post = self.server.process_line(__import__("json").dumps(request))
        self.assertEqual(decode_message(encoded).error["code"], "WRONG_VERSION")

        _request, response, _post = self.request("led.set", {"state": "yes"})
        self.assertEqual(response.error["code"], "INVALID_ARGUMENT")

    def test_line_reader_discards_oversized_input_without_unbounded_retention(self):
        reader = BoundedLineReader(io.StringIO("x" * 40 + "\nnext\n"), max_bytes=16)

        with self.assertRaisesRegex(Exception, "volumineux"):
            reader.read_line()
        self.assertEqual(reader.read_line(), "next")


if __name__ == "__main__":
    unittest.main()
