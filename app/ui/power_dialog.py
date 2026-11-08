"""Small confirmation dialog with an on-demand, bounded system call."""
import logging
import queue
import threading
import tkinter as tk
from tkinter import ttk

from app.power.shutdown import PowerOffError
from app.ui.virtual_keyboard import _fit_dialog


def show_power_dialog(parent, power_off, prepare):
    if parent.grab_current() is not None:
        return None
    dialog = tk.Toplevel(parent)
    dialog.title("Éteindre l’appareil")
    dialog.transient(parent)
    body = ttk.Frame(dialog, style="Root.TFrame", padding=24)
    body.pack(fill="both", expand=True)
    ttk.Label(body, text="Éteindre l’appareil ?", style="ScreenTitle.TLabel").pack(anchor="w")
    status = ttk.Label(body, text="OSYN va se fermer et l’appareil s’arrêtera.",
                       style="ScreenMeta.TLabel", wraplength=396)
    status.pack(anchor="w", pady=(12, 0))
    actions = ttk.Frame(body, style="Root.TFrame")
    actions.pack(side="bottom", fill="x")
    results = queue.SimpleQueue()
    busy = False
    poll_handle = None

    def close(_event=None):
        if not busy:
            dialog.destroy()

    def execute():
        try:
            power_off()
        except PowerOffError as error:
            results.put(str(error))
        except Exception:
            logging.getLogger(__name__).exception("Échec de la demande d’arrêt")
            results.put("Impossible de demander l’arrêt.")
        else:
            results.put(None)

    def check_result():
        nonlocal busy, poll_handle
        poll_handle = None
        try:
            error = results.get_nowait()
        except queue.Empty:
            poll_handle = dialog.after(80, check_result)
            return
        busy = False
        cancel.state(("!disabled",))
        if error is None:
            status.configure(text="Arrêt demandé…")
            cancel.configure(text="Fermer")
        else:
            status.configure(text=error)
            confirm.state(("!disabled",))
        cancel.focus_set()

    def accept():
        nonlocal busy, poll_handle
        if busy:
            return
        busy = True
        # Let the editor's save prompt own the foreground and the input grab.
        dialog.grab_release()
        dialog.withdraw()
        try:
            ready = prepare()
        finally:
            dialog.deiconify()
            dialog.grab_set()
        if not ready:
            busy = False
            cancel.focus_set()
            return
        confirm.state(("disabled",))
        cancel.state(("disabled",))
        status.configure(text="Demande d’arrêt…")
        threading.Thread(target=execute, daemon=True, name="osyn-power-off").start()
        poll_handle = dialog.after(80, check_result)

    def cancel_poll(event):
        if event.widget is dialog and poll_handle is not None:
            dialog.after_cancel(poll_handle)

    cancel = ttk.Button(actions, text="Annuler", style="Touch.TButton", command=close)
    cancel.pack(side="left")
    confirm = ttk.Button(actions, text="Éteindre", style="Danger.TButton", command=accept)
    confirm.pack(side="right")
    dialog.protocol("WM_DELETE_WINDOW", close)
    dialog.bind("<Escape>", close)
    dialog.bind("<Destroy>", cancel_poll)
    _fit_dialog(dialog, 446, 215)
    dialog.grab_set()
    cancel.focus_set()
    return dialog
