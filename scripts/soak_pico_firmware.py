"""Run with mpremote in Maintenance: real MicroPython, synthetic pins only."""
import gc
import json
from osyn_controller.observer import EdgeObserver


class Clock:
    now = 0

    def ticks_us(self):
        return self.now

    def ticks_ms(self):
        return self.now // 1000

    def ticks_diff(self, a, b):
        return a - b


class Pin:
    IRQ_RISING, IRQ_FALLING = 1, 2
    level = 1
    handler = None

    def value(self):
        return self.level

    def irq(self, handler=None, **kwargs):
        self.handler = handler

    def toggle(self):
        self.level = 1 - self.level
        if self.handler:
            self.handler(self)


def main():
    clock, pin = Clock(), Pin()
    observer = EdgeObserver(None, clock, pin)
    observer.start()
    pulses = [9000, 4500]
    for value in (0x10, 0xEF, 0x34, 0xCB):
        for bit in range(8):
            pulses.extend((560, 1690 if value & (1 << bit) else 560))
    pulses.append(560)
    baseline = 0
    for index in range(5000):
        clock.now += 25000
        pin.toggle()
        for duration in pulses:
            clock.now += duration
            pin.toggle()
        clock.now += 21000
        observer.service()
        if index == 999:
            gc.collect()
            baseline = gc.mem_free()
    gc.collect()
    final = gc.mem_free()
    assert len(observer.frames) == 1
    assert observer.frames[0]["count"] == 5000
    assert observer.dropped == 0
    assert final >= baseline - 4096
    print(json.dumps({"status": "PASS", "frames": 5000, "synthetic_pins": True,
        "pico_free_after_warmup": baseline, "pico_free_final": final,
        "queue_entries": len(observer.frames), "observations_counted": observer.frames[0]["count"]}))
    observer.stop()


main()
