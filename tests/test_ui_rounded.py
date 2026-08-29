import unittest

from app.ui.rounded import RoundedControlSpec, rounded_mask


class RoundedControlTests(unittest.TestCase):
    def test_mask_has_transparent_corners_border_and_fill(self):
        mask = rounded_mask(32, radius=10, border_width=1)

        self.assertEqual(mask[0][0], 0)
        self.assertEqual(mask[0][10], 1)
        self.assertEqual(mask[16][16], 2)
        self.assertEqual(mask[31][31], 0)

    def test_invalid_rounded_geometry_is_rejected(self):
        with self.assertRaises(ValueError):
            rounded_mask(12, radius=7)
        with self.assertRaises(ValueError):
            RoundedControlSpec(radius=4, border_width=4)


if __name__ == "__main__":
    unittest.main()
