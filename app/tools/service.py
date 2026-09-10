from __future__ import annotations

import copy
import threading
from collections import OrderedDict
from dataclasses import replace

from app.captures.analysis import analyze, compare
from app.captures.models import Capture, ToolKind, bounded_text
from app.captures.store import CaptureStore, export_capture, read_capture_file
from app.tools.keys import COMMON_KEYS, load_keys
from app.tools.dictionaries import DictionaryStore, DEFAULT
from app.tools.models import TOOLS, ToolError
from app.runtime.jobs import JobNotFoundError


class ToolsService:
    """One workspace, existing runtime workers, no data-bearing job results."""

    def __init__(self, runtime, pico, proxmark, *, store=None, dictionaries=None):
        self.runtime = runtime
        self.pico = pico
        self.proxmark = proxmark
        self.store = store or CaptureStore()
        self.dictionaries = dictionaries or DictionaryStore()
        self._dictionary_rows = [DEFAULT.summary()]
        self._dictionary_selected = DEFAULT.identifier
        self._plan = None
        self._plan_revision = 0
        self._restore_result = None
        self._lock = threading.RLock()
        self._captures: dict[str, Capture] = {}
        self._library = ()
        self._library_offset = 0
        self._library_loaded = False
        self._comparison = None
        self._opened = None
        self._opened_origin = "history"
        self._live_read = None
        self._open_revision = 0
        self._comparison_revision = 0
        self._revision = 0
        self._job_id = None
        self._recent = {}
        self.observers = None
        self._passive_records = OrderedDict()
        self._live_rows = OrderedDict()

    def snapshot(self):
        statuses = {tool.kind.value: (self.proxmark if tool.kind in {ToolKind.RFID, ToolKind.LF} else self.pico).status(tool.kind) for tool in TOOLS}
        with self._lock:
            job = self._job()
            return {"revision": self._revision, "statuses": statuses,
                    "dictionaries": copy.deepcopy(self._dictionary_rows), "dictionary_selected": self._dictionary_selected,
                    "restore_plan": self._plan.summary() if self._plan else None, "plan_revision": self._plan_revision,
                    "restore_result": copy.deepcopy(self._restore_result),
                    "captures": {key: value.to_dict() for key, value in self._captures.items()},
                    "library": copy.deepcopy(self._library), "library_offset": self._library_offset,
                    "library_loaded": self._library_loaded, "comparison": copy.deepcopy(self._comparison),
                    "recent": copy.deepcopy(self._recent),
                    "observers": self.observers.snapshot() if self.observers else {},
                    "opened": self._opened,
                    "opened_origin": self._opened_origin, "live_read": copy.deepcopy(self._live_read),
                    "open_revision": self._open_revision, "comparison_revision": self._comparison_revision,
                    "job": {"id": job.id, "state": job.state.value, "progress": job.progress.to_dict() if job.progress else None,
                            "message": str(job.error.message) if job.error else ""} if job else None}

    def _submit(self, name, function, resources=(), *, kind=None):
        with self._lock:
            previous = self._job()
            if previous and not previous.state.terminal:
                raise ToolError("TOOL_BUSY", "Une opération est en cours · attendez ou touchez Stop")
            def job(context):
                context.check_cancelled()
                function(context)
                # The runtime records only the operation name, never UID, keys,
                # capture bytes, filenames supplied by the user or comparisons.
                return {"operation": name}
            label = "tools." + name + ("." + ToolKind(kind).value if kind is not None else "")
            record = self.runtime.submit_job(label, job, resources=resources)
            self._job_id = record.id
            return record

    def _job(self):
        try:
            return self.runtime.jobs_manager.get(self._job_id) if self._job_id else None
        except JobNotFoundError:
            return None

    def cancel(self):
        with self._lock:
            return self.runtime.jobs_manager.cancel(self._job_id) if self._job_id else False

    def _publish(self, capture, *, opened=False, origin="history"):
        with self._lock:
            self._captures[capture.kind.value] = capture
            if opened:
                self._opened = capture.identifier
                self._opened_origin = origin
                self._live_read = None
                self._open_revision += 1
            self._revision += 1
        self.runtime.events_bus.changed("tools")

    def _remember(self, capture, *, sighting=False, opened=False, count=1, origin="history"):
        capture = self.store.observe(capture, sighting=sighting, count=count)
        self._publish(capture, opened=opened, origin=origin)
        self._refresh_recent()
        return capture

    def _refresh_recent(self):
        rows = {kind: self.store.recent(kind) for kind in ("rfid", "ibutton", "infrared", "subghz")}
        with self._lock:
            for kind in ("infrared", "subghz"):
                merged = {row["id"]: row for row in rows[kind]}
                for row in self._live_rows.values():
                    if row["kind"] == kind:
                        stored = merged.get(row["id"], row)
                        merged[row["id"]] = {**stored, "last_seen": row["last_seen"], "count": row["count"]}
                rows[kind] = tuple(sorted(merged.values(), key=lambda row: row["last_seen"], reverse=True)[:30])
            self._recent = rows
            self._revision += 1
        self.runtime.events_bus.changed("tools")

    def history(self):
        return self._submit("history", lambda context: self._refresh_recent())

    def record_passive(self, capture, count=1):
        from app.captures.history import observation_key
        saved = self.store.observe(capture, count=count)
        with self._lock:
            key = observation_key(capture)
            self._passive_records[key] = saved
            self._passive_records.move_to_end(key)
            while len(self._passive_records) > 64:
                self._passive_records.popitem(last=False)
            self._live_rows.pop(saved.identifier, None)
        # A background event never replaces the source being inspected/sent.
        self._refresh_recent()
        return saved

    def live_observation(self, capture, pending_count):
        """Present received repeats now; the storage batch still flushes at 30s."""
        from app.captures.history import observation_key
        with self._lock:
            saved = self._passive_records.get(observation_key(capture))
            if saved is None:
                return
            row = {**saved.summary(), "last_seen": capture.created_at, "state": saved.state.value,
                   "count": saved.decoded.get("observation", {}).get("count", 1) + pending_count,
                   "uid": None, "address": saved.decoded.get("address"), "command": saved.decoded.get("command")}
            self._live_rows[saved.identifier] = row
            self._live_rows.move_to_end(saved.identifier)
            while len(self._live_rows) > 64:
                self._live_rows.popitem(last=False)
            rows = [r for r in self._recent.get(saved.kind.value, ()) if r["id"] != saved.identifier]
            self._recent[saved.kind.value] = tuple([row, *rows][:30])
            self._revision += 1
        self.runtime.events_bus.changed("tools")

    def current(self, kind):
        with self._lock:
            value = self._captures.get(ToolKind(kind).value)
            if value is None:
                raise ToolError("NO_CAPTURE", "Ouvrez ou réalisez une capture")
            return Capture.from_dict(value.to_dict())

    def capture(self, kind, *, band="auto"):
        kind = ToolKind(kind)
        def operation(context):
            capture = self.proxmark.capture(kind, context, band=band) if kind in {ToolKind.RFID, ToolKind.LF} else self.pico.capture(kind, context)
            self._remember(capture, sighting=True, opened=True, origin="scan")
        return self._submit("capture", operation, ("proxmark", "usb") if kind in {ToolKind.RFID, ToolKind.LF} else ("pico", "usb", kind.value), kind=kind)

    def analyze(self, kind):
        """Offline only: decode captured data without querying any target."""
        capture = self.current(kind)
        return self._submit("analyze", lambda context: self._publish(analyze(capture)))

    def _read_live(self, capture, context, operation):
        from app.tools.presence import LiveReadContext, MESSAGES
        from app.runtime.jobs import JobCancelled
        def notify(state):
            with self._lock:
                self._live_read = {"kind": capture.kind.value, "state": state,
                                   "message": MESSAGES.get(state, "")}
                self._revision += 1
            self.runtime.events_bus.changed("tools")
        notify("waiting")
        try:
            result = operation(LiveReadContext(context, notify))
            self._remember(result)
            with self._lock:
                state = self._live_read["state"]
            if state == "reading":
                notify("idle")
            return result
        except JobCancelled:
            notify("paused")
            raise
        except Exception:
            with self._lock:
                state = self._live_read["state"]
            if state not in {"wrong_target", "removed"}:
                notify("idle")
            raise

    def read_classic(self, *, key_file=None, authorized=False):
        if not authorized:
            raise ToolError("AUTHORIZATION_REQUIRED", "Confirmez que cette carte vous appartient ou que son test est autorisé")
        capture = self.current(ToolKind.RFID)
        uid = capture.raw.get("uid") or capture.decoded.get("uid")
        if (capture.hardware.get("backend") not in {"proxmark3-legacy", "proxmark3-rrg"}
                or not uid or capture.decoded.get("block_count") not in {20, 64, 128, 256}):
            raise ToolError("SCAN_REQUIRED", "Utilisez Scan avec la carte présente avant de lancer son analyse.")
        def operation(context):
            keys = load_keys(key_file) if key_file else self.dictionaries.load(self._dictionary_selected).entries
            known = [key for pair in capture.decoded.get("credentials", {}).values() for key in pair.values()]
            try:
                previous = self.store.load(capture.identifier)
                known += [key for pair in previous.decoded.get("credentials", {}).values() for key in pair.values()]
            except ValueError:
                pass
            keys = tuple(dict.fromkeys([*known, *keys, *COMMON_KEYS]))[:32]
            self._read_live(capture, context, lambda live: self.proxmark.read_classic(
                capture, live, keys, on_partial=self._remember))
        # The Proxmark has its own device lease. Waiting for a card must not
        # monopolize the independent Pico USB observer/sound connection.
        return self._submit("read_classic", operation, ("proxmark",))

    def dictionary_list(self):
        def operation(context):
            rows = self.dictionaries.list()
            with self._lock:
                self._dictionary_rows = rows
                self._revision += 1
        return self._submit("dictionaries", operation)

    def dictionary_add(self, name, *, text=None, path=None):
        def operation(context):
            value = self.dictionaries.import_file(name, "mifare-classic", path) if path else self.dictionaries.save(name, "mifare-classic", text)
            rows = self.dictionaries.list()
            with self._lock:
                self._dictionary_selected = value.identifier
                self._dictionary_rows = rows
                self._revision += 1
        return self._submit("dictionary_import", operation)

    def dictionary_select(self, identifier):
        def operation(context):
            value = self.dictionaries.load(identifier)
            with self._lock:
                self._dictionary_selected = value.identifier
                self._revision += 1
        return self._submit("dictionary_select", operation)

    def dictionary_delete(self, identifier):
        def operation(context):
            self.dictionaries.delete(identifier)
            rows = self.dictionaries.list()
            with self._lock:
                if self._dictionary_selected == identifier:
                    self._dictionary_selected = DEFAULT.identifier
                self._dictionary_rows = rows
                self._revision += 1
        return self._submit("dictionary_delete", operation)

    def read_memory(self):
        capture = self.current(ToolKind.IBUTTON)
        def operation(context):
            self._read_live(capture, context, lambda live: self.pico.read_memory(capture, live, self._remember))
        return self._submit("read_memory", operation, ("pico", "usb", "ibutton"))

    def read_lf_memory(self):
        capture = self.current(ToolKind.LF)
        def operation(context):
            self._read_live(capture, context, lambda live: self.proxmark.read_lf_memory(
                live, capture, on_partial=self._remember))
        return self._submit("read_lf_memory", operation, ("proxmark",))

    def prepare_restore(self, kind):
        capture = self.current(kind)
        if capture.state.value in {"INCOMPATIBLE", "UNSUPPORTED"}:
            raise ToolError("INCOMPATIBLE", "La capture source ne permet pas une restauration compatible.")
        if capture.kind not in {ToolKind.RFID, ToolKind.LF, ToolKind.IBUTTON}:
            raise ToolError("UNSUPPORTED", "Cet outil utilise un envoi, pas une restauration mémoire.")
        adapter = self.proxmark if capture.kind in {ToolKind.RFID, ToolKind.LF} else self.pico
        def operation(context):
            keys = self.dictionaries.load(self._dictionary_selected).entries if capture.kind is ToolKind.RFID else ()
            plan = adapter.prepare_restore(capture, context, keys)
            context.check_cancelled()
            with self._lock:
                self._plan = plan
                self._restore_result = None
                self._plan_revision += 1
                self._revision += 1
        return self._submit("prepare_restore", operation, ("usb", "proxmark" if capture.kind in {ToolKind.RFID, ToolKind.LF} else "pico"))

    def execute_restore(self, identifier, *, confirmed=False):
        if not confirmed:
            raise ToolError("CONFIRM_REQUIRED", "Confirmez le plan avant l’écriture.")
        from app.tools.restore import fingerprint
        with self._lock:
            plan = self._plan
            if plan is None or plan.identifier != identifier:
                raise ToolError("PLAN_MISSING", "Préparez un nouveau plan de restauration.")
            capture = next((c for c in self._captures.values() if c.identifier == plan.source_id), None)
            if capture is None or fingerprint(capture) != plan.source_digest:
                raise ToolError("SOURCE_CHANGED", "La capture source a changé ; préparez un nouveau plan.")
            adapter = self.proxmark if capture.kind in {ToolKind.RFID, ToolKind.LF} else self.pico
            def publish(result):
                with self._lock:
                    self._restore_result = {**result, "source_id": plan.source_id}
                    self._revision += 1
            record = self._submit("restore", lambda context: adapter.execute_restore(plan, context, confirmed=True, publish=publish),
                                  ("usb", "proxmark" if capture.kind in {ToolKind.RFID, ToolKind.LF} else "pico"))
            self._plan = None  # A confirmation cannot be replayed.
            self._revision += 1
            return record

    def save(self, kind, title, notes=""):
        capture = replace(self.current(kind), title=bounded_text(title, 100, "nom"), notes=bounded_text(notes, 2000, "notes"))
        def operation(context):
            context.check_cancelled()
            self.store.save(capture)
            self._publish(capture)
            self._refresh_library(0)
            self._refresh_recent()
        return self._submit("save", operation)

    def _refresh_library(self, offset):
        rows = self.store.list(offset, 30)
        with self._lock:
            self._library = rows
            self._library_offset = offset
            self._library_loaded = True
            self._revision += 1

    def library(self, offset=0):
        return self._submit("library", lambda context: self._refresh_library(offset))

    def open(self, identifier):
        return self._submit("open", lambda context: self._publish(self.store.load(identifier), opened=True))

    def import_file(self, path):
        def operation(context):
            capture = read_capture_file(path).copy_as_new()
            context.check_cancelled()
            self.store.save(capture)
            self._publish(capture, opened=True)
            self._refresh_library(0)
        return self._submit("import", operation)

    def export(self, kind, path, *, overwrite=False, title=None):
        capture = self.current(kind)
        if capture.kind is ToolKind.RFID and "blocks" in capture.raw and capture.state.value != "COMPLETE":
            raise ToolError("PARTIAL_DUMP", "Le dump reste dans l’historique. L’export nécessite une lecture complète.")
        if title is not None:
            capture = replace(capture, title=bounded_text(title, 100, "nom"))
        def operation(context):
            context.check_cancelled()
            self.store.save(capture)
            self._publish(capture)
            self._refresh_recent()
            export_capture(capture, path, overwrite=overwrite)
        return self._submit("export", operation)

    def compare(self, first, second):
        def operation(context):
            result = compare(self.store.load(first), self.store.load(second))
            context.check_cancelled()
            with self._lock:
                self._comparison = result
                self._comparison_revision += 1
                self._revision += 1
        return self._submit("compare", operation)

    def check_radio(self):
        return self._submit("check_radio", self.pico.check_radio, ("pico", "usb", "subghz"))

    def transmit(self, kind, *, confirmed=False, expected_capture_id=None, expected_digest=None):
        if not confirmed:
            raise ToolError("CONFIRM_REQUIRED", "Confirmez le signal à envoyer")
        capture = self.current(kind)
        from app.tools.restore import fingerprint
        if (expected_capture_id is not None and capture.identifier != expected_capture_id or
                expected_digest is not None and fingerprint(capture) != expected_digest):
            raise ToolError("SOURCE_CHANGED", "La capture a changé ; examinez le nouvel envoi avant de confirmer.")
        def operation(context):
            context.progress(0, 1, "Envoi en cours…")
            self.pico.transmit(capture, context, confirmed=True)
            context.progress(1, 1, "Signal envoyé")
        return self._submit("transmit", operation, ("pico", "usb", capture.kind.value))
