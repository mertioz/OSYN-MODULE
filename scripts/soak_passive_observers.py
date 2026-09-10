"""Deterministic long observation soak; no real port or production library.

Virtual time advances through full NEC signals, glitches, host queue absence,
repeat aggregation and private SQLite retention. Reports memory/storage bounds.
"""
import argparse
import gc
import json
import sys
import tempfile
import time
import tracemalloc
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.captures.passive import PassiveDecoder
from app.captures.store import CaptureStore
from app.tools.observers import ObservationBuffer
from firmware.pico_controller.osyn_controller.observer import EdgeObserver
from tests.test_capture_firmware import Clock, Pin
from tests.test_passive_workflow import emit


def run(frames):
    clock, pin = Clock(), Pin(13)
    observer = EdgeObserver(None, clock, pin)
    observer.start()
    decoder = PassiveDecoder()
    with tempfile.TemporaryDirectory() as directory:
        store = CaptureStore(Path(directory) / "soak.sqlite")
        store.HISTORY_LIMIT = 32
        buffer = ObservationBuffer(lambda c, n: store.observe(c, count=n), clock=lambda: clock.now / 1e6)
        tracemalloc.start()
        start = time.monotonic()
        baseline = None
        valid = 0
        for index in range(frames):
            emit(observer, pin, clock)
            # A disconnected host never stops the Pico and cannot grow its queue.
            if index % 200 < 190:
                for event in observer.poll()["events"]:
                    capture = decoder.decode("infrared", event)
                    if capture:
                        valid += event.get("count", 1)
                        buffer.add(capture, event.get("count", 1))
            if index == 1000:
                gc.collect()
                baseline = tracemalloc.get_traced_memory()[0]
        buffer.flush(force=True)
        gc.collect()
        current, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        growth = current - (baseline or current)
        assert growth < 512000, growth
        assert len(observer.frames) <= 8
        assert len(buffer.pending) <= 64
        assert len(store.recent()) <= 32
        assert buffer.writes < frames / 10
        return {"status": "PASS", "frames": frames, "decoded": valid, "virtual_hours": round(clock.now / 3.6e9, 3),
                "elapsed_seconds": round(time.monotonic() - start, 2), "python_growth_bytes_after_warmup": growth,
                "python_peak_bytes": peak, "database_bytes": store.path.stat().st_size, "database_writes": buffer.writes,
                "dropped_while_host_absent": observer.dropped, "ring_capacity": len(observer.durations), "queued": len(observer.frames)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--frames", type=int, default=100000)
    args = parser.parse_args()
    if not 2000 <= args.frames <= 1000000:
        parser.error("frames must be between 2000 and 1000000")
    print(json.dumps(run(args.frames), indent=2))
