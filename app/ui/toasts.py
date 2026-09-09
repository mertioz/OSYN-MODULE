from __future__ import annotations

import time
import tkinter as tk
import uuid
from collections import deque
from dataclasses import dataclass
from typing import Callable, Mapping

from app.runtime.models import RuntimeEvent


@dataclass(frozen=True, slots=True)
class ToastNotice:
    identifier: str
    title: str
    message: str
    device_id: str | None
    event_type: str
    created_at: float
    expires_at: float


class ToastQueue:
    """Bounded, debounced notification state independent from Tk."""

    def __init__(
        self,
        *,
        capacity: int = 4,
        duration: float = 4.5,
        debounce: float = 1.0,
    ) -> None:
        if capacity < 1 or duration <= 0 or debounce < 0:
            raise ValueError("paramètres de toast invalides")
        self.capacity = capacity
        self.duration = duration
        self.debounce = debounce
        self._queue: deque[ToastNotice] = deque(maxlen=capacity)
        self._seen: dict[tuple[str, str], float] = {}

    def push_device_event(
        self,
        event_type: str,
        payload: Mapping[str, object],
        *,
        now: float | None = None,
    ) -> bool:
        if event_type not in {"device.connected", "device.disconnected"}:
            return False
        timestamp = time.monotonic() if now is None else now
        device_id = str(payload.get("device_id") or "")
        name = str(payload.get("name") or "Appareil")
        key = (event_type, device_id or name)
        previous = self._seen.get(key)
        if previous is not None and timestamp - previous < self.debounce:
            return False
        self._seen[key] = timestamp
        if len(self._seen) > self.capacity * 8:
            oldest = sorted(self._seen.items(), key=lambda item: item[1])[
                : len(self._seen) - self.capacity * 8
            ]
            for old_key, _value in oldest:
                self._seen.pop(old_key, None)
        self._queue.append(
            ToastNotice(
                uuid.uuid4().hex,
                "Appareil connecté" if event_type.endswith("connected") and not event_type.endswith("disconnected") else "Appareil déconnecté",
                name,
                device_id or None,
                event_type,
                timestamp,
                timestamp + self.duration,
            )
        )
        return True

    def push_runtime_event(
        self, event: RuntimeEvent, *, now: float | None = None
    ) -> bool:
        return self.push_device_event(event.event_type, event.payload, now=now)

    def current(self, *, now: float | None = None) -> ToastNotice | None:
        timestamp = time.monotonic() if now is None else now
        while self._queue and self._queue[0].expires_at <= timestamp:
            self._queue.popleft()
        return self._queue[0] if self._queue else None

    def dismiss(self, identifier: str | None = None) -> ToastNotice | None:
        if not self._queue:
            return None
        if identifier is None or self._queue[0].identifier == identifier:
            return self._queue.popleft()
        for index, notice in enumerate(self._queue):
            if notice.identifier == identifier:
                del self._queue[index]
                return notice
        return None

    def __len__(self) -> int:
        return len(self._queue)


class ToastOverlay:
    """Small bottom-right Toplevel that never requests keyboard focus."""

    def __init__(
        self,
        root: tk.Tk,
        queue: ToastQueue,
        on_device: Callable[[str], None],
    ) -> None:
        self.root = root
        self.queue = queue
        self.on_device = on_device
        self._current_id: str | None = None
        self.window = tk.Toplevel(root, takefocus=False)
        self.window.withdraw()
        # An appliance notification belongs to the root, not a second application.
        # An independent Toplevel makes labwc drop the parent's initial fullscreen.
        self.window.transient(root)
        self.window.overrideredirect(True)
        try:
            self.window.attributes("-topmost", True)
        except tk.TclError:
            pass
        self.window.configure(background="#26313D", borderwidth=0)
        body = tk.Frame(
            self.window,
            background="#111720",
            highlightbackground="#43C7F4",
            highlightcolor="#43C7F4",
            highlightthickness=1,
            padx=16,
            pady=12,
            takefocus=False,
        )
        body.pack(fill="both", expand=True)
        self._title = tk.Label(
            body,
            background="#111720",
            foreground="#43C7F4",
            font=("TkDefaultFont", 10, "bold"),
            anchor="w",
            takefocus=False,
        )
        self._title.pack(fill="x")
        self._message = tk.Label(
            body,
            background="#111720",
            foreground="#F4F7FA",
            font=("TkDefaultFont", 11, "bold"),
            anchor="w",
            takefocus=False,
        )
        self._message.pack(fill="x", pady=(5, 0))
        for widget in (self.window, body, self._title, self._message):
            widget.bind("<Button-1>", self._tap)

    def update(self) -> None:
        notice = self.queue.current()
        if notice is None:
            self._current_id = None
            self.window.withdraw()
            return
        if notice.identifier != self._current_id:
            self._current_id = notice.identifier
            self._title.configure(text=notice.title)
            self._message.configure(text=notice.message)
        self.window.update_idletasks()
        width = max(300, self.window.winfo_reqwidth())
        height = max(86, self.window.winfo_reqheight())
        x = self.root.winfo_rootx() + max(10, self.root.winfo_width() - width - 18)
        y = self.root.winfo_rooty() + max(10, self.root.winfo_height() - height - 18)
        self.window.geometry(f"{width}x{height}+{x}+{y}")
        self.window.deiconify()
        self.window.lift()

    def close(self) -> None:
        try:
            self.window.destroy()
        except tk.TclError:
            pass

    def _tap(self, _event=None) -> None:
        notice = self.queue.dismiss(self._current_id)
        self._current_id = None
        self.window.withdraw()
        if notice is not None and notice.device_id and notice.event_type == "device.connected":
            self.on_device(notice.device_id)
