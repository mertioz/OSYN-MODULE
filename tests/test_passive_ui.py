import gc
import tempfile
import tkinter as tk
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from app.captures.models import Capture, ToolKind
from app.ui.theme import configure_osyn_theme
from app.ui.tools_screen import ToolsScreen
from tests.test_passive_workflow import card
from tests.test_captures import synthetic_captures


class PassiveUITests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest("Tk unavailable")
        self.root.geometry("1024x600")
        configure_osyn_theme(self.root)
        self.root.update()

    def tearDown(self):
        if hasattr(self, "root"):
            self.root.destroy()
        gc.collect()

    def widgets(self, parent):
        for child in parent.winfo_children():
            yield child
            yield from self.widgets(child)

    def labels(self, parent):
        return [str(w.cget("text")) for w in self.widgets(parent) if "text" in w.keys()]

    def screen(self):
        screen = ToolsScreen(self.root, Mock())
        screen.pack(fill="both", expand=True)
        return screen

    def open(self, screen, capture, revision=1):
        screen.render(SimpleNamespace(tools={"captures": {capture.kind.value: capture.to_dict()}, "opened": capture.identifier,
            "open_revision": revision, "revision": revision, "statuses": {"rfid": {"available": True}}, "job": None}))
        self.root.update()
        return screen._popup

    def assert_buttons_fit(self, parent):
        for widget in self.widgets(parent):
            if widget.winfo_viewable() and widget.winfo_class() == "TButton":
                self.assertGreaterEqual(widget.winfo_rootx(), parent.winfo_rootx())
                self.assertLessEqual(widget.winfo_rootx() + widget.winfo_width(), parent.winfo_rootx() + parent.winfo_width())
                self.assertLessEqual(widget.winfo_rooty() + widget.winfo_height(), parent.winfo_rooty() + parent.winfo_height())
                self.assertGreaterEqual(widget.winfo_height(), 40)
            self.assertNotIn("scrollbar", widget.winfo_class().lower())

    def test_minimal_landings_and_legacy_lf_opens_same_route(self):
        screen = self.screen()
        screen.select("rfid")
        self.root.update()
        labels = self.labels(screen)
        self.assertEqual(labels.count("Scan"), 1)
        self.assertFalse(any(s in text for text in labels for s in ("Enregistrer", "Dictionnaire", "Exporter", "13.56", "125 kHz / LF")))
        screen.select("lf")
        self.assertEqual(screen._view, "rfid")
        for view in ("infrared", "subghz"):
            screen.select(view)
            self.assertFalse(any(text in {"Scan", "Écouter", "Écouter à nouveau"} for text in self.labels(screen)))
        screen.actions.capture.assert_not_called()

    def test_classic_popup_partial_complete_rename_and_close(self):
        screen = self.screen()
        source = card()
        popup = self.open(screen, source)
        self.assertIn("Continuer la lecture", self.labels(popup))
        self.assertIn("Voir les données", self.labels(popup))
        self.assertNotIn("Analyser la carte", self.labels(popup))
        self.assertIn("Sources de clés…", self.labels(popup))
        self.assertNotIn("Exporter", self.labels(popup))
        self.assert_buttons_fit(popup)

    def test_scan_offers_live_analysis_but_history_open_never_starts_it(self):
        screen = self.screen()
        source = card()
        popup = self.open(screen, source)
        screen.actions.read_classic.assert_not_called()
        screen.actions.capture.assert_not_called()
        popup.render(source, {**screen._data, "opened_origin": "scan"})
        self.root.update()
        self.assertIn("Analyser la carte", self.labels(popup))
        self.assert_buttons_fit(popup)
        screen.actions.read_classic.assert_not_called()
        popup.render(source, {**screen._data, "opened_origin": "history"})
        button = next(w for w in self.widgets(popup) if w.winfo_class() == "TButton" and str(w.cget("text")) == "Continuer la lecture")
        button.invoke()
        screen.actions.read_classic.assert_called_once_with(key_file=None, authorized=True)

    def test_removed_state_keeps_data_and_close_cancels_only_live_read(self):
        screen = self.screen()
        source = card(blocks=["11" * 16] + [None] * 19)
        popup = self.open(screen, source)
        screen._data = {**screen._data, "job": {"state": "RUNNING"},
            "live_read": {"kind": "rfid", "state": "removed", "message": "Carte retirée — replacez la même carte pour continuer."}}
        popup.render(source, screen._data)
        self.root.update()
        self.assertIn("Carte retirée — replacez la même carte pour continuer.", self.labels(popup))
        self.assertIn("Stop", self.labels(popup))
        self.assertNotIn("Analyser la carte", self.labels(popup))
        self.assert_buttons_fit(popup)
        popup.close()
        screen.actions.cancel.assert_called_once()
        self.assertEqual(screen._data["captures"]["rfid"]["raw"]["blocks"][0], "11" * 16)

    def test_touch_rename_uses_keyboard_and_autosaves_without_export(self):
        screen = self.screen()
        source = card(blocks=["11" * 16] * 20)
        popup = self.open(screen, source)
        with patch("app.ui.observation_dialog.TouchInputDialog.ask", return_value="Office") as keyboard:
            popup.rename()
        keyboard.assert_called_once()
        self.assertEqual(popup.name.get(), "Office")
        screen.actions.save.assert_called_once_with(ToolKind.RFID, "Office", "")
        screen.actions.export.assert_not_called()
        popup.close()
        self.assertEqual(screen._data["captures"]["rfid"]["id"], source.identifier)
        self.assertIsNone(screen._popup)
        full = replace(source, raw={**source.raw, "blocks": ["11" * 16] * 20})
        popup = self.open(screen, full, 2)
        self.assertIn("Exporter", self.labels(popup))
        popup.name.set("Office")
        with patch("app.ui.tools_screen.filedialog.asksaveasfilename", return_value="office.osyn"):
            screen._export()
        screen.actions.export.assert_called_once_with(ToolKind.RFID, "office.osyn", title="Office")
        self.assert_buttons_fit(popup)

    def test_protocol_specific_lf_and_ir_context_and_repeated_open_close(self):
        screen = self.screen()
        captures = [Capture(ToolKind.LF, "EM410x", {"uid": "0102030405"}), synthetic_captures()[2]]
        for index in range(20):
            popup = self.open(screen, captures[index % 2], index + 1)
            self.assertNotIn("Sources de clés…", self.labels(popup))
            self.assertNotIn("Analyser", self.labels(popup))
            self.assert_buttons_fit(popup)
            popup.close()
        self.assertFalse(any(isinstance(w, tk.Toplevel) for w in self.widgets(screen)))
        screen.actions.transmit.assert_not_called()

    def test_nested_details_stay_above_popup_and_restore_its_grab(self):
        screen = self.screen()
        popup = self.open(screen, card())
        def close_details():
            children = [w for w in popup.winfo_children() if isinstance(w, tk.Toplevel)]
            self.assertEqual(len(children), 1)
            details = children[0]
            try:
                self.assertEqual(str(details.transient()), str(popup))
                self.assertIs(screen.grab_current(), details)
            finally:
                details.destroy()
        self.root.after(150, close_details)
        screen._details()
        self.assertIs(screen.grab_current(), popup)
        popup.close()

    def test_python_beginner_controls_empty_editor_and_advanced_reachable(self):
        from app.configuration import PythonRunnerSettings
        from app.python_runner.runner import PythonRunner
        from app.ui.python_screen import PythonScreen
        from app.configuration import OSYNConfig
        runner = PythonRunner(OSYNConfig().python_runner)
        screen = PythonScreen(self.root, runner)
        screen.pack(fill="both", expand=True)
        try:
            self.root.update()
            labels = self.labels(screen)
            for value in ("Nouveau", "Ouvrir", "▶ Exécuter", "Stop", "Enregistrer", "Code"):
                self.assertIn(value, labels)
            self.assertEqual(screen._editor.get("1.0", "end-1c"), "")
            self.assertTrue(screen._placeholder.winfo_viewable())
            self.assertFalse(screen._advanced_options.winfo_viewable())
            screen._toggle_file_tools()
            screen._toggle_advanced()
            self.root.update()
            self.assertTrue(screen._advanced_options.winfo_viewable())
            screen._toggle_advanced()
            self.root.update()
            self.assertGreaterEqual(screen._editor.winfo_width(), 520)
            self.assert_buttons_fit(screen)
        finally:
            screen.close()


if __name__ == "__main__":
    unittest.main()
