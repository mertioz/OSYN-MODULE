import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from firmware.pico_controller.osyn_controller.pulses import PulseReceiver
from firmware.pico_controller.osyn_controller.infrared import Infrared
from firmware.pico_controller.osyn_controller.ibutton import IButton
from firmware.pico_controller.osyn_controller.cc1101 import CC1101
from firmware.pico_controller.osyn_controller.tool_dispatch import ToolHardware
from firmware.pico_controller.osyn_controller.protocol import ProtocolFailure
from tests.test_captures import nec_pulses, synthetic_captures


class Clock:
    def __init__(self):
        self.now = 0
        self.events = []

    def ticks_us(self):
        return self.now

    def ticks_ms(self):
        return self.now // 1000

    def ticks_diff(self, first, second):
        return first - second

    def sleep_us(self, duration):
        end = self.now + duration
        while self.events and self.events[0][0] <= end:
            self.now, action = self.events.pop(0)
            action()
        self.now = end

    def sleep_ms(self, duration):
        self.sleep_us(duration * 1000)


class Pin:
    IN, OUT, IRQ_RISING, IRQ_FALLING = 0, 1, 1, 2

    def __init__(self, number, mode=None, value=1):
        self.number = number
        self.level = value
        self.mode = mode
        self.handler = None
        self.writes = []

    def value(self, value=None):
        if value is not None:
            self.level = value
            self.writes.append(value)
        return self.level

    def init(self, mode, value=None):
        self.mode = mode
        if value is not None:
            self.value(value)

    def irq(self, handler=None, **kwargs):
        self.handler = handler

    def toggle(self):
        self.level = 1 - self.level
        if self.handler:
            self.handler(self)


