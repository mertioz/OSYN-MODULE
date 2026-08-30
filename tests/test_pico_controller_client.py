import unittest
from app.configuration import RuntimeSettings
from app.devices.models import DeviceCapability
from app.devices.filesystems import CommandResult
from app.devices.registry import SharedDeviceRegistry
from app.microcontrol.protocol_client import (
    ControllerHandshake,
    ControllerProtocolError,
    PicoControllerClient,
)
from app.microcontrol.service import MicrocontrolService
from app.protocols.pico_v1 import (
    RequestIdGenerator,
    create_request,
    create_response,
    encode_message,
)
from app.runtime.models import JobState
from app.runtime.service import RuntimeService
from app.runtime.storage import MemoryStore
from app.transports.fake import MemoryTransport
from tests.test_device_architecture import usb_device


class PicoControllerClientTests(unittest.TestCase):
    def client_for_response(self, command, *, payload=None, ok=True, error=None):
        generator = RequestIdGenerator(lambda: "fixed-id")
        request = create_request(command, id_generator=generator)
        response = create_response(request, ok=ok, payload=payload, error=error)
        transport = MemoryTransport(encode_message(response))
        return PicoControllerClient(lambda _device: transport, id_generator=generator), transport

    def device(self):
        registry = SharedDeviceRegistry()
        registry.replace_usb((usb_device(),))
        return registry.list()[0]

    def test_request_uses_existing_codec_and_correlates_response(self):
        client, transport = self.client_for_response(
            "system.ping", payload={"status": "ok"}
        )

        payload = client.request(self.device(), "system.ping")

        self.assertEqual(payload, {"status": "ok"})
        self.assertIn(b'"id":"fixed-id"', transport.written_data)

    def test_remote_structured_error_is_preserved(self):
        client, _transport = self.client_for_response(
            "led.set",
            ok=False,
            error={"code": "INVALID_ARGUMENT", "message": "state required"},
        )

        with self.assertRaises(ControllerProtocolError) as raised:
            client.request(self.device(), "led.set")

        self.assertEqual(raised.exception.code, "INVALID_ARGUMENT")

    def test_bounded_boot_noise_is_ignored_before_correlated_json(self):
        generator = RequestIdGenerator(lambda: "fixed-id")
        request = create_request("system.ping", id_generator=generator)
        response = create_response(request, True, {"status": "ok"})
        transport = MemoryTransport(
            b"MicroPython boot banner\r\n" + encode_message(response)
        )
        client = PicoControllerClient(
            lambda _device: transport,
            id_generator=generator,
        )

        self.assertEqual(
            client.request(self.device(), "system.ping"),
            {"status": "ok"},
        )

    def test_uncorrelated_response_is_rejected(self):
        generator = RequestIdGenerator(lambda: "request-id")
        other = create_request(
            "system.ping",
            id_generator=RequestIdGenerator(lambda: "other-id"),
        )
        response = create_response(other, True, {"status": "ok"})
        client = PicoControllerClient(
            lambda _device: MemoryTransport(encode_message(response)),
            id_generator=generator,
        )

        with self.assertRaises(ControllerProtocolError) as raised:
            client.request(self.device(), "system.ping")

        self.assertEqual(raised.exception.code, "UNCORRELATED_RESPONSE")

    def test_handshake_requires_controller_identity_protocol_and_system_capability(self):
        generator = RequestIdGenerator(lambda: "fixed-id")
        responses = []
        for command, payload in (
            ("system.ping", {"status": "ok"}),
            (
                "system.get_info",
                {
                    "controller": "osyn-pico",
                    "protocol_version": 1,
                    "firmware_version": "1.0.0",
                },
            ),
            ("system.get_health", {"status": "healthy"}),
            ("system.get_capabilities", {"capabilities": ["system", "status_led"]}),
        ):
            request = create_request(command, id_generator=generator)
            responses.append(encode_message(create_response(request, True, payload)))
        transport = MemoryTransport(b"".join(responses))
        client = PicoControllerClient(
            lambda _device: transport,
            id_generator=generator,
        )

        handshake = client.handshake(self.device())

        self.assertEqual(handshake.info["firmware_version"], "1.0.0")
        self.assertEqual(handshake.capabilities, ("system", "status_led"))


