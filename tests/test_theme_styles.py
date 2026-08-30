import tkinter as tk
import unittest

from app.ui.design import theme_palette
from app.ui.theme import configure_osyn_theme


class ThemeStyleRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
            cls.root.withdraw()
        except tk.TclError:
            cls.root = None

    @classmethod
    def tearDownClass(cls):
        if cls.root is not None:
            cls.root.destroy()

    def setUp(self):
        if self.root is None:
            self.skipTest("affichage Tk indisponible")

    def test_entry_combobox_scrollbars_and_panes_use_osyn_dark_palette(self):
        palette = theme_palette("osyn")
        style = configure_osyn_theme(self.root, "osyn")

        self.assertEqual(style.lookup("TEntry", "fieldbackground"), palette.header)
        self.assertEqual(style.lookup("TCombobox", "fieldbackground"), palette.header)
        self.assertEqual(style.lookup("OSYN.TPanedwindow", "background"), palette.background)
        self.assertEqual(style.lookup("OSYN.Horizontal.TScrollbar", "troughcolor"), palette.header)

    def test_focus_indicators_use_accent_instead_of_disappearing(self):
        palette = theme_palette("osyn")
        style = configure_osyn_theme(self.root, "osyn")

        entry_focus = dict(style.map("TEntry", "bordercolor"))
        button_focus = dict(style.map("Touch.TButton", "bordercolor"))
        self.assertEqual(entry_focus.get("focus"), palette.accent)
        self.assertEqual(button_focus.get("focus"), palette.accent)


if __name__ == "__main__":
    unittest.main()
