"""Validate observer frames, decode outside IRQ, keep honest raw fallbacks."""
import math
from dataclasses import replace
from datetime import datetime, timedelta, timezone

from app.captures.analysis import analyze, decode_nec, validate_pulses
from app.captures.models import Capture, ToolKind
from app.captures.radio_profiles import WATCH_433


def validate_activity(raw):
    for key, low, high in (("rssi_peak_dbm", -150, 10), ("rssi_average_dbm", -150, 10), ("duration_ms", 1, 86400000)):
        value = raw.get(key)
        if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
            raise ValueError("observation RSSI invalide")
    if raw.get("pulses_us"):
        raise ValueError("une observation RSSI ne contient pas de fausse trame")


class PassiveDecoder:
    def __init__(self, profile=WATCH_433):
        self.last_nec = None
        self.profile = profile

    def decode(self, kind, event, *, source="Pico"):
        kind = ToolKind(kind)
        age = event.get("age_ms", 0)
        if type(age) is not int or not 0 <= age <= 86400000:
            raise ValueError("âge de trame invalide")
        stamp = datetime.now(timezone.utc) - timedelta(milliseconds=age)
        hardware = {"backend": "osyn-pico", "device": source, "observer": True}
        if kind is ToolKind.SUBGHZ and event.get("activity") is True:
            raw = {key: event[key] for key in ("activity", "rssi_peak_dbm", "rssi_average_dbm", "duration_ms")}
            raw.update(frequency_hz=self.profile.frequency_hz, modulation=self.profile.modulation, truncated=True)
            validate_activity(raw)
            return analyze(Capture(kind, "RF activity", raw, title=f"{self.profile.frequency_hz / 1e6:g} MHz · activité", hardware=hardware, created_at=stamp.isoformat()))
        values = validate_pulses(event.get("pulses_us"))
        nec = decode_nec(values) if kind is ToolKind.INFRARED else {}
        if event.get("truncated") is not False or len(values) % 2 != 1 or min(values) < 80 or sum(values) < 2000 or (len(values) < 7 and not nec):
            return None
        raw = {"pulses_us": values, "truncated": False}
        raw.update({"carrier_hz": 38000, "carrier_assumed": True} if kind is ToolKind.INFRARED else {"frequency_hz": self.profile.frequency_hz, "modulation": self.profile.modulation})
        capture = analyze(Capture(kind, "IR inconnu" if kind is ToolKind.INFRARED else "OOK inconnu", raw, hardware=hardware, created_at=stamp.isoformat()))
        decoded = dict(capture.decoded)
        if nec.get("repeat") and self.last_nec is not None:
            old_stamp, old = self.last_nec
            if 0 <= (stamp - old_stamp).total_seconds() <= 0.3:
                decoded.update(address=old.get("address"), command=old.get("command"), protocol=old.get("protocol"), repeat=True)
                self.last_nec = (stamp, old)
        elif nec:
            self.last_nec = (stamp, nec)
        protocol = decoded.get("protocol") or capture.protocol
        return replace(capture, protocol=protocol, title=protocol, decoded=decoded)
