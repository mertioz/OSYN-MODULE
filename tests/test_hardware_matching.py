import unittest

from app.hardware.inventory import SerialDevice
from app.hardware.matching import DeviceMatcher, match_profiles


DEVICE = SerialDevice(
    device="/dev/ttyACM0",
    name="ttyACM0",
    description="OSYN USB CDC Interface",
    hwid="USB VID:PID=1234:5678",
    vid=0x1234,
    pid=0x5678,
    serial_number="ABC-123",
    manufacturer="OSYN Labs",
    product="Pico Bridge",
    location="1-2.3",
    interface="CDC Data",
)


class DeviceMatcherTests(unittest.TestCase):
    def test_empty_matcher_never_matches(self):
        self.assertFalse(DeviceMatcher().matches(DEVICE))

    def test_matches_vid(self):
        self.assertTrue(DeviceMatcher(vid=0x1234).matches(DEVICE))
        self.assertFalse(DeviceMatcher(vid=0x9999).matches(DEVICE))

    def test_matches_pid(self):
        self.assertTrue(DeviceMatcher(pid=0x5678).matches(DEVICE))
        self.assertFalse(DeviceMatcher(pid=0x9999).matches(DEVICE))

    def test_combines_vid_and_pid_with_and_semantics(self):
        self.assertTrue(DeviceMatcher(vid=0x1234, pid=0x5678).matches(DEVICE))
        self.assertFalse(DeviceMatcher(vid=0x1234, pid=0x0001).matches(DEVICE))

    def test_serial_number_is_case_insensitive_and_exact(self):
        self.assertTrue(DeviceMatcher(serial_number="abc-123").matches(DEVICE))
        self.assertFalse(DeviceMatcher(serial_number="ABC").matches(DEVICE))

    def test_manufacturer_uses_case_insensitive_substring(self):
        self.assertTrue(DeviceMatcher(manufacturer="osyn").matches(DEVICE))
        self.assertFalse(DeviceMatcher(manufacturer="other").matches(DEVICE))

    def test_product_uses_case_insensitive_substring(self):
        self.assertTrue(DeviceMatcher(product="pico").matches(DEVICE))

    def test_description_uses_case_insensitive_substring(self):
        self.assertTrue(DeviceMatcher(description="usb cdc").matches(DEVICE))

    def test_regex_searches_all_text_metadata(self):
        self.assertTrue(DeviceMatcher(pattern=r"ttyACM\d+").matches(DEVICE))
        self.assertTrue(DeviceMatcher(pattern=r"CDC Data").matches(DEVICE))
        self.assertFalse(DeviceMatcher(pattern=r"Proxmark").matches(DEVICE))

    def test_missing_metadata_does_not_create_false_positive(self):
        empty_device = SerialDevice(device=None)

        self.assertFalse(DeviceMatcher(product="pico").matches(empty_device))
        self.assertFalse(DeviceMatcher(pattern="pico").matches(empty_device))

    def test_invalid_regex_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "regex invalide"):
            DeviceMatcher(pattern="[")

    def test_match_profiles_returns_each_profile_candidates(self):
        other = SerialDevice(device="COM8", vid=0x2222, pid=0x3333)

        matches = match_profiles(
            (DEVICE, other),
            {
                "pico": DeviceMatcher(vid=0x1234),
                "proxmark": DeviceMatcher(vid=0x2222),
            },
        )

        self.assertEqual(matches["pico"], (DEVICE,))
        self.assertEqual(matches["proxmark"], (other,))


if __name__ == "__main__":
    unittest.main()
