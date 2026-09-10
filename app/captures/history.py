"""Bounded observation index over the existing private capture library."""
import hashlib
import json
import uuid
from contextlib import closing
from dataclasses import replace

from app.captures.models import Capture, ToolKind


def observation_key(capture):
    uid = capture.raw.get("uid") or capture.raw.get("rom")
    if uid:
        identity = str(uid).upper()
    elif capture.kind in {ToolKind.INFRARED, ToolKind.SUBGHZ}:
        decoded = capture.decoded
        identity = ([decoded.get("address"), decoded.get("command")] if decoded.get("command")
                    else [round(p / 100) for p in capture.raw.get("pulses_us", ())])
        if capture.raw.get("activity"):
            identity = ["activity", capture.hardware.get("device"), capture.created_at[:16]]
    else:
        identity = capture.identifier  # No inferred identity without evidence.
    value = [capture.kind.value, capture.protocol, capture.raw.get("frequency_hz"), identity]
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def changed_memory(previous, current):
    for name in ("blocks", "pages", "memory_blocks"):
        old, new = previous.raw.get(name), current.raw.get(name)
        if old and new and (len(old) != len(new) or any(a is not None and b is not None and a != b for a, b in zip(old, new))):
            return True
    # Redacted trailers keep keys in the private credential map. A changed
    # recovered key is a changed dump even when all visible data bytes agree.
    prior = previous.decoded.get("credentials", {})
    for sector, pair in current.decoded.get("credentials", {}).items():
        for slot, value in pair.items():
            old = prior.get(sector, {}).get(slot)
            if old is not None and old.upper() != value.upper():
                return True
    return False


def richness(capture):
    return sum(sum(x is not None for x in capture.raw.get(key, ())) for key in ("blocks", "pages", "memory_blocks"))


class HistoryMixin:
    HISTORY_LIMIT = 500  # per tool; manually saved/imported entries not rotated

    @staticmethod
    def _history_schema(db):
        db.execute("CREATE TABLE IF NOT EXISTS observations (id TEXT PRIMARY KEY, logical_key TEXT NOT NULL, kind TEXT NOT NULL, first_seen TEXT NOT NULL, last_seen TEXT NOT NULL, count INTEGER NOT NULL, timestamps TEXT NOT NULL)")
        db.execute("CREATE INDEX IF NOT EXISTS observation_identity ON observations(logical_key, last_seen DESC)")

    def observe(self, capture, *, sighting=True, count=1):
        logical = observation_key(capture)
        with self._lock, closing(self._connect()) as db, db:
            self._history_schema(db)
            row = db.execute("SELECT o.id,o.first_seen,o.last_seen,o.count,o.timestamps,c.payload FROM observations o JOIN captures c ON c.id=o.id WHERE logical_key=? ORDER BY last_seen DESC,o.rowid DESC LIMIT 1", (logical,)).fetchone()
            stamp = capture.created_at
            previous = Capture.decode(bytes(row[5])) if row else None
            if previous and changed_memory(previous, capture):
                row = previous = None
                capture = replace(capture, identifier=uuid.uuid4().hex)
            if row:
                capture = replace(capture, identifier=row[0], title=previous.title, notes=previous.notes)
                timestamps = json.loads(row[4])
                if sighting:
                    timestamps = (timestamps + [stamp])[-32:]
                first, last, total = row[1], stamp if sighting else row[2], row[3] + (count if sighting else 0)
                if capture.raw.get("activity"):
                    before, after = previous.raw, capture.raw
                    duration = before["duration_ms"] + after["duration_ms"]
                    capture = replace(capture, raw={**after,
                        "rssi_peak_dbm": max(before["rssi_peak_dbm"], after["rssi_peak_dbm"]),
                        "rssi_average_dbm": (before["rssi_average_dbm"] * before["duration_ms"] + after["rssi_average_dbm"] * after["duration_ms"]) / duration,
                        "duration_ms": min(86400000, duration)})
            else:
                first = last = stamp
                total, timestamps = max(1, count), [stamp]
            observation = {"first_seen": first, "last_seen": last, "count": total, "timestamps": timestamps}
            capture = replace(capture, decoded={**capture.decoded, "observation": observation})
            # A new identification/shorter read cannot erase an older full dump.
            stored = (replace(previous, decoded={**previous.decoded, "observation": observation})
                      if previous and richness(previous) > richness(capture) else capture)
            db.execute("INSERT INTO captures VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(id) DO UPDATE SET title=excluded.title,kind=excluded.kind,protocol=excluded.protocol,payload=excluded.payload",
                       (stored.identifier, stored.created_at, stored.title, stored.kind.value, stored.protocol, stored.encode()))
            db.execute("INSERT OR REPLACE INTO observations VALUES (?,?,?,?,?,?,?)",
                       (stored.identifier, logical, stored.kind.value, first, last, total, json.dumps(timestamps)))
            expired = db.execute("SELECT id FROM observations WHERE kind=? ORDER BY last_seen DESC,id LIMIT -1 OFFSET ?", (stored.kind.value, self.HISTORY_LIMIT)).fetchall()
            db.executemany("DELETE FROM captures WHERE id=?", expired)
            db.executemany("DELETE FROM observations WHERE id=?", expired)
            return capture

    def recent(self, kind=None, limit=30):
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("limite d’historique invalide")
        with self._lock, closing(self._connect()) as db:
            self._history_schema(db)
            kinds = ("rfid", "lf") if kind == "rfid" else (str(kind),) if kind else ()
            where = " WHERE c.kind IN (" + ",".join("?" for _ in kinds) + ")" if kinds else ""
            rows = db.execute("SELECT c.payload,COALESCE(o.last_seen,c.created_at) FROM captures c LEFT JOIN observations o ON o.id=c.id" + where + " ORDER BY 2 DESC,c.id LIMIT ?", (*kinds, limit)).fetchall()
        result = []
        for payload, last in rows:
            capture = Capture.decode(bytes(payload))
            result.append({**capture.summary(), "last_seen": last, "state": capture.state.value,
                           "uid": str(capture.raw.get("uid") or capture.raw.get("rom") or "")[:64] or None,
                           "address": capture.decoded.get("address"), "command": capture.decoded.get("command"),
                           "count": capture.decoded.get("observation", {}).get("count", 1)})
        return tuple(result)
