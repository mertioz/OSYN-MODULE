import tkinter as tk
import unittest
from unittest.mock import patch

from app.configuration import OSYNConfig
from app.ui.launcher import UIUnavailableError, launch_ui


class UILauncherTests(unittest.TestCase):
    @patch("app.ui.launcher._running_as_root", return_value=True)
    @patch("app.ui.launcher.RuntimeService")
    def test_ui_refuses_to_run_as_root(self, runtime_class, _root):
        with self.assertRaisesRegex(UIUnavailableError, "privileges root"):
            launch_ui(OSYNConfig())

        runtime_class.assert_not_called()

    @patch("app.ui.launcher.RuntimeService")
    @patch("app.ui.window.OSYNWindow", side_effect=tk.TclError("no display"))
    def test_tcl_startup_error_is_normalized_and_runtime_is_closed(
        self,
        _window,
        runtime_class,
    ):
        runtime = runtime_class.return_value

        with self.assertRaisesRegex(UIUnavailableError, "Environnement graphique"):
            launch_ui(OSYNConfig())

        runtime.close.assert_called_once_with()

    @patch("app.ui.launcher.RuntimeService")
    @patch("app.ui.window.OSYNWindow")
    def test_successful_window_lifecycle_closes_runtime(
        self,
        window_class,
        runtime_class,
    ):
        runtime = runtime_class.return_value
        window = window_class.return_value

        exit_code = launch_ui(
            OSYNConfig(),
            fullscreen=True,
            simulation=True,
            hide_cursor=True,
            refresh_ms=750,
        )

        self.assertEqual(exit_code, 0)
        window.run.assert_called_once_with()
        runtime_class.assert_called_once()
        self.assertTrue(runtime_class.call_args.kwargs["simulation_enabled"])
        self.assertTrue(window_class.call_args.kwargs["hide_cursor"])
        self.assertIsNotNone(window_class.call_args.kwargs["network_actions"])
        self.assertIsNotNone(window_class.call_args.kwargs["usb_actions"])
        self.assertIsNotNone(window_class.call_args.kwargs["settings_store"])
        self.assertIsNotNone(window_class.call_args.kwargs["ui_settings"])
        self.assertIsNotNone(window_class.call_args.kwargs["python_runner"])
        runtime.close.assert_called_once_with()

    @patch("app.ui.launcher.RuntimeService")
    @patch("app.ui.window.OSYNWindow")
    def test_graphical_session_loss_is_normalized(
        self,
        window_class,
        runtime_class,
    ):
        window_class.return_value.run.side_effect = tk.TclError("display lost")

        with self.assertRaisesRegex(UIUnavailableError, "Session graphique"):
            launch_ui(OSYNConfig())

        runtime_class.return_value.close.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
