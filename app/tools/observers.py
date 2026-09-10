"""Appliance passive services. No Tk loop, background TX or idle job history."""
import copy
import threading
import time
from collections import OrderedDict
from dataclasses import replace

from app.captures.history import observation_key
from app.captures.passive import PassiveDecoder


class ObservationBuffer:
    """Persist first event immediately, aggregate repeats for 30 seconds."""
    def __init__(self, sink, clock=time.monotonic, limit=64):
        self.sink, self.clock, self.limit = sink, clock, limit
        self.pending = OrderedDict()
        self.writes = 0

    def add(self, capture, count=1):
        if type(count) is not int or not 1 <= count <= 65535:
            raise ValueError("compte d’observations invalide")
        key = observation_key(capture)
        now = self.clock()
        row = self.pending.get(key)
        if row is None:
            self.sink(capture, count)
            self.writes += 1
            self.pending[key] = [capture, 0, now]
        else:
            if capture.raw.get("activity") and row[1]:
                before, after = row[0].raw, capture.raw
                duration = before["duration_ms"] + after["duration_ms"]
                capture = replace(capture, raw={**after, "duration_ms": min(86400000, duration),
                    "rssi_peak_dbm": max(before["rssi_peak_dbm"], after["rssi_peak_dbm"]),
                    "rssi_average_dbm": (before["rssi_average_dbm"] * before["duration_ms"] + after["rssi_average_dbm"] * after["duration_ms"]) / duration})
            # Keep the full NEC command waveform while counting short repeats.
            if capture.decoded.get("repeat"):
                capture = replace(row[0], created_at=capture.created_at,
                                  decoded={**row[0].decoded, "last_was_repeat": True})
            row[0], row[1] = capture, row[1] + count
            self.pending.move_to_end(key)
        while len(self.pending) > self.limit:
            _, oldest = self.pending.popitem(last=False)
            self._write(oldest)
        self.flush()
        return self.pending[key][1]

    def _write(self, row):
        if row[1]:
            self.sink(row[0], row[1])
            self.writes += 1
            row[1] = 0
        row[2] = self.clock()

    def flush(self, force=False):
        for row in self.pending.values():
            if force or self.clock() - row[2] >= 30:
                self._write(row)


class ObserverService:
    """Each backend has independent backoff; a failed radio never gates IR.

    A future installed high-band receiver registers its own poll callable and
    source name. No default callable or synthetic event exists for absent E07.
    """
    def __init__(self, runtime, pico, sink, *, enabled=False, paused=lambda: False, clock=time.monotonic, backends=None, profiles=None, on_observation=None):
        self.runtime, self.pico, self.enabled, self.paused, self.clock = runtime, pico, enabled, paused, clock
        self.backends = backends if backends is not None else {kind: lambda k=kind: pico.observe(k) for kind in ("infrared", "subghz")}
        self._state = {name: {"state": "UNAVAILABLE", "message": "En attente du Pico"} for name in self.backends}
        if "e07" not in self.backends:
            self._state["e07"] = {"state": "NOT INSTALLED", "message": "E07 · non installé"}
        self._next = {name: 0 for name in self.backends}
        self._failures = {name: 0 for name in self.backends}
        from app.captures.radio_profiles import WATCH_433
        self._decoders = {name: PassiveDecoder((profiles or {}).get(name, WATCH_433)) for name in self.backends}
        self.buffer = ObservationBuffer(sink, clock)
        self.on_observation = on_observation
        self._stop = threading.Event()
        self._lock = threading.RLock()
        self._thread = None
        self._paused = False

    def start(self):
        if self.enabled and self._thread is None:
            self._thread = threading.Thread(target=self._run, name="osyn-passive", daemon=True)
            self._thread.start()

    def link_ready(self):
        """A new successful handshake wakes IR once, without speeding RF retries."""
        if "infrared" in self._next:
            self._next["infrared"] = 0
            self._failures["infrared"] = 0

    def _set(self, name, **state):
        with self._lock:
            changed = self._state.get(name) != state
            self._state[name] = state
        if changed:
            self.runtime.events_bus.changed("tools")

    def snapshot(self):
        with self._lock:
            return copy.deepcopy(self._state)

    def tick(self):
        if not self.enabled or self._stop.is_set():
            return
        # Foreground work has priority; shared resource reservation closes races.
        if self.runtime.jobs_manager.has_active_resources(("pico", "usb")):
            return
        with self.runtime.jobs_manager.background_resources("passive-observers", ("pico", "usb")) as acquired:
            if not acquired:
                return
            if self.paused():
                if not self._paused:
                    self.pico.stop_observers()
                    self.buffer.flush(force=True)
                    self._paused = True
                for name in self.backends:
                    self._set(name, state="PAUSED", message="Observation suspendue · Maintenance")
                return
            if self._paused:
                self._next = {name: 0 for name in self.backends}
                self._paused = False
            for name, poll in self.backends.items():
                if self._stop.is_set() or self.clock() < self._next[name]:
                    continue
                try:
                    result = poll()
                    if result.get("receiving") is not True:
                        self._set(name, state="PAUSED", message="Réception temporairement suspendue")
                    else:
                        self._set(name, state="RUNNING", message="Écoute passive active", dropped=result.get("dropped", 0))
                    events = result.get("events", ())
                    activity = result.get("activity", ())
                    if not isinstance(events, (list, tuple)) or not isinstance(activity, (list, tuple)) or len(events) > 4 or len(activity) > 4:
                        raise ValueError("file d’observation invalide")
                    for event in (*events, *activity):
                        capture = self._decoders[name].decode("infrared" if name == "infrared" else "subghz", event, source=name)
                        if capture is not None:
                            pending = self.buffer.add(capture, event.get("count", 1))
                            if self.on_observation is not None:
                                self.on_observation(capture, pending)
                    self._failures[name] = 0
                    self._next[name] = self.clock() + 1
                except Exception as error:
                    self._failures[name] += 1
                    delay = min(60, 2 ** min(self._failures[name], 6))
                    self._next[name] = self.clock() + delay
                    code = getattr(error, "code", type(error).__name__)
                    self._set(name, state="UNAVAILABLE", message=str(error)[:180], error=code)
        self.buffer.flush()

    def _run(self):
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception as error:
                # Storage/ownership errors are surfaced, not printed in a loop.
                for name in self.backends:
                    self._set(name, state="UNAVAILABLE", message=str(error)[:180])
                self._stop.wait(5)
            self._stop.wait(0.5)

    def close(self):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=12)
        try:
            self.buffer.flush(force=True)
        except Exception:
            import logging
            logging.getLogger("osyn.observers").warning("Derniers agrégats non enregistrés · stockage indisponible")
        try:
            with self.runtime.jobs_manager.background_resources("passive-observers", ("pico", "usb")) as acquired:
                if acquired:
                    self.pico.stop_observers()
        except Exception:
            pass  # Unplugged hardware is already unreachable; TX was never enabled.
