"""Independent, bounded backend caches. Tk only checks deadlines/revisions."""
import threading
import time
from concurrent.futures import ThreadPoolExecutor


class BackendCache:
    def __init__(self, providers, changed, *, clock=time.monotonic):
        self.providers = providers  # name -> (callable, TTL seconds)
        self.changed, self.clock = changed, clock
        self._lock = threading.RLock()
        self._values = {}
        self._next = {name: 0.0 for name in providers}
        self._pending = set()
        self._again = set()
        self._failures = {}
        self._closed = False
        # Network subprocesses cannot stall system metadata or local UI state.
        self._network = ThreadPoolExecutor(max_workers=1, thread_name_prefix="osyn-network-cache")
        self._system = ThreadPoolExecutor(max_workers=1, thread_name_prefix="osyn-system-cache")

    def schedule_due(self):
        with self._lock:
            if self._closed:
                return
            now = self.clock()
            for name, (loader, ttl) in self.providers.items():
                if name in self._pending or now < self._next[name]:
                    continue
                self._pending.add(name)
                executor = self._network if name == "network" else self._system
                executor.submit(self._load, name, loader, ttl)

    def invalidate(self, name):
        with self._lock:
            if name not in self.providers or self._closed:
                return
            self._next[name] = 0
            if name in self._pending:
                self._again.add(name)
        self.schedule_due()

    def _load(self, name, loader, ttl):
        try:
            value = dict(loader())
            failed = False
        except Exception as error:
            value = {"status": "UNAVAILABLE", "error": {"type": type(error).__name__, "message": str(error)[:200]}}
            failed = True
        with self._lock:
            if self._closed:
                self._pending.discard(name)
                return
            changed = self._values.get(name) != value
            self._values[name] = value
            self._failures[name] = min(4, self._failures.get(name, 0) + 1) if failed else 0
            delay = max(ttl, min(120, 5 * 2 ** self._failures[name])) if failed else ttl
            self._next[name] = 0 if name in self._again else self.clock() + delay
            self._again.discard(name)
            self._pending.remove(name)
        if changed:
            self.changed(name)
        self.schedule_due()

    def snapshot(self):
        with self._lock:
            return dict(self._values)  # Payloads are replaced, never mutated.

    def close(self):
        with self._lock:
            self._closed = True
        self._network.shutdown(wait=True, cancel_futures=True)
        self._system.shutdown(wait=True, cancel_futures=True)
