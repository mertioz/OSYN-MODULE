"""Touch and wheel scrolling without any visual position widget."""
from __future__ import annotations

import tkinter as tk


def bind_scroll(widget, target=None):
    """Keep ordinary taps; a drag consumes release so it cannot invoke a button.

    Shift-drag retains native text selection. Bind locally, never bind_all, so
    nested dialogs do not scroll a screen behind them. No per-frame timers.
    """
    if getattr(widget, "_osyn_scroll_binding", None) is not None:
        return
    target = target if target is not None else widget
    state = {"y": 0, "dragging": False, "selecting": False}
    widget._osyn_scroll_binding = state

    def wheel(event):
        number = getattr(event, "num", None)
        delta = getattr(event, "delta", 0)
        direction = -1 if number == 4 or delta > 0 else 1
        units = max(1, abs(int(delta / 120))) if delta else 1
        target.yview_scroll(direction * units * 3, "units")
        return "break"

    def press(event):
        state.update(y=event.y_root, dragging=False, selecting=bool(event.state & 1))

    def motion(event):
        if state["selecting"]:
            return
        distance = state["y"] - event.y_root
        if abs(distance) >= 12:
            units = int(distance / 12)
            state["y"] -= units * 12
            state["dragging"] = True
            target.yview_scroll(units, "units")
        if state["dragging"]:
            return "break"

    def release(_event):
        if state["dragging"]:
            state["dragging"] = False
            if hasattr(widget, "state"):
                try:
                    widget.state(("!pressed",))
                except tk.TclError:
                    pass
            return "break"

    for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
        widget.bind(sequence, wheel, add="+")
    widget.bind("<ButtonPress-1>", press, add="+")
    widget.bind("<B1-Motion>", motion, add="+")
    widget.bind("<ButtonRelease-1>", release, add="+")
