"""Best-effort user feedback, independent of rendering and action execution."""
from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from collections.abc import Callable
import tkinter as tk
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class SoundProfile:
    frequency_hz: int
    duration_ms: int


NORMAL_TOUCH = SoundProfile(4000, 25)
TOOLS_TOUCH = SoundProfile(2000, 35)
KEYBOARD_TOUCH = SoundProfile(1600, 12)
UI_TONE_HZ = NORMAL_TOUCH.frequency_hz
UI_TONE_MS = NORMAL_TOUCH.duration_ms
UI_TONE_INTERVAL = 0.10


class PressFeedback:
    """One in-flight tone, no pending backlog and no retries."""

    def __init__(self, play: Callable[[int, int], object], *, enabled: bool = True,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._play = play
        self._clock = clock
        self._enabled = enabled
        self._closed = False
        self._busy = False
        self._last = float("-inf")
        self._lock = threading.Lock()
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="osyn-sound")

    def set_enabled(self, enabled: bool) -> None:
        with self._lock:
            self._enabled = bool(enabled)

    def press(self, profile: SoundProfile = NORMAL_TOUCH) -> bool:
        if profile not in (NORMAL_TOUCH, TOOLS_TOUCH, KEYBOARD_TOUCH):
            raise ValueError("profil sonore inconnu")
        with self._lock:
            now = self._clock()
            if self._closed or not self._enabled or self._busy or now - self._last < UI_TONE_INTERVAL:
                return False
            self._busy = True
            self._last = now
            try:
                self._executor.submit(self._dispatch, profile)
            except RuntimeError:
                self._busy = False
                return False
        return True

    def _dispatch(self, profile: SoundProfile) -> None:
        try:
            with self._lock:
                enabled = self._enabled and not self._closed
            if enabled:
                self._play(profile.frequency_hz, profile.duration_ms)
        except Exception:
            logging.getLogger("osyn.ui.sound").debug("Son tactile indisponible", exc_info=True)
        finally:
            with self._lock:
                self._busy = False

    def close(self) -> None:
        with self._lock:
            self._closed = True
        self._executor.shutdown(wait=False, cancel_futures=True)


class TouchFeedbackBindings:
    """Observe native ttk activations, including dynamically created buttons.

    Bind before the native class handler: a callback may destroy its own button.
    Dispatch at idle so the real action/maintenance gets priority. Programmatic
    invoke(), rendering, refresh, focus and selections never enter this path.
    """

    def __init__(self, root: tk.Tk, feedback: PressFeedback) -> None:
        self.root = root
        self.feedback = feedback
        self._pending = None
        self._pending_profile = NORMAL_TOUCH
        self._original = {}
        self._command = root.register(self._activation)
        for widget_class in ("TButton", "TCheckbutton", "TRadiobutton"):
            for sequence, kind in (("<ButtonRelease-1>", "release"), ("<Key-space>", "key")):
                original = root.bind_class(widget_class, sequence)
                self._original[widget_class, sequence] = original
                root.bind_class(widget_class, sequence, f"{self._command} %W {kind}\n{original}")

    def _activation(self, path: str, kind: str) -> None:
        try:
            widget = self.root.nametowidget(path)
            if getattr(widget, "_osyn_explicit_sound", False):
                return  # The dedicated sound test already produces its own tone.
            if widget.instate(("disabled",)):
                return
            if widget.winfo_class() == "TButton" and not widget.cget("command"):
                return
            if kind == "release" and not widget.instate(("pressed",)):
                return
            if self._pending is None:
                self._pending_profile = self._profile(widget)
                self._pending = self.root.after_idle(self._press)
        except (KeyError, tk.TclError):
            return

    def _press(self) -> None:
        self._pending = None
        if self._pending_profile == NORMAL_TOUCH:
            self.feedback.press()
        else:
            self.feedback.press(self._pending_profile)

    @staticmethod
    def _profile(widget) -> SoundProfile:
        # Capture this before the action can destroy the button or its screen.
        while widget is not None:
            profile = getattr(widget, "_osyn_sound_profile", None)
            if profile in (NORMAL_TOUCH, TOOLS_TOUCH, KEYBOARD_TOUCH):
                return profile
            widget = getattr(widget, "master", None)
        return NORMAL_TOUCH

    def close(self) -> None:
        if self._pending is not None:
            self.root.after_cancel(self._pending)
        for (widget_class, sequence), original in self._original.items():
            self.root.bind_class(widget_class, sequence, original)
        self.root.deletecommand(self._command)


class KeyboardFeedbackBindings:
    """Observe native input before editor handlers, never consume a keystroke.

    Tk-generated/internal events carry zero time or send_event. Direct text
    insertion never enters this path. No typed text is retained or logged.
    """
    ACTIONS = frozenset({"Return", "KP_Enter", "BackSpace", "Delete", "Tab", "ISO_Left_Tab",
                         "Left", "Right", "Up", "Down", "Home", "End", "Prior", "Next"})

    def __init__(self, root, feedback):
        self.root, self.feedback = root, feedback
        self.tag = "OSYNKeyboardFeedback" + str(id(self))
        root._osyn_keyboard_feedback = self
        root.bind_class(self.tag, "<KeyPress>", self._keypress)

    def attach(self, widget):
        tags = widget.bindtags()
        if self.tag not in tags:
            widget.bindtags((self.tag, *tags))

    def _keypress(self, event):
        from app.ui.virtual_keyboard import is_writable_widget
        if getattr(event, "send_event", False) or not getattr(event, "time", 0):
            return
        if not is_writable_widget(event.widget):
            return
        char, key = getattr(event, "char", ""), getattr(event, "keysym", "")
        shortcut = bool(getattr(event, "state", 0) & 4) and key.lower() in {"a", "c", "x", "v", "z", "s", "o", "n"}
        if (char and char.isprintable()) or key in self.ACTIONS or shortcut:
            self.feedback.press(KEYBOARD_TOUCH)

    def close(self):
        self.root.unbind_class(self.tag, "<KeyPress>")
        self.root._osyn_keyboard_feedback = None
