import gc
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from app.microcontrol.modules import module_views
from app.ui.components import DetailsDialog
from app.ui.device_screens import MicrocontrolScreen, MoreScreen
from app.ui.navigation import NAVIGATION_ITEMS, SECONDARY_ITEMS, ScreenId, NavigationState
from app.ui.theme import configure_osyn_theme
from app.ui.tools_screen import ToolsScreen
from app.ui.tools_viewmodels import capture_sections, module_sections
from tests.test_captures import synthetic_captures


class ToolNavigationTests(unittest.TestCase):
    def test_devices_and_signal_radio_routes_are_completely_removed(self):
        for obsolete in ("devices", "wireless"):
            with self.assertRaises(ValueError):
                NavigationState(obsolete)
        self.assertNotIn("Appareils", [item.label for item in NAVIGATION_ITEMS])
        self.assertIn("Outils", [item.label for item in NAVIGATION_ITEMS])
        self.assertEqual({item.screen for item in SECONDARY_ITEMS}, {ScreenId.MICROCONTROL, ScreenId.USB, ScreenId.SETTINGS})

    def test_configured_is_distinct_from_firmware_and_measured_health(self):
        rows = {row["id"]: row for row in module_views("OSYN_CONTROLLER_READY", ("system", "buzzer"))}
        self.assertTrue(rows["ir_rx"]["configured"])
        self.assertFalse(rows["ir_rx"]["firmware_supported"])
        self.assertEqual(rows["ir_rx"]["physical_state"], "Présence physique non mesurable")
        self.assertNotIn("proxmark", rows)
        self.assertNotIn("cc1101_868", rows)
        self.assertIn("GP13", str(module_sections(rows["ir_rx"])))
        current = {row["id"]: row for row in module_views("OSYN_CONTROLLER_READY", ("cc1101_433",), {"cc1101_433": {"verified": True}})}
        self.assertEqual(current["cc1101_433"]["physical_state"], "SPI vérifié")
        for row in module_views("OFFLINE", ("buzzer", "ir_rx")):
            self.assertFalse(row["firmware_supported"])

    def test_classic_details_include_sectors_blocks_and_no_universal_keys(self):
        rfid, ibutton, ir, radio = synthetic_captures()
        text = str(capture_sections(rfid))
        self.assertIn("Secteur 15", text)
        self.assertIn("Non lu", text)
        self.assertIn("Clé A", text)
        for capture in (ibutton, ir, radio):
            self.assertNotIn("Clé A", str(capture_sections(capture)))


class ToolsWidgetTests(unittest.TestCase):
    def test_export_formats_follow_the_artifact_technology_and_completeness(self):
        actions=Mock();screen=ToolsScreen(self.root,actions)
        for capture in synthetic_captures():
            screen._view=capture.kind.value
            screen._data={"captures":{capture.kind.value:capture.to_dict()}}
            with patch("app.ui.tools_screen.filedialog.asksaveasfilename",return_value="") as choose:
                screen._export()
                if capture.kind.value == "rfid" and capture.state.value != "COMPLETE":
                    choose.assert_not_called()
                else:
                    self.assertEqual(choose.call_args.kwargs["filetypes"],(("Capture OSYN","*.osyn"),))
        actions.export.assert_not_called()

    def test_home_footer_uses_tools_instead_of_obsolete_devices_category(self):
        from app.ui.appliance_screens import HomeScreen
        from app.ui.preferences import UISettings
        screen = HomeScreen(self.root, UISettings())
        screen.pack(fill="both", expand=True)
        self.root.update()
        labels = [screen.canvas.itemcget(item, "text") for item in screen.canvas.find_all() if screen.canvas.type(item) == "text"]
        self.assertTrue(any("OUTILS" in text for text in labels))
        self.assertFalse(any("APPAREILS" in text for text in labels))

    def test_unsupported_lf_mode_does_not_trap_the_user_after_probe(self):
        screen = ToolsScreen(self.root, Mock())
        screen._view = "rfid"
        screen._band = "lf"
        screen._data = {"statuses": {"rfid": {"available": True, "lf_available": False}}}
        screen._render_body()
        self.assertEqual(screen._band, "auto")

    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest("affichage Tk indisponible")
        self.root.geometry("1024x600")
        configure_osyn_theme(self.root)

    def tearDown(self):
        if hasattr(self, "root"):
            self.root.destroy()
        gc.collect()

    def widgets(self, root):
        for child in root.winfo_children():
            yield child
            yield from self.widgets(child)

    def test_opening_every_tool_and_capture_never_starts_hardware(self):
        actions = Mock()
        screen = ToolsScreen(self.root, actions)
        screen.pack(fill="both", expand=True)
        captures = {value.kind.value: value.to_dict() for value in synthetic_captures()}
        statuses = {kind: {"available": False, "can_transmit": False, "message": "Déconnecté"} for kind in captures}
        snapshot = SimpleNamespace(tools={"statuses": statuses, "captures": captures, "revision": 1})
        for kind in ("home", "rfid", "ibutton", "infrared", "subghz"):
            screen.select(kind)
            screen.render(snapshot)
            self.root.update()
        actions.capture.assert_not_called()
        actions.transmit.assert_not_called()
        actions.read_classic.assert_not_called()
        with patch.object(DetailsDialog, "show") as details:
            screen._details()
            details.assert_called_once()
        actions.transmit.assert_not_called()

    def test_pico_module_rows_are_clickable_and_details_are_data_driven(self):
        screen = MicrocontrolScreen(self.root, Mock(), open_files=Mock(), open_device=Mock())
        screen.pack(fill="both", expand=True)
        current = {"name": "Pico", "connected": True, "controller_ready": True,
                   "capabilities": ["buzzer"], "device_id": "fixture",
                   "modules": module_views("OSYN_CONTROLLER_READY", ("system", "ir_rx", "buzzer"))}
        screen.render(SimpleNamespace(microcontrol=SimpleNamespace(current=current, controllers=()), jobs=()))
        self.root.update()
        buttons = screen._modules.winfo_children()
        self.assertEqual(len(buttons), 6)
        with patch.object(DetailsDialog, "show") as details:
            next(button for button in buttons if "Récepteur" in button.cget("text")).invoke()
            self.assertIn("GP13", str(details.call_args))

    def test_more_preserves_usb_without_radio_entry(self):
        navigate = Mock()
        screen = MoreScreen(self.root, navigate)
        screen.pack(fill="both", expand=True)
        text = " ".join(str(widget.cget("text")) for widget in self.widgets(screen) if "text" in widget.keys())
        self.assertIn("USB", text)
        self.assertNotIn("radio", text.casefold())
        self.assertNotIn("Appareils", text)

    def test_ir_send_uses_the_button_as_confirmation(self):
        actions = Mock()
        screen = ToolsScreen(self.root, actions)
        screen.select("infrared")
        capture = synthetic_captures()[2]
        screen._data = {"captures": {"infrared": capture.to_dict()}}
        with patch("app.ui.tools_screen.confirm_restore", return_value=False) as confirm:
            screen._send()
        confirm.assert_not_called()
        actions.transmit.assert_called_once()
        self.assertTrue(actions.transmit.call_args.kwargs["confirmed"])


if __name__ == "__main__":
    unittest.main()
