import tempfile
import unittest
from pathlib import Path

from app.power.battery import read_battery_status


class BatteryStatusTests(unittest.TestCase):
    def test_missing_power_supply_root_is_cleanly_unavailable(self):
        with tempfile.TemporaryDirectory() as directory:
            missing = Path(directory) / "missing"

            status = read_battery_status(missing)

        self.assertFalse(status.available)
        self.assertIsNone(status.percentage)
        self.assertEqual(status.state, "UNAVAILABLE")

    def test_real_battery_type_with_capacity_is_reported(self):
        with tempfile.TemporaryDirectory() as directory:
            battery = Path(directory) / "BAT0"
            battery.mkdir()
            (battery / "type").write_text("Battery\n", encoding="utf-8")
            (battery / "capacity").write_text("73\n", encoding="utf-8")
            (battery / "status").write_text("Not charging\n", encoding="utf-8")

            status = read_battery_status(directory)

        self.assertTrue(status.available)
        self.assertEqual(status.percentage, 73)
        self.assertEqual(status.state, "NOT_CHARGING")
        self.assertEqual(status.source, "BAT0")

    def test_ac_supply_and_invalid_battery_are_not_claimed(self):
        with tempfile.TemporaryDirectory() as directory:
            mains = Path(directory) / "AC"
            mains.mkdir()
            (mains / "type").write_text("Mains\n", encoding="utf-8")
            (mains / "capacity").write_text("100\n", encoding="utf-8")
            broken = Path(directory) / "BAT0"
            broken.mkdir()
            (broken / "type").write_text("Battery\n", encoding="utf-8")
            (broken / "capacity").write_text("unknown\n", encoding="utf-8")

            status = read_battery_status(directory)

        self.assertFalse(status.available)
        self.assertIn("BAT0", status.error)


if __name__ == "__main__":
    unittest.main()
