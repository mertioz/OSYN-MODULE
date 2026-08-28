import unittest

from app.ui.navigation import NAVIGATION_ITEMS, NavigationState, ScreenId


class NavigationTests(unittest.TestCase):
    def test_dashboard_is_default_screen(self):
        self.assertIs(NavigationState().current, ScreenId.DASHBOARD)

    def test_all_required_screens_are_present_once(self):
        self.assertEqual(
            [item.screen for item in NAVIGATION_ITEMS],
            [
                ScreenId.DASHBOARD,
                ScreenId.MODULES,
                ScreenId.NETWORK,
                ScreenId.JOBS,
                ScreenId.EVENTS,
                ScreenId.SYSTEM,
            ],
        )

    def test_selection_reports_real_navigation_changes(self):
        state = NavigationState()

        self.assertTrue(state.select("jobs"))
        self.assertIs(state.current, ScreenId.JOBS)
        self.assertFalse(state.select(ScreenId.JOBS))

    def test_unknown_screen_is_rejected(self):
        with self.assertRaises(ValueError):
            NavigationState("settings")


if __name__ == "__main__":
    unittest.main()
