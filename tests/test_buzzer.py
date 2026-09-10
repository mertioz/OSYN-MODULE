import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from app.configuration import RuntimeSettings
from app.devices.models import DeviceCapability
from app.devices.registry import SharedDeviceRegistry
from app.microcontrol.ownership import PicoTransportMode, PicoTransportBusyError
from app.microcontrol.protocol_client import ControllerHandshake, PicoControllerClient, ControllerProtocolError
from app.microcontrol.service import MicrocontrolService
from app.protocols.pico_commands import validate_buzzer_tone
from app.protocols.pico_v1 import create_request, encode_message, decode_message
from app.runtime.service import RuntimeService
from app.runtime.storage import MemoryStore
from app.transports.fake import MemoryTransport
from app.ui.sound import PressFeedback
from firmware.pico_controller.osyn_controller.controller import PicoController
from firmware.pico_controller.osyn_controller.hardware import PicoHardware
from firmware.pico_controller.osyn_controller.server import ControllerServer
from tests.test_device_architecture import usb_device


class BuzzerTests(unittest.TestCase):
    def test_host_and_firmware_reject_invalid_and_unbounded_requests(self):
        hardware = Mock()
        server = ControllerServer(PicoController(hardware))
        for frequency, duration in ((True, 25), (4000, False), (1399, 25), (5001, 25),
                                    (4000.0, 25), (4000, 9), (4000, 101), (None, 25)):
            with self.subTest(frequency=frequency, duration=duration):
                with self.assertRaises(ValueError):
                    validate_buzzer_tone(frequency, duration)
                response, _ = server.process_line(encode_message(create_request(
                    'buzzer.tone', {'frequency_hz': frequency, 'duration_ms': duration})))
                self.assertEqual(decode_message(response).error['code'], 'INVALID_ARGUMENT')
        for payload in ({}, {'frequency_hz': 4000},
                        {'frequency_hz': 4000, 'duration_ms': 25, 'gpio': 21}):
            response, _ = server.process_line(encode_message(create_request('buzzer.tone', payload)))
            self.assertFalse(decode_message(response).ok)
        hardware.buzzer_tone.assert_not_called()

    def hardware(self, error=None):
        pin = Mock()
        pwm = Mock()
        machine = SimpleNamespace(Pin=Mock(return_value=pin), PWM=Mock(return_value=pwm), reset=Mock())
        machine.Pin.OUT = 1
        clock = Mock()
        clock.sleep_ms.side_effect = error
        hardware = PicoHardware(machine, Mock(), Mock(), Mock(), clock, Mock())
        return hardware, pin, pwm, clock

    def test_pwm_safe_at_boot_and_after_tone_exception_interrupt_or_timeout(self):
        for error in (None, OSError('lost device'), TimeoutError(), KeyboardInterrupt()):
            with self.subTest(error=error):
                hardware, pin, pwm, clock = self.hardware(error)
                hardware.machine.Pin.assert_any_call(22, 1, value=0)
                if error is None:
                    result = hardware.buzzer_tone(4000, 25)
                    self.assertFalse(result['active'])
                else:
                    with self.assertRaises(type(error)):
                        hardware.buzzer_tone(4000, 25)
                clock.sleep_ms.assert_called_once_with(25)
                self.assertEqual(pwm.duty_u16.call_args.args, (0,))
                pwm.deinit.assert_called_once()
                pin.init.assert_called_with(1, value=0)
                self.assertIsNone(hardware._buzzer_pwm)

    def test_pwm_failure_and_reboot_leave_pin_low(self):
        hardware, pin, pwm, _ = self.hardware()
        hardware.machine.PWM.side_effect = OSError('PWM failed')
        with self.assertRaises(OSError):
            hardware.buzzer_tone(4000, 25)
        pin.init.assert_called_with(1, value=0)
        hardware._buzzer_pwm = pwm
        hardware.reboot()
        pwm.deinit.assert_called_once()
        hardware.machine.reset.assert_called_once()

    def test_success_is_correlated_and_completed_before_response(self):
        hardware, _pin, pwm, _clock = self.hardware()
        server = ControllerServer(PicoController(hardware))
        request = create_request('buzzer.tone', validate_buzzer_tone(4000, 25))
        raw, post = server.process_line(encode_message(request))
        response = decode_message(raw)
        self.assertTrue(response.ok)
        self.assertEqual(response.id, request.id)
        self.assertFalse(response.payload['active'])
        pwm.deinit.assert_called_once()
        self.assertIsNone(post)
        malformed, _ = server.process_line('{malformed')
        self.assertFalse(decode_message(malformed).ok)
        self.assertIsNone(hardware._buzzer_pwm)

    def test_host_timeout_closes_the_existing_transport(self):
        transport = MemoryTransport()
        client = PicoControllerClient(lambda _device: transport)
        with self.assertRaises(ControllerProtocolError):
            client.request(None, 'buzzer.tone', validate_buzzer_tone(4000, 25))
        self.assertFalse(transport.is_open)


