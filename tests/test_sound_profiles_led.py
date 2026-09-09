import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from app.ui.preferences import UISettings, UISettingsStore
from app.ui.sound import PressFeedback, NORMAL_TOUCH, TOOLS_TOUCH, TouchFeedbackBindings
from firmware.pico_controller.osyn_controller.hardware import PicoHardware
from tests.test_capture_firmware import Pin, Clock


class ProfilesAndLEDTests(unittest.TestCase):
    def test_two_profiles_have_centralized_distinct_short_tones(self):
        play = Mock()
        now = [0]
        feedback = PressFeedback(play, clock=lambda: now[0])
        self.addCleanup(feedback.close)
        for profile in (NORMAL_TOUCH, TOOLS_TOUCH):
            self.assertTrue(feedback.press(profile))
            feedback._executor.submit(lambda: None).result(1)
            now[0] += 1
        self.assertEqual(play.call_args_list[0].args, (4000, 25))
        self.assertEqual(play.call_args_list[1].args, (2000, 35))

    def test_global_disable_survives_restart_and_overrides_both_profiles(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            for enabled in (False, True, False):
                UISettingsStore(path).save(UISettings(ui_sounds=enabled))
                restored = UISettingsStore(path).load()
                self.assertEqual(restored.ui_sounds, enabled)
                feedback = PressFeedback(Mock(), enabled=restored.ui_sounds)
                if not enabled:
                    self.assertFalse(feedback.press(NORMAL_TOUCH))
                    self.assertFalse(feedback.press(TOOLS_TOUCH))
                feedback.close()

    def test_tools_profile_has_no_queue_and_failure_does_not_block_future_actions(self):
        entered, release = threading.Event(), threading.Event()
        def slow(*args):
            entered.set()
            release.wait(1)
            raise OSError("fixture")
        feedback = PressFeedback(slow)
        self.addCleanup(feedback.close)
        self.assertTrue(feedback.press(TOOLS_TOUCH))
        entered.wait(1)
        for _ in range(50):
            self.assertFalse(feedback.press(NORMAL_TOUCH))
        release.set()
        feedback._executor.submit(lambda: None).result(2)
        self.assertFalse(feedback._busy)

    def test_profile_is_inherited_from_tool_surface_before_widget_disappears(self):
        tools = SimpleNamespace(_osyn_sound_profile=TOOLS_TOUCH, master=None)
        button = SimpleNamespace(master=tools)
        self.assertEqual(TouchFeedbackBindings._profile(button), TOOLS_TOUCH)
        self.assertEqual(TouchFeedbackBindings._profile(SimpleNamespace(master=None)), NORMAL_TOUCH)

    def test_led_boot_and_blink_cleanup_use_board_led_and_restore_on(self):
        machine = SimpleNamespace(Pin=Pin)
        hardware = PicoHardware(machine, Mock(), Mock(), Mock(), Clock(), Mock())
        self.assertEqual(hardware.led.number, "LED")
        self.assertTrue(hardware.led_get())
        hardware.led_set(False)
        self.assertTrue(hardware.led_blink(2, 20)["state"])
        self.assertTrue(hardware.led_get())
        hardware.time.sleep_ms = Mock(side_effect=KeyboardInterrupt)
        with self.assertRaises(KeyboardInterrupt):
            hardware.led_blink(2, 20)
        self.assertTrue(hardware.led_get())
