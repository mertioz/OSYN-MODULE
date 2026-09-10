from __future__ import annotations

import copy
import threading
from dataclasses import replace

from app.captures.analysis import analyze, compare
from app.captures.models import Capture, ToolKind, bounded_text
from app.captures.store import CaptureStore, export_capture, read_capture_file
from app.tools.keys import COMMON_KEYS, load_keys
from app.tools.models import TOOLS, ToolError
from app.runtime.jobs import JobNotFoundError


class ToolsService:
    """One workspace, existing runtime workers, no data-bearing job results."""

    def __init__(self, runtime, pico, proxmark, *, store=None):
        self.runtime = runtime
        self.pico = pico
        self.proxmark = proxmark
        self.store = store or CaptureStore()
        self._lock = threading.RLock()
        self._captures: dict[str, Capture] = {}
        self._library = ()
        self._library_offset = 0
        self._library_loaded = False
        self._comparison = None
        self._opened = None
        self._open_revision = 0
        self._comparison_revision = 0
        self._revision = 0
        self._job_id = None

    def snapshot(self):
        statuses = {tool.kind.value: (self.proxmark if tool.kind is ToolKind.RFID else self.pico).status(tool.kind) for tool in TOOLS}
        with self._lock:
            job = self._job()
            return {"revision": self._revision, "statuses": statuses,
                    "captures": {key: value.to_dict() for key, value in self._captures.items()},
                    "library": copy.deepcopy(self._library), "library_offset": self._library_offset,
                    "library_loaded": self._library_loaded, "comparison": copy.deepcopy(self._comparison),
                    "opened": self._opened,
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

    def _publish(self, capture, *, opened=False):
        with self._lock:
            self._captures[capture.kind.value] = capture
            if opened:
                self._opened = capture.identifier
                self._open_revision += 1
            self._revision += 1

    def current(self, kind):
        with self._lock:
            value = self._captures.get(ToolKind(kind).value)
            if value is None:
                raise ToolError("NO_CAPTURE", "Ouvrez ou réalisez une capture")
            return Capture.from_dict(value.to_dict())

    def capture(self, kind, *, band="hf"):
        kind = ToolKind(kind)
        def operation(context):
            capture = self.proxmark.capture(kind, context, band=band) if kind is ToolKind.RFID else self.pico.capture(kind, context)
            context.check_cancelled()
            self._publish(capture)
        return self._submit("capture", operation, ("proxmark", "usb") if kind is ToolKind.RFID else ("pico", "usb", kind.value), kind=kind)

    def analyze(self, kind):
        capture = self.current(kind)
        return self._submit("analyze", lambda context: self._publish(analyze(capture)))

    def read_classic(self, *, key_file=None, authorized=False):
        if not authorized:
            raise ToolError("AUTHORIZATION_REQUIRED", "Confirmez que cette carte vous appartient ou que son test est autorisé")
        capture = self.current(ToolKind.RFID)
        def operation(context):
            keys = load_keys(key_file) if key_file else COMMON_KEYS
            result = self.proxmark.read_classic(capture, context, keys, on_partial=self._publish)
            context.check_cancelled()
            self._publish(result)
        return self._submit("read_classic", operation, ("proxmark", "usb"))

    def save(self, kind, title, notes=""):
        capture = replace(self.current(kind), title=bounded_text(title, 100, "nom"), notes=bounded_text(notes, 2000, "notes"))
        def operation(context):
            context.check_cancelled()
            self.store.save(capture)
            self._publish(capture)
            self._refresh_library(0)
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

    def export(self, kind, path, *, overwrite=False):
        capture = self.current(kind)
        def operation(context):
            context.check_cancelled()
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

    def transmit(self, kind, *, confirmed=False):
        if not confirmed:
            raise ToolError("CONFIRM_REQUIRED", "Confirmez le signal à envoyer")
        capture = self.current(kind)
        return self._submit("transmit", lambda context: self.pico.transmit(capture, context, confirmed=True), ("pico", "usb", capture.kind.value))