class FeedbackServiceTests(unittest.TestCase):
    def setUp(self):
        self.runtime = RuntimeService(RuntimeSettings(), store=MemoryStore())
        self.addCleanup(self.runtime.close)
        self.devices = SharedDeviceRegistry()
        self.devices.replace_usb((usb_device(),))
        self.device = self.devices.list()[0]
        self.client = Mock()
        self.service = MicrocontrolService(self.runtime, self.devices, controller_client=self.client)

    def ready(self):
        self.service._apply_handshake(self.device.identifier, ControllerHandshake(
            {'controller': 'osyn-pico', 'protocol_version': 1}, {}, ('system', 'buzzer')))

    def test_discovery_never_opens_and_only_handshake_exposes_buzzer(self):
        self.assertFalse(self.service.play_feedback(4000, 25))
        self.client.request.assert_not_called()
        self.ready()
        self.assertIn(DeviceCapability.BUZZER, self.devices.get(self.device.identifier).capabilities)
        self.devices.replace_usb((usb_device(),))
        self.assertIn(DeviceCapability.BUZZER, self.devices.get(self.device.identifier).capabilities)
        self.assertTrue(self.service.play_feedback(4000, 25))
        self.assertEqual(self.client.request.call_args.args[1].value, 'buzzer.tone')
        self.assertEqual(self.service.transport_ownership.snapshot(), {})
        self.assertEqual(self.runtime.jobs_manager.list(), [])

    def test_maintenance_busy_failure_and_disconnection_are_safe(self):
        self.ready()
        with self.service.transport_ownership.reserve(self.device.identifier, 'maintenance', PicoTransportMode.MAINTENANCE):
            with self.assertRaises(PicoTransportBusyError):
                self.service.play_feedback(4000, 25)
        self.client.request.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            self.service.play_feedback(4000, 25)
        self.assertEqual(self.service.transport_ownership.snapshot(), {})
        self.devices.replace_usb(())
        self.assertFalse(self.service.play_feedback(4000, 25))


class PressFeedbackTests(unittest.TestCase):
    def test_single_worker_no_backlog_and_nonblocking(self):
        entered, release = threading.Event(), threading.Event()
        calls = []
        def play(*args):
            calls.append(args)
            entered.set()
            release.wait(2)
        feedback = PressFeedback(play)
        self.addCleanup(feedback.close)
        try:
            self.assertTrue(feedback.press())
            self.assertTrue(entered.wait(1))
            for _ in range(100):
                self.assertFalse(feedback.press())
            self.assertEqual(calls, [(4000, 25)])
        finally:
            release.set()

    def test_toggle_failure_cooldown_and_shutdown(self):
        now = [0.0]
        play = Mock(side_effect=TimeoutError())
        feedback = PressFeedback(play, enabled=False, clock=lambda: now[0])
        self.assertFalse(feedback.press())
        feedback.set_enabled(True)
        self.assertTrue(feedback.press())
        feedback._executor.shutdown(wait=True)
        self.assertFalse(feedback._busy)
        self.assertFalse(feedback.press())
        feedback.close()
        now[0] = 1
        self.assertFalse(feedback.press())

    def test_failure_does_not_prevent_a_later_press(self):
        now = [0.0]
        play = Mock(side_effect=[TimeoutError(), True])
        feedback = PressFeedback(play, clock=lambda: now[0])
        self.addCleanup(feedback.close)
        self.assertTrue(feedback.press())
        feedback._executor.submit(lambda: None).result(timeout=1)
        self.assertFalse(feedback.press())
        now[0] = 1.0
        self.assertTrue(feedback.press())
        feedback._executor.submit(lambda: None).result(timeout=1)
        self.assertEqual(play.call_count, 2)


if __name__ == '__main__':
    unittest.main()
