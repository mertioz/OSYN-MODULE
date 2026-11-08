import subprocess
import time
import tkinter as tk
import unittest
from tkinter import ttk
from unittest.mock import Mock, patch

from app.power import shutdown
from app.ui.power_dialog import show_power_dialog
from app.ui.theme import configure_osyn_theme


class PowerOffBackendTests(unittest.TestCase):
    @patch.object(shutdown.sys, "platform", "linux")
    @patch.object(shutdown.shutil, "which", return_value="/usr/bin/busctl")
    @patch.object(shutdown.subprocess, "run")
    def test_requests_only_normal_logind_poweroff_with_bounded_wait(self, run, _which):
        run.return_value = subprocess.CompletedProcess([], 0)
        shutdown.request_power_off()
        command, = run.call_args.args
        self.assertEqual(command[-3:], ("PowerOff", "b", "false"))
        self.assertIn("--allow-interactive-authorization=no", command)
        self.assertEqual(run.call_args.kwargs["timeout"], 7)

        run.return_value = subprocess.CompletedProcess([], 1, stderr="Interactive authentication required")
        with self.assertRaisesRegex(shutdown.PowerOffError, "autorisation"):
            shutdown.request_power_off()
        run.side_effect = subprocess.TimeoutExpired(command, 7)
        with self.assertRaisesRegex(shutdown.PowerOffError, "confirmé"):
            shutdown.request_power_off()


class PowerOffDialogTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest("affichage Tk indisponible")
        self.addCleanup(self.root.destroy)
        configure_osyn_theme(self.root)
        self.power_off = Mock()
        self.prepare = Mock(return_value=True)

    def open(self):
        dialog = show_power_dialog(self.root, self.power_off, self.prepare)
        self.root.update()
        actions = dialog.winfo_children()[0].winfo_children()[-1]
        self.buttons = {button.cget("text"): button for button in actions.winfo_children()}
        return dialog

    def test_cancel_and_cancelled_save_never_send_shutdown(self):
        self.open()
        self.buttons["Annuler"].invoke()
        self.power_off.assert_not_called()
        self.prepare.assert_not_called()
        self.prepare.return_value = False
        self.open()
        self.buttons["Éteindre"].invoke()
        self.power_off.assert_not_called()
        self.prepare.assert_called_once()

    def test_single_confirmation_sends_shutdown_and_recovers_from_refusal(self):
        self.power_off.side_effect = shutdown.PowerOffError("Arrêt refusé")
        dialog = self.open()
        confirm = self.buttons["Éteindre"]
        confirm.invoke()
        confirm.invoke()
        deadline = time.monotonic() + 2
        while confirm.instate(("disabled",)) and time.monotonic() < deadline:
            self.root.update()
            time.sleep(0.01)
        self.power_off.assert_called_once()
        self.assertFalse(confirm.instate(("disabled",)))
        labels = [child.cget("text") for child in dialog.winfo_children()[0].winfo_children()
                  if isinstance(child, ttk.Label)]
        self.assertIn("Arrêt refusé", labels)