class CaptureFirmwareTests(unittest.TestCase):
    def test_irq_capture_preserves_nec_timings_and_stops(self):
        clock = Clock()
        pin = Pin(13)
        receiver = PulseReceiver(SimpleNamespace(), clock)
        now = 1000
        clock.events.append((now, pin.toggle))
        for duration in nec_pulses():
            now += duration
            clock.events.append((now, pin.toggle))
        result = receiver.capture(pin, 700)
        self.assertEqual(result["pulses_us"], nec_pulses())
        self.assertEqual(result["status"], "captured")
        self.assertFalse(result["truncated"])
        self.assertIsNone(pin.handler)
        self.assertLess(clock.now, 700000)

    def test_timeout_overflow_and_interruption_always_detach_irq(self):
        clock, pin = Clock(), Pin(13)
        receiver = PulseReceiver(SimpleNamespace(), clock)
        self.assertEqual(receiver.capture(pin, 50)["status"], "timeout")
        self.assertEqual(clock.now, 50000)
        self.assertIsNone(pin.handler)
        clock.now = 0
        clock.events = [(n * 50, pin.toggle) for n in range(1, 1100)]
        result = receiver.capture(pin, 100)
        self.assertEqual(len(result["pulses_us"]), 1024)
        self.assertTrue(result["overflow"])
        self.assertIsNone(pin.handler)
        clock.sleep_ms = Mock(side_effect=KeyboardInterrupt)
        with self.assertRaises(KeyboardInterrupt):
            receiver.capture(pin, 50)
        self.assertIsNone(pin.handler)

    def test_firmware_command_validation_never_initializes_a_driver_on_bad_input(self):
        tools = ToolHardware(Mock(), Mock())
        tools._get = Mock()
        for command, payload in (("ir.capture", {"duration_ms": True}), ("ir.capture", {"duration_ms": 701}),
                                 ("subghz.capture", {"duration_ms": 50, "frequency_hz": 868000000}),
                                 ("ir.transmit", {"pulses_us": [100] * 4}),
                                 ("subghz.transmit", {"pulses_us": [30000] * 5}),
                                 ("ibutton.read", {"gpio": 22}), ("subghz.check", {"register": 1}),
                                 ("gpio.write", {}), ("tools.stop", {"x": 1})):
            with self.subTest(command=command, payload=payload):
                with self.assertRaises(ProtocolFailure):
                    tools.dispatch(command, payload)
        tools._get.assert_not_called()

    def test_ir_pwm_always_off_after_success_and_exception(self):
        for failure in (None, OSError("fixture"), KeyboardInterrupt()):
            pwm = Mock()
            machine = SimpleNamespace(Pin=Pin, PWM=Mock(return_value=pwm))
            clock = Clock()
            if failure:
                clock.sleep_us = Mock(side_effect=failure)
            ir = Infrared(machine, clock)
            self.assertEqual((ir.rx.number, ir.tx.number), (13, 14))
            if failure:
                with self.assertRaises(type(failure)):
                    ir.transmit([500, 500, 500])
            else:
                self.assertFalse(ir.transmit([500, 500, 500])["active"])
            pwm.duty_u16.assert_called_with(0)
            pwm.deinit.assert_called_once()
            self.assertEqual(ir.tx.value(), 0)

    def test_single_ibutton_rom_read_checks_crc_and_never_writes_memory(self):
        bus = Mock()
        bus.reset.return_value = True
        bus.readbyte.side_effect = bytes.fromhex(synthetic_captures()[1].raw["rom"])
        button = IButton(SimpleNamespace(Pin=Pin), lambda pin: bus)
        self.assertEqual(button.pin.number, 15)
        self.assertEqual(button.read()["status"], "read")
        bus.writebyte.assert_called_once_with(0x33)
        bus.readbyte.side_effect = [255] * 8
        with self.assertRaises(ProtocolFailure):
            button.read()
        bus.reset.return_value = False
        self.assertEqual(button.read()["status"], "idle")

    def radio(self, *, part=0, version=0x14, writes_work=True):
        clock = Clock()
        spi = Mock()
        registers = {0x30: part, 0x31: version, 0x35: 1}
        def transfer(data, response):
            response[:] = bytes(len(response))
            if len(data) == 2:
                address = data[0] & 0x3F
                if data[0] & 0x80:
                    response[1] = registers.get(address, 0)
                elif writes_work:
                    registers[address] = data[1]
        spi.write_readinto.side_effect = transfer
        machine = SimpleNamespace(Pin=Pin, SPI=Mock(return_value=spi))
        radio = CC1101(machine, clock)
        radio.miso.value(0)
        return radio, spi, clock

    def test_radio_boot_and_check_never_send_or_receive(self):
        radio, spi, clock = self.radio()
        spi.write_readinto.assert_not_called()
        self.assertTrue(radio.check()["verified"])
        commands = [call.args[0][0] for call in spi.write_readinto.call_args_list]
        self.assertEqual(commands[:4], [0xF0, 0xF1, 0xF0, 0xF1])
        self.assertNotIn(0x34, commands)
        self.assertNotIn(0x35, commands)
        self.assertEqual((radio.cs.number, radio.miso.number, radio.gdo.number, radio.gdo2.number), (17, 16, 20, 21))

    def test_radio_missing_spi_is_bounded_and_cs_released(self):
        radio, spi, clock = self.radio()
        radio.miso.value(1)
        with self.assertRaises(ProtocolFailure) as caught:
            radio.check()
        self.assertEqual(caught.exception.code, "CC1101_TIMEOUT")
        self.assertLess(clock.now, 12000)
        self.assertEqual(radio.cs.value(), 1)
        self.assertFalse(radio.verified)

    def test_zero_spi_response_remains_an_error_after_bounded_reset(self):
        radio, spi, clock = self.radio(version=0)
        with self.assertRaises(ProtocolFailure) as error:
            radio.check()
        self.assertEqual(error.exception.details["classification"], "zero_response")
        self.assertEqual(error.exception.details["identity_reads"], [[0, 0], [0, 0]])
        self.assertFalse(radio.verified)
        self.assertLess(clock.now, 15000)
        self.assertFalse(any(call.args[0][0] in {0x34, 0x35} for call in spi.write_readinto.call_args_list))

    def test_wrong_chip_id_is_not_accepted_as_a_compatible_clone(self):
        radio, spi, clock = self.radio(part=1)
        with self.assertRaises(ProtocolFailure) as error:
            radio.check()
        self.assertEqual(error.exception.details["classification"], "unsupported_identity")
        self.assertFalse(radio.verified)

    def test_identity_alone_is_insufficient_without_register_roundtrip(self):
        radio, spi, clock = self.radio(writes_work=False)
        with self.assertRaises(ProtocolFailure) as error:
            radio.check()
        self.assertEqual(error.exception.code, "CC1101_REGISTERS")
        self.assertFalse(radio.verified)

    def test_radio_tx_has_cooldown_and_idle_even_when_pulse_fails(self):
        radio, spi, clock = self.radio()
        radio.transmit([300, 900, 300])
        commands = [call.args[0][0] for call in spi.write_readinto.call_args_list]
        self.assertIn(0x35, commands)
        self.assertEqual(commands[-1], 0x36)
        self.assertFalse(radio.transmitting)
        with self.assertRaises(ProtocolFailure) as caught:
            radio.transmit([300, 900, 300])
        self.assertEqual(caught.exception.code, "RADIO_COOLDOWN")

    def test_radio_rx_timeout_cleans_up_without_any_tx(self):
        radio, spi, clock = self.radio()
        radio.gdo.value(0)
        self.assertEqual(radio.capture(50)["status"], "timeout")
        commands = [call.args[0][0] for call in spi.write_readinto.call_args_list]
        self.assertNotIn(0x35, commands)
        self.assertEqual(commands[-1], 0x36)


if __name__ == "__main__":
    unittest.main()
