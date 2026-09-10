import json
import tempfile
import unittest
from pathlib import Path

from provisioning.usb_host import apply, restore, proposed_config, START


class USBHostProvisioningTests(unittest.TestCase):
    def test_cm5_overlay_does_not_prevent_explicit_pi3_host_configuration(self):
        original = b"dtoverlay=vc4-kms-v3d\n[cm5]\ndtoverlay=dwc2,dr_mode=host\n[all]\n"
        result = proposed_config(original)
        self.assertTrue(result.startswith(original))
        self.assertIn(START.encode(), result)
        self.assertEqual(result.count(b"dtoverlay=vc4-kms-v3d"), 1)
        self.assertEqual(proposed_config(result), result)

    def test_backup_restore_roundtrip_and_idempotence(self):
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "config.txt"
            state = Path(directory) / "state.json"
            original = b"# retain this\ndtoverlay=vc4-kms-v3d\n[all]"
            config.write_bytes(original)
            self.assertTrue(apply(config, state)["changed"])
            backup = state.read_bytes()
            self.assertFalse(apply(config, state)["changed"])
            self.assertEqual(backup, state.read_bytes())
            self.assertTrue(restore(config, state)["restored"])
            self.assertEqual(config.read_bytes(), original)
            self.assertFalse(restore(config, state)["restored"])
            self.assertTrue(apply(config, state)["changed"])
            self.assertEqual(backup, state.read_bytes())

    def test_foreign_edits_are_not_overwritten_during_apply_or_restore(self):
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "config.txt"
            state = Path(directory) / "state.json"
            config.write_text("[all]\n")
            apply(config, state)
            current = config.read_bytes() + b"# user edit\n"
            config.write_bytes(current)
            for operation in (apply, restore):
                with self.assertRaises(ValueError):
                    operation(config, state)
                self.assertEqual(config.read_bytes(), current)

    def test_conflicting_or_corrupt_configuration_is_rejected(self):
        with self.assertRaises(ValueError):
            proposed_config(b"[all]\ndtoverlay=dwc2,dr_mode=peripheral\n")
        with self.assertRaises(ValueError):
            proposed_config(START.encode())
