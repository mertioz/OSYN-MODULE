"""Protocol-aware write confirmation with exact changes and no scroll bars."""
import tkinter as tk
from tkinter import ttk

from app.ui.scrolling import bind_scroll
from app.ui.virtual_keyboard import _fit_dialog


def confirm_restore(parent, plan, *, heading="Vérifier avant d’écrire", accept_label="Confirmer l’écriture"):
    dialog = tk.Toplevel(parent)
    dialog.title(heading)
    dialog.transient(parent.winfo_toplevel())
    dialog.grab_set()
    dialog.configure(background="#0B1016")
    accepted = [False]
    ttk.Label(dialog, text=heading, style="ScreenTitle.TLabel").pack(anchor="w", padx=22, pady=(14,8))
    target = plan["target"]
    identity = target.get("uid") or target.get("rom") or target.get("trace") or target.get("description")
    text = tk.Text(dialog, wrap="word", relief="flat", background="#111720", foreground="#F4F7FA", font=("TkFixedFont",10), padx=14,pady=10)
    text.pack(fill="both",expand=True,padx=22)
    bind_scroll(text)
    rows = [f"SOURCE : {plan['source']}", f"CIBLE : {target.get('protocol')} · {identity}",
            f"COMPATIBILITÉ : {plan['compatibility']}", f"VÉRIFICATION : {plan['verification']}",
            "CONSERVÉ : " + " · ".join(plan["preserved"]),
            plan.get("action_summary", f"{len(plan['changes'])} zones à modifier · {plan['unchanged']} identiques · {len(plan['skipped'])} exclues"), ""]
    for change in plan["changes"]:
        rows.extend((f"ZONE {change['address']}", f"Avant : {change['before']}", f"Après : {change['after']}", ""))
    rows.extend(f"Zone {r['address']} exclue : {r['reason']}" for r in plan["skipped"])
    text.insert("1.0", "\n".join(rows))
    text.configure(state="disabled")
    buttons = ttk.Frame(dialog, style="Root.TFrame")
    buttons.pack(fill="x", padx=22, pady=12)
    def accept():
        accepted[0] = True
        dialog.destroy()
    ttk.Button(buttons, text="Annuler", command=dialog.destroy, style="Touch.TButton").pack(side="left")
    ttk.Button(buttons, text=accept_label, command=accept, style="Accent.TButton").pack(side="right")
    _fit_dialog(dialog, 940, 570)
    dialog.wait_window()
    return accepted[0]
