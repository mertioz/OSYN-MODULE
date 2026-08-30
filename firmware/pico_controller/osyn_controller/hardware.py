from .constants import CAPABILITIES, FIRMWARE_VERSION, PROTOCOL_VERSION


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
        self.started_ms = self.time.ticks_ms()
        self.led = self.machine.Pin("LED", self.machine.Pin.OUT)

    @classmethod
    def create(cls):
        import binascii
        import gc
        import machine
        import os
        import sys
        import time

        return cls(machine, gc, os, sys, time, binascii)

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
        }

    def get_health(self):
        self.gc.collect()
        return {
            "status": "healthy",
            "uptime_ms": self.time.ticks_diff(self.time.ticks_ms(), self.started_ms),
            "cpu_frequency_hz": int(self.machine.freq()),
            "memory_free": int(self.gc.mem_free()),
            "memory_allocated": int(self.gc.mem_alloc()),
        }

    def get_capabilities(self):
        return {"capabilities": list(CAPABILITIES)}

    def led_get(self):
        return bool(self.led.value())

    def led_set(self, state):
        self.led.value(1 if state else 0)
        return self.led_get()

    def led_blink(self, count, interval_ms):
        previous = self.led_get()
        for _index in range(count):
            self.led.value(1)
            self.time.sleep_ms(interval_ms)
            self.led.value(0)
            self.time.sleep_ms(interval_ms)
        self.led.value(1 if previous else 0)
        return {"count": count, "interval_ms": interval_ms, "state": previous}

    def reboot(self):
        self.machine.reset()

    def _device_id(self):
        encoded = self.binascii.hexlify(self.machine.unique_id())
        return encoded.decode("ascii") if hasattr(encoded, "decode") else str(encoded)