class MicrocontrolControllerStateTests(unittest.TestCase):
    def setUp(self):
        self.registry = SharedDeviceRegistry()
        self.registry.replace_usb((usb_device(),))
        self.identifier = self.registry.list()[0].identifier
        self.runtime = RuntimeService(
            RuntimeSettings(max_workers=1, queue_capacity=4),
            store=MemoryStore(),
        )
        self.addCleanup(self.runtime.close)

    def test_ready_requires_real_protocol_handshake(self):
        class Client:
            def __init__(_self):
                _self.requests = []

            def handshake(_self, _device):
                return ControllerHandshake(
                    {
                        "controller": "osyn-pico",
                        "protocol_version": 1,
                        "firmware_version": "1.0.0",
                        "device_id": "controller-id",
                    },
                    {
                        "status": "healthy",
                        "uptime_ms": 100,
                        "cpu_frequency_hz": 150_000_000,
                        "memory_free": 90_000,
                        "memory_allocated": 20_000,
                    },
                    ("system", "status_led"),
                )

            def request(_self, _device, command, payload):
                _self.requests.append((command.value, dict(payload)))
                return {"ok": True}

        client = Client()
        service = MicrocontrolService(
            self.runtime,
            self.registry,
            controller_client=client,
        )

        before = service.snapshot()["current"]
        record = service.connect_controller(self.identifier)
        completed = self.runtime.jobs_manager.wait(record.id, timeout=1)
        after = service.snapshot()["current"]

        self.assertEqual(before["state"], "CANDIDATE")
        self.assertIs(completed.state, JobState.SUCCEEDED)
        self.assertEqual(after["state"], "OSYN_CONTROLLER_READY")
        self.assertTrue(after["controller_ready"])
        self.assertTrue(after["hardware_test_supported"])
        self.assertEqual(after["firmware"], "1.0.0")

        test_job = service.hardware_test(self.identifier)
        self.assertIs(
            self.runtime.jobs_manager.wait(test_job.id, timeout=1).state,
            JobState.SUCCEEDED,
        )
        self.assertEqual(client.requests[0][0], "led.blink")

    def test_incompatible_handshake_has_explicit_controller_state(self):
        class Client:
            def handshake(_self, _device):
                raise ControllerProtocolError(
                    "INCOMPATIBLE_PROTOCOL",
                    "firmware v2 incompatible",
                )

        service = MicrocontrolService(
            self.runtime,
            self.registry,
            controller_client=Client(),
        )

        job = service.connect_controller(self.identifier)
        self.assertIs(
            self.runtime.jobs_manager.wait(job.id, timeout=1).state,
            JobState.FAILED,
        )
        current = service.snapshot()["current"]
        self.assertEqual(current["state"], "INCOMPATIBLE")
        self.assertIn("firmware v2", current["health"])

    def test_controller_can_recover_after_explicit_maintenance_reset(self):
        self.registry.enhance(
            self.identifier,
            capabilities={DeviceCapability.MICROCONTROL},
        )

        class Adapter:
            def reset_runtime(_self, _device, _context=None):
                return CommandResult(("mpremote", "reset"), 0, "", "")

        class Client:
            def handshake(_self, _device):
                return ControllerHandshake(
                    {"controller": "osyn-pico", "protocol_version": 1, "firmware_version": "1.0.0"},
                    {"status": "healthy"},
                    ("system", "status_led"),
                )

        service = MicrocontrolService(
            self.runtime,
            self.registry,
            adapter=Adapter(),
            controller_client=Client(),
            recovery_delay=0,
        )

        job = service.recover_controller(self.identifier)
        completed = self.runtime.jobs_manager.wait(job.id, timeout=1)

        self.assertIs(completed.state, JobState.SUCCEEDED)
        self.assertEqual(service.snapshot()["current"]["state"], "OSYN_CONTROLLER_READY")


if __name__ == "__main__":
    unittest.main()
