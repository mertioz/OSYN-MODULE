import unittest

from app.ui.design import WINDOW_HEIGHT, WINDOW_WIDTH, shell_layout


class ApplianceLayoutTests(unittest.TestCase):
    def test_target_layout_fits_five_large_touch_destinations(self):
        layout = shell_layout()

        self.assertEqual((layout.width, layout.height), (1024, 600))
        self.assertEqual((layout.width, layout.height), (WINDOW_WIDTH, WINDOW_HEIGHT))
        self.assertEqual(layout.dock_items, 5)
        self.assertGreaterEqual(layout.dock_item_width, 120)
        self.assertGreater(layout.content_height, 400)
        self.assertTrue(layout.touch_friendly)

    def test_invalid_layout_dimensions_are_rejected(self):
        with self.assertRaises(ValueError):
            shell_layout(width=0)


if __name__ == "__main__":
    unittest.main()
