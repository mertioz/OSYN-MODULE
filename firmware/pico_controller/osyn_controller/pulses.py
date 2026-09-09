"""Fixed-buffer edge capture. No allocation in the hard IRQ handler."""
from array import array


class PulseReceiver:
    def __init__(self, machine, clock):
        self.machine = machine
        self.clock = clock
        self.buffer = array("I", [0] * 1024)
        self.count = 0
        self.last = 0
        self.started = False
        self.full = False
        self.active_level = 0
        self.pin = None

    def _edge(self, pin):
        now = self.clock.ticks_us()
        if not self.started:
            if pin.value() == self.active_level:
                self.started = True
                self.last = now
            return
        delta = self.clock.ticks_diff(now, self.last)
        if delta <= 0:
            return
        if self.count >= len(self.buffer):
            self.full = True
            return
        self.buffer[self.count] = delta
        self.count += 1
        self.last = now

    def capture(self, pin, duration_ms, active_level=0, gap_us=20000):
        self.count = 0
        self.started = False
        self.full = False
        self.active_level = active_level
        self.pin = pin
        start = self.clock.ticks_ms()
        complete = False
        try:
            pin.irq(handler=self._edge, trigger=pin.IRQ_RISING | pin.IRQ_FALLING, hard=True)
            while self.clock.ticks_diff(self.clock.ticks_ms(), start) < duration_ms:
                if self.full:
                    break
                # A frame must end at the inactive level. Its final idle gap is
                # deliberately excluded from the saved waveform.
                if self.count >= 3 and pin.value() != active_level and self.clock.ticks_diff(self.clock.ticks_us(), self.last) >= gap_us:
                    complete = True
                    break
                self.clock.sleep_ms(1)
        finally:
            pin.irq(handler=None)
            self.pin = None
        if not self.started:
            return {"status": "timeout", "pulses_us": [], "truncated": False}
        return {"status": "captured" if complete else "partial", "pulses_us": list(self.buffer[:self.count]),
                "truncated": not complete, "overflow": self.full}

    def stop(self):
        if self.pin is not None:
            self.pin.irq(handler=None)
            self.pin = None
