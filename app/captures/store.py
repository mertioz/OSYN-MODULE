from __future__ import annotations

import os
import sqlite3
import threading
from contextlib import closing
from pathlib import Path

from app.captures.models import Capture, MAX_CAPTURE_BYTES
from app.captures.history import HistoryMixin


class CaptureStore(HistoryMixin):
    """Bounded indexed library; raw data never enters runtime logs or events.

    Open lazily on a worker. SQLite transactions preserve the previous capture
    on a failed save. No database or file access is needed to render a screen.
    """

    def __init__(self, path: Path | str | None = None):
        self.path = Path(path).expanduser() if path else Path.home() / ".local/share/osyn/captures.sqlite"
        self._lock = threading.RLock()

    def _connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        connection = sqlite3.connect(self.path, timeout=2)
        try:
            os.chmod(self.path, 0o600)
            connection.execute("CREATE TABLE IF NOT EXISTS captures (id TEXT PRIMARY KEY, created_at TEXT NOT NULL, title TEXT NOT NULL, kind TEXT NOT NULL, protocol TEXT NOT NULL, payload BLOB NOT NULL)")
            connection.execute("CREATE INDEX IF NOT EXISTS capture_date ON captures(created_at DESC, id)")
        except BaseException:
            connection.close()
            raise
        return connection

    def save(self, capture: Capture) -> None:
        payload = capture.encode()
        with self._lock, closing(self._connect()) as db:
            try:
                db.execute("INSERT INTO captures VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(id) DO UPDATE SET title=excluded.title, kind=excluded.kind, protocol=excluded.protocol, payload=excluded.payload",
                           (capture.identifier, capture.created_at, capture.title, capture.kind.value, capture.protocol, payload))
                db.commit()
            finally:
                db.close()

    def load(self, identifier: str) -> Capture:
        with self._lock, closing(self._connect()) as db:
            try:
                row = db.execute("SELECT payload FROM captures WHERE id=?", (identifier,)).fetchone()
            finally:
                db.close()
        if row is None:
            raise ValueError("capture introuvable")
        return Capture.decode(bytes(row[0]))

    def list(self, offset: int = 0, limit: int = 30) -> tuple[dict[str, str], ...]:
        if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("page de bibliothèque invalide")
        with self._lock, closing(self._connect()) as db:
            try:
                rows = db.execute("SELECT id, created_at, title, kind, protocol FROM captures ORDER BY created_at DESC, id LIMIT ? OFFSET ?", (limit, offset)).fetchall()
            finally:
                db.close()
        return tuple(dict(zip(("id", "created_at", "title", "kind", "protocol"), row)) for row in rows)


def read_capture_file(path: Path | str) -> Capture:
    target = Path(path)
    with target.open("rb") as stream:
        data = stream.read(MAX_CAPTURE_BYTES + 1)
    if target.suffix.casefold() in {".bin", ".eml"}:
        from app.captures.formats import import_mifare
        return import_mifare(data, target.suffix.casefold(), target.stem)
    return Capture.decode(data)


def export_capture(capture: Capture, path: Path | str, *, overwrite: bool = False) -> None:
    """Create an export exclusively unless replacement was explicitly confirmed."""
    from app.captures.formats import export_mifare
    target = Path(path)
    data = (export_mifare(capture, target.suffix.casefold())
            if target.suffix.casefold() in {".bin", ".eml"} else capture.encode())
    # Write a private temporary peer, then publish without clobbering by default.
    import tempfile
    handle, name = tempfile.mkstemp(prefix=".osyn-export-", dir=target.parent)
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        if overwrite:
            os.replace(name, target)
        else:
            os.link(name, target)
    finally:
        Path(name).unlink(missing_ok=True)
