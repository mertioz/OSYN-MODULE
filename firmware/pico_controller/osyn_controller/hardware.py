from .constants import (
    CAPABILITIES, FIRMWARE_VERSION, PROTOCOL_VERSION, BUZZER_PIN,
    BUZZER_MIN_HZ, BUZZER_MAX_HZ, BUZZER_MIN_MS, BUZZER_MAX_MS,
)


class PicoHardware:
    def __init__(
        self,
        machine_module,
        gc_module,
        os_module,
        sys_module,
        time_module,
        binascii_module,
    ):
        self.machine = machine_module
        self.gc = gc_module
        self.os = os_module
        self.sys = sys_module
        self.time = time_module
        self.binascii = binascii_module
        self.buzzer = self.machine.Pin(BUZZER_PIN, self.machine.Pin.OUT, value=0)
        self._buzzer_pwm = None
        self.started_ms = self.time.ticks_ms()
        self.led = self.machine.Pin("LED", self.machine.Pin.OUT)
        self.led.value(1)
        self._tools = None

    @classmethod
    def create(cls):
        import binascii
        import gc
        import machine
        import os
        import sys
        import time

        hardware = cls(machine, gc, os, sys, time, binascii)
        from .tool_dispatch import ToolHardware
        hardware._tools = ToolHardware(machine, time)
        hardware._tools.start_passive()
        return hardware

    def service(self):
        if self._tools is not None:
            self._tools.service()

    def get_info(self):
        uname = self.os.uname()
        implementation = self.sys.implementation
        version = getattr(implementation, "version", ())
        return {
            "controller": "osyn-pico",
            "firmware_version": FIRMWARE_VERSION,
            "protocol_version": PROTOCOL_VERSION,
            "board": str(getattr(uname, "machine", "Raspberry Pi Pico 2 W")),
            "platform": str(getattr(implementation, "name", "micropython")),
            "micropython_version": ".".join(str(value) for value in version[:3]),
            "device_id": self._device_id(),
            "hardware_profile": "osyn-v1",
        }

    def get_health(self):
        self.gc.collect()
        return {
            "status": "healthy",
            "uptime_ms": self.time.ticks_diff(self.time.ticks_ms(), self.started_ms),
            "cpu_frequency_hz": int(self.machine.freq()),
            "memory_free": int(self.gc.mem_free()),
            "memory_allocated": int(self.gc.mem_alloc()),
            "led_on": self.led_get(),
            "buzzer_active": self._buzzer_pwm is not None,
            "modules": self._tools.status() if self._tools is not None else {},
        }

    def get_capabilities(self):
        return {"capabilities": list(CAPABILITIES)}

    def led_get(self):
        return bool(self.led.value())

    def led_set(self, state):
        self.led.value(1 if state else 0)
        return self.led_get()

    def led_blink(self, count, interval_ms):
        try:
            for _index in range(count):
                self.led.value(0)
                self.time.sleep_ms(interval_ms)
                self.led.value(1)
                self.time.sleep_ms(interval_ms)
            return {"count": count, "interval_ms": interval_ms, "state": True}
        finally:
            self.led.value(1)

    def reboot(self):
        self.buzzer_stop()
        if self._tools is not None:
            self._tools.stop()
        self.machine.reset()

    def tool_command(self, command, payload):
        # Imports and GPIO setup are lazy; a faulty optional module cannot break
        # the existing system/LED/buzzer handshake or appliance startup.
        from .protocol import ProtocolFailure
        try:
            if self._tools is None:
                from .tool_dispatch import ToolHardware
                self._tools = ToolHardware(self.machine, self.time)
            return self._tools.dispatch(command, payload)
        except ProtocolFailure:
            raise
        except Exception as error:
            raise ProtocolFailure("MODULE_UNAVAILABLE", "Le pilote du module Pico n’a pas pu terminer l’opération",
                                  details={"command": command, "type": type(error).__name__, "message": str(error)[:160]})

    def buzzer_stop(self):
        pwm = self._buzzer_pwm
        self._buzzer_pwm = None
        try:
            if pwm is not None:
                try:
                    pwm.duty_u16(0)
                finally:
                    pwm.deinit()
        finally:
            self.buzzer.init(self.machine.Pin.OUT, value=0)

    def buzzer_tone(self, frequency_hz, duration_ms):
        # Synchronous, bounded on the Pico only. Even host loss cannot extend a tone.
        try:
            if type(frequency_hz) is not int or not BUZZER_MIN_HZ <= frequency_hz <= BUZZER_MAX_HZ:
                raise ValueError("fréquence buzzer hors limites")
            if type(duration_ms) is not int or not BUZZER_MIN_MS <= duration_ms <= BUZZER_MAX_MS:
                raise ValueError("durée buzzer hors limites")
            self._buzzer_pwm = self.machine.PWM(self.buzzer, freq=frequency_hz, duty_u16=0)
            self._buzzer_pwm.duty_u16(32768)
            self.time.sleep_ms(duration_ms)
            return {"frequency_hz": frequency_hz, "duration_ms": duration_ms, "active": False}
        finally:
            self.buzzer_stop()

    def _device_id(self):
        encoded = self.binascii.hexlify(self.machine.unique_id())
        return encoded.decode("ascii") if hasattr(encoded, "decode") else str(encoded)
