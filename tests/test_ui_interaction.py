import tempfile
import gc
import tkinter as tk
import unittest
from pathlib import Path
from tkinter import ttk
from unittest.mock import Mock
from types import SimpleNamespace

from app.ui.controller import RefreshController
from app.ui.navigation import ScreenId
from app.ui.preferences import UISettings, UISettingsStore, normalize_settings
from app.ui.sound import TouchFeedbackBindings
from app.ui.viewmodels import build_ui_snapshot
from app.ui.window import OSYNWindow, SCREEN_TITLES
from app.ui.device_screens import MicrocontrolScreen
from app.ui.appliance_screens import SettingsScreen
from tests.test_ui_viewmodels import sample_payloads


class TouchBindingTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('affichage Tk indisponible')
        self.feedback = Mock()
        self.bindings = TouchFeedbackBindings(self.root, self.feedback)
        self.action = Mock()
        self.button = ttk.Button(self.root, text='Action', command=self.action)
        self.button.pack()
        self.root.update()

    def tearDown(self):
        if hasattr(self, 'bindings'):
            self.bindings.close()
            self.root.destroy()

    def tap(self):
        self.button.event_generate('<ButtonPress-1>', x=5, y=5)
        self.button.event_generate('<ButtonRelease-1>', x=5, y=5)
        self.root.update()

    def test_one_real_activation_one_beep_programmatic_invoke_silent(self):
        self.tap()
        self.action.assert_called_once()
        self.feedback.press.assert_called_once()
        self.button.invoke()
        self.root.update()
        self.assertEqual(self.action.call_count, 2)
        self.feedback.press.assert_called_once()

    def test_disabled_cancelled_and_redrawn_buttons_are_silent(self):
        self.button.state(('disabled',))
        self.tap()
        self.button.state(('!disabled',))
        self.button.event_generate('<ButtonPress-1>', x=5, y=5)
        self.button.event_generate('<Leave>', state=0x100)
        self.button.event_generate('<ButtonRelease-1>', x=-10, y=-10)
        self.root.update()
        self.action.assert_not_called()
        self.feedback.press.assert_not_called()

    def test_action_can_destroy_button_without_losing_feedback(self):
        self.button.configure(command=self.button.destroy)
        self.tap()
        self.feedback.press.assert_called_once()

    def test_explicit_sound_test_never_adds_another_feedback_tone(self):
        self.button._osyn_explicit_sound = True
        self.tap()
        self.action.assert_called_once()
        self.feedback.press.assert_not_called()


class ApplianceInteractionTests(unittest.TestCase):
    def tearDown(self):
        # Tk image/variable cycles must be collected on the owning thread before
        # a later test starts a worker that could trigger the cyclic collector.
        self.doCleanups()
        gc.collect()

    def test_sound_settings_migrate_conservatively(self):
        self.assertTrue(normalize_settings({}).ui_sounds)
        self.assertTrue(normalize_settings({'ui_sounds': 'false'}).ui_sounds)
        self.assertFalse(normalize_settings({'ui_sounds': False}).ui_sounds)

    def test_async_sound_error_is_visible_even_when_controller_state_is_unchanged(self):
        screen = MicrocontrolScreen.__new__(MicrocontrolScreen)
        screen._selected_device_id = None
        screen._render_key = ()
        screen._sound_job_id = 'sound-job'
        screen._message = Mock()
        screen._show_current = Mock()
        snapshot = SimpleNamespace(microcontrol=SimpleNamespace(controllers=(), current={}), jobs=(
            SimpleNamespace(identifier='sound-job', state='FAILED', error='CONTROLLER_UNAVAILABLE', visual=None),))
        screen.render(snapshot)
        screen._show_current.assert_not_called()
        self.assertIn('CONTROLLER_UNAVAILABLE', screen._message.configure.call_args.kwargs['text'])

    def test_settings_distinguish_enabled_sound_from_ready_hardware(self):
        screen = SettingsScreen.__new__(SettingsScreen)
        screen.settings = UISettings()
        screen._sound_status = Mock()
        for current, expected in (({'connected': True}, 'En attente'),
                                  ({'controller_ready': True, 'capabilities': ['buzzer']}, 'prêt'),
                                  ({'controller_ready': True, 'capabilities': []}, 'mise à jour'),
                                  ({}, 'branchez')):
            screen.render(SimpleNamespace(microcontrol=SimpleNamespace(current=current)))
            self.assertIn(expected, screen._sound_status.configure.call_args.kwargs['text'])

    def test_all_screens_render_and_appliance_survives_notifications(self):
        snapshot = build_ui_snapshot(**dict(zip(
            ('status_payload', 'modules_payload', 'runtime_payload', 'jobs_payload', 'events_payload', 'config_payload'),
            sample_payloads())))
        refresh = RefreshController(lambda: snapshot)
        self.addCleanup(refresh.close)
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        try:
            probe = tk.Tk()
        except tk.TclError:
            self.skipTest('affichage Tk indisponible')
        probe.destroy()
        window = OSYNWindow(refresh, appliance=True,
                            settings_store=UISettingsStore(Path(directory.name) / 'settings.json'))
        self.addCleanup(window._close_window)
        window.root.update()
        window._render(snapshot)
        window.root.update()
        self.assertEqual(window.root.winfo_class().casefold(), 'osynappliance')
        self.assertEqual(window.root.cget('cursor'), 'none')
        self.assertTrue(window.root.attributes('-fullscreen'))
        self.assertEqual(str(window._toast_overlay.window.transient()), str(window.root))
        for screen in ScreenId:
            window._select_screen(screen)
            window.root.update()
            self.assertTrue(window._screens[screen].winfo_viewable())
            self.assertEqual(window._title_label.cget('text'), '' if screen is ScreenId.HOME else SCREEN_TITLES[screen])
        window._toast_queue.push_device_event('device.connected', {'device_id': 'test', 'name': 'Test'})
        window._toast_overlay.update()
        window.root.update()
        self.assertTrue(window.root.attributes('-fullscreen'))
        settings = window._screens[ScreenId.SETTINGS]
        settings._sound_button.invoke()
        self.assertFalse(window.settings_store.load().ui_sounds)
        self.assertFalse(window.settings.ui_sounds)
        self.assertEqual(window.root.bind('<Escape>'), '')


if __name__ == '__main__':
    unittest.main()
