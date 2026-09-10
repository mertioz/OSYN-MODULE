"""Continuous edge ring: hard IRQ only writes preallocated scalar storage.

The server drains outside IRQ every 10 ms. USB pulls at most four frames;
unplugging the host leaves RX running and the queue bounded.
"""
from array import array


class EdgeObserver:
    CAPACITY = 2048
    QUEUE_LIMIT = 8

    def __init__(self, machine, clock, pin, active_level=0, gap_us=20000):
        self.machine, self.clock, self.pin = machine, clock, pin
        self.active_level, self.gap_us = active_level, gap_us
        self.durations = array("I", [0] * self.CAPACITY)
        self.levels = bytearray(self.CAPACITY)
        self.read_index = self.write_index = 0
        self.last = clock.ticks_us()
        self.overflow = False
        self.dropped = 0
        self.enabled = False
        self.frame = []
        self.frames = []
        self.level = 1 - active_level
        self.frame_start = None
        self.discarding = False

    def _edge(self, pin):
        now = self.clock.ticks_us()
        next_index = (self.write_index + 1) & 2047
        if next_index == self.read_index:
            self.overflow = True
        else:
            delta = self.clock.ticks_diff(now, self.last)
            self.durations[self.write_index] = max(0, delta)
            self.levels[self.write_index] = pin.value()
            self.write_index = next_index
        self.last = now

    def start(self):
        if not self.enabled:
            self.read_index = self.write_index = 0
            self.frame = []
            self.frame_start = None
            self.last = self.clock.ticks_us()
            self.level = 1 - self.active_level
            self.overflow = False
            self.enabled = True
            self.pin.irq(handler=self._edge, trigger=self.pin.IRQ_RISING | self.pin.IRQ_FALLING, hard=True)

    def stop(self):
        self.pin.irq(handler=None)
        self.enabled = False
        self.frame = []
        self.frame_start = None
        self.frames = []
        self.read_index = self.write_index

    def _finish(self):
        if self.frame_start is None:
            return
        if self.frame and len(self.frame) % 2 == 1 and len(self.frame) <= 1023 and all(80 <= d <= 30000 for d in self.frame) and 2000 <= sum(self.frame) <= 200000:
            now = self.clock.ticks_ms()
            previous = self.frames[-1] if self.frames else None
            if previous and self.clock.ticks_diff(now, previous["captured_ms"]) < 300 and previous.get("count", 1) < 65535:
                old = previous["pulses_us"]
                same = len(old) == len(self.frame) and all(abs(a - b) <= max(a, b) * 0.20 for a, b in zip(old, self.frame))
                repeat = (self.active_level == 0 and len(self.frame) == 3 and
                          all(abs(a - b) <= b * 0.30 for a, b in zip(self.frame, (9000, 2250, 560))) and
                          len(old) >= 67 and abs(old[0] - 9000) < 2700 and abs(old[1] - 4500) < 1350)
                if same or repeat:
                    # Retain the full command while a remote sends short NEC
                    # repeats. Coalescing occurs outside IRQ, before USB drains.
                    previous["count"] = previous.get("count", 1) + 1
                    previous["captured_ms"] = now
                    self.frame = []
                    self.frame_start = None
                    return
            if len(self.frames) >= self.QUEUE_LIMIT:
                removed = self.frames.pop(0)
                self.dropped = min(65535, self.dropped + removed.get("count", 1))
            self.frames.append({"pulses_us": self.frame, "truncated": False,
                                "captured_ms": now, "count": 1})
        self.frame = []
        self.frame_start = None

    def service(self):
        if not self.enabled:
            return
        if self.read_index == self.write_index and self.frame_start is None:
            return
        if self.overflow:
            # Lost edges invalidate the whole frame, never a plausible fragment.
            self.stop()
            self.dropped = min(65535, self.dropped + 1)
            self.start()
            return
        for _ in range(self.CAPACITY):
            if self.read_index == self.write_index:
                break
            delta = self.durations[self.read_index]
            level = self.levels[self.read_index]
            self.read_index = (self.read_index + 1) & 2047
            if delta >= self.gap_us and self.level != self.active_level:
                self._finish()
                self.discarding = False
            elif self.frame_start is not None:
                self.frame.append(delta)
                if len(self.frame) > 1023:
                    self.frame = []
                    self.frame_start = None
                    self.discarding = True
            if self.frame_start is None and level == self.active_level and not self.discarding:
                self.frame_start = self.clock.ticks_us()
                self.frame = []
            self.level = level
        if self.read_index == self.write_index and self.level != self.active_level and self.clock.ticks_diff(self.clock.ticks_us(), self.last) >= self.gap_us:
            self._finish()

    def poll(self):
        self.service()
        result = []
        pulse_count = 0
        while self.frames and len(result) < 4:
            count = len(self.frames[0]["pulses_us"])
            if pulse_count + count > 1600:
                break  # Keep every JSONL reply below 16 KiB, including metadata.
            result.append(self.frames.pop(0))
            pulse_count += count
        for event in result:
            event["age_ms"] = max(0, self.clock.ticks_diff(self.clock.ticks_ms(), event["captured_ms"]))
        return {"receiving": self.enabled, "events": result, "dropped": self.dropped,
                "queued": len(self.frames)}


class ActivityDetector:
    """RSSI hysteresis with 3-sample debounce and bounded 10s aggregates."""
    def __init__(self):
        self.start = None
        self.count = 0
        self.total = 0
        self.peak = -150

    def sample(self, rssi, now, diff):
        if rssi >= (-82 if self.start is not None else -75):
            if self.start is None:
                self.start = now
            self.count += 1
            self.total += rssi
            self.peak = max(self.peak, rssi)
            if diff(now, self.start) < 10000:
                return None
        if self.start is None:
            return None
        result = None
        if self.count >= 3:
            result = {"activity": True, "rssi_peak_dbm": self.peak,
                      "rssi_average_dbm": self.total / self.count,
                      "duration_ms": max(1, diff(now, self.start)), "samples": self.count,
                      "confidence": "rssi_threshold", "captured_ms": now}
        self.__init__()
        return result
