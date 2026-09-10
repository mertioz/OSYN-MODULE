from __future__ import annotations

import queue
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from app.ui.viewmodels import UISnapshot


SnapshotLoader = Callable[[], UISnapshot]


@dataclass(frozen=True, slots=True)
class RefreshResult:
    snapshot: UISnapshot | None
    error: str | None
    duration_ms: int

    @property
    def succeeded(self) -> bool:
        return self.snapshot is not None and self.error is None


@dataclass(frozen=True, slots=True)
class SnapshotDiff:
    changed: frozenset[str]

    def has_any(self, *fields: str) -> bool:
        return bool(self.changed.intersection(fields))


def diff_snapshots(previous: UISnapshot | None, current: UISnapshot) -> SnapshotDiff:
    if previous is None:
        return SnapshotDiff(
            frozenset(current.__dataclass_fields__.keys())
        )
    changed = frozenset(
        name
        for name in current.__dataclass_fields__
        if getattr(previous, name) != getattr(current, name)
    )
    return SnapshotDiff(changed)


class RefreshController:
    """Runs at most one data refresh away from Tk's main thread."""

    def __init__(
        self,
        loader: SnapshotLoader,
        *,
        invalidator: Callable[[], None] | None = None,
        revision: Callable[[], object] | None = None,
        event_handler: Callable | None = None,
    ) -> None:
        if not callable(loader):
            raise TypeError("loader doit etre appelable")
        self._loader = loader
        self._invalidator = invalidator
        self._revision = revision
        self._last_revision = object()
        self.event_handler = event_handler
        self.cache_only = revision is not None
        self._executor = ThreadPoolExecutor(
            max_workers=1,
            thread_name_prefix="osyn-ui-refresh",
        )
        self._results: queue.Queue[RefreshResult] = queue.Queue(maxsize=1)
        self._lock = threading.Lock()
        self._pending = False
        self._rerun_requested = False
        self._closed = False

    @property
    def pending(self) -> bool:
        with self._lock:
            return self._pending

    @property
    def closed(self) -> bool:
        with self._lock:
            return self._closed

    def request_refresh(self, *, invalidate: bool = False, rerun: bool = False) -> bool:
        if invalidate and self._invalidator is not None:
            self._invalidator()
        with self._lock:
            if self._closed:
                return False
            if self._pending:
                if invalidate or rerun:
                    self._rerun_requested = True
                return False
            if not invalidate and self._revision is not None and self._revision() == self._last_revision:
                return False
            self._pending = True
        try:
            self._executor.submit(self._load)
        except RuntimeError:
            with self._lock:
                self._pending = False
            return False
        return True

    def poll(self) -> RefreshResult | None:
        try:
            return self._results.get_nowait()
        except queue.Empty:
            return None

    def _load(self) -> None:
        started = time.monotonic()
        revision = self._revision() if self._revision is not None else None
        snapshot: UISnapshot | None = None
        error: str | None = None
        try:
            snapshot = self._loader()
            if not isinstance(snapshot, UISnapshot):
                raise TypeError("le provider UI doit retourner UISnapshot")
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
        result = RefreshResult(
            snapshot=snapshot,
            error=error,
            duration_ms=max(0, round((time.monotonic() - started) * 1000)),
        )
        try:
            self._results.put_nowait(result)
        except queue.Full:
            try:
                self._results.get_nowait()
            except queue.Empty:
                pass
            self._results.put_nowait(result)
        finally:
            rerun = False
            with self._lock:
                self._pending = False
                if error is None and self._revision is not None:
                    self._last_revision = revision
                if self._rerun_requested and not self._closed:
                    self._rerun_requested = False
                    rerun = True
            if rerun:
                self.request_refresh()

    def close(self, *, wait: bool = True) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
        self._executor.shutdown(wait=wait, cancel_futures=True)

    def __enter__(self) -> RefreshController:
        return self

    def __exit__(self, *_args: object) -> None:
        self.close()
