import unittest

from app.ui.navigation import NAVIGATION_ITEMS, NavigationState, ScreenId


class NavigationTests(unittest.TestCase):
    def test_home_is_default_screen(self):
        self.assertIs(NavigationState().current, ScreenId.HOME)

    def test_dock_contains_exact_touch_destinations_once(self):
        self.assertEqual(
            [(item.screen, item.label) for item in NAVIGATION_ITEMS],
            [
                (ScreenId.FILES, "Files"),
                (ScreenId.PYTHON, "Python"),
                (ScreenId.NETWORK, "Network"),
                (ScreenId.WIRELESS, "Wireless"),
                (ScreenId.USB, "USB"),
                (ScreenId.SETTINGS, "Settings"),
            ],
        )

    def test_selection_reports_real_navigation_changes(self):
        state = NavigationState()

        self.assertTrue(state.select("files"))
        self.assertIs(state.current, ScreenId.FILES)
        self.assertFalse(state.select(ScreenId.FILES))

    def test_unknown_screen_is_rejected(self):
        with self.assertRaises(ValueError):
            NavigationState("dashboard")


if __name__ == "__main__":
    unittest.main()
