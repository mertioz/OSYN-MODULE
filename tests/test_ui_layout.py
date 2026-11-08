import tkinter as tk
import unittest
from tkinter import ttk
from unittest.mock import Mock

from app.ui.appliance_screens import HomeScreen
from app.ui.design import WINDOW_HEIGHT, WINDOW_WIDTH
from app.ui.navigation import ScreenId
from app.ui.preferences import UISettings
from app.ui.theme import configure_osyn_theme


class ApplianceLayoutTests(unittest.TestCase):
    def test_launcher_has_large_touch_targets_and_routes_to_each_screen(self):
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest("affichage Tk indisponible")
        self.addCleanup(root.destroy)
        root.geometry(f"{WINDOW_WIDTH}x{WINDOW_HEIGHT}")
        configure_osyn_theme(root)
        navigate = Mock()
        home = HomeScreen(root, UISettings(), navigate)
        home.pack(fill="both", expand=True)
        root.update()
        launcher = next(child for child in home.winfo_children() if isinstance(child, ttk.Frame))
        buttons = [child for child in launcher.winfo_children() if isinstance(child, ttk.Button)]
        self.assertEqual([button.cget("text") for button in buttons],
                         ["Outils", "Fichiers", "Python", "Réseau", "Plus  ›"])
        for button, target in zip(buttons, (ScreenId.TOOLS, ScreenId.FILES, ScreenId.PYTHON,
                                           ScreenId.NETWORK, ScreenId.MORE), strict=True):
            self.assertGreaterEqual(button.winfo_height(), 36 if target is ScreenId.MORE else 72)
            self.assertLessEqual(button.winfo_rootx() + button.winfo_width(), root.winfo_rootx() + WINDOW_WIDTH)
            self.assertLessEqual(button.winfo_rooty() + button.winfo_height(), root.winfo_rooty() + WINDOW_HEIGHT)
            button.invoke()
            navigate.assert_called_with(target)
