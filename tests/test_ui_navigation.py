import unittest

from app.ui.navigation import NAVIGATION_ITEMS, SECTION_ITEMS, NavigationState, ScreenId


class NavigationTests(unittest.TestCase):
    def test_home_is_default_screen(self):
        self.assertIs(NavigationState().current, ScreenId.HOME)

    def test_dock_prioritizes_five_touch_destinations(self):
        self.assertEqual(
            [(item.screen, item.label) for item in NAVIGATION_ITEMS],
            [
                (ScreenId.FILES, "Fichiers"),
                (ScreenId.PYTHON, "Python"),
                (ScreenId.NETWORK, "Réseau"),
                (ScreenId.DEVICES, "Appareils"),
                (ScreenId.MORE, "Plus"),
            ],
        )

    def test_all_seven_conceptual_sections_remain_real_destinations(self):
        self.assertEqual(
            [item.screen for item in SECTION_ITEMS],
            [
                ScreenId.FILES,
                ScreenId.PYTHON,
                ScreenId.NETWORK,
                ScreenId.WIRELESS,
                ScreenId.MICROCONTROL,
                ScreenId.DEVICES,
                ScreenId.SETTINGS,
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
