import gc
import queue
import tempfile
import threading
import time
import tkinter as tk
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from app.configuration import OSYNConfig, RuntimeSettings
from app.runtime.service import RuntimeService
from app.runtime.storage import MemoryStore
from app.ui.controller import RefreshController
from app.ui.data import OSYNUIDataProvider
from app.ui.state_cache import BackendCache
from app.ui.sound import KEYBOARD_TOUCH, NORMAL_TOUCH, TOOLS_TOUCH, PressFeedback, KeyboardFeedbackBindings
from app.ui.theme import configure_osyn_theme
from app.ui.python_screen import PythonScreen
from app.python_runner.runner import PythonRunner
from app.ui.virtual_keyboard import VirtualKeyboardController
from app.captures.store import CaptureStore
from app.captures.passive import PassiveDecoder
from app.tools.service import ToolsService
from app.tools.observers import ObservationBuffer
from tests.test_ui_viewmodels import sample_payloads, build_sample_snapshot
from tests.test_captures import nec_pulses


def wait_until(predicate, timeout=2):
    end = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() >= end:
            raise AssertionError("deadline exceeded")
        time.sleep(.005)


class CacheResponsivenessTests(unittest.TestCase):
    def test_slow_network_cannot_block_system_cache_or_local_projection(self):
        gate = threading.Event()
        network = Mock(side_effect=lambda: (gate.wait(2), {"status": "AVAILABLE"})[1])
        changed = Mock()
        cache = BackendCache({"network": (network, 30), "status": (lambda: {"status": "AVAILABLE"}, 15)}, changed)
        try:
            cache.schedule_due()
            wait_until(lambda: "status" in cache.snapshot())
            start = time.monotonic()
            for _ in range(1000):
                cache.snapshot()
                cache.schedule_due()
            self.assertLess(time.monotonic() - start, .2)
            network.assert_called_once()
        finally:
            gate.set()
            cache.close()

    def test_backend_deadlines_coalesce_and_stop_without_timer_threads(self):
        now = [0.0]
        load = Mock(return_value={"status": "AVAILABLE"})
        signal = Mock()
        cache = BackendCache({"status": (load, 15)}, signal, clock=lambda: now[0])
        cache.schedule_due()
        wait_until(lambda: signal.call_count == 1)
        for step in range(1, 60):
            now[0] = step / 4
            cache.schedule_due()
        self.assertEqual(load.call_count, 1)
        now[0] = 15
        cache.schedule_due()
        wait_until(lambda: load.call_count == 2)
        cache.close()
        now[0] = 1000
        cache.schedule_due()
        self.assertEqual(load.call_count, 2)

    def test_unchanged_revision_does_not_submit_repeated_snapshot_work(self):
        revision = [1]
        loader = Mock(return_value=build_sample_snapshot())
        controller = RefreshController(loader, revision=lambda: revision[0])
        try:
            controller.request_refresh()
            wait_until(lambda: not controller.pending)
            for _ in range(500):
                self.assertFalse(controller.request_refresh())
            loader.assert_called_once()
            revision[0] += 1
            self.assertTrue(controller.request_refresh(rerun=True))
            wait_until(lambda: loader.call_count == 2)
        finally:
            controller.close()

    def test_event_during_snapshot_has_one_followup_and_no_lost_update(self):
        entered, release = threading.Event(), threading.Event()
        rev = [0]
        calls = []
        def load():
            calls.append(rev[0])
            if len(calls) == 1:
                entered.set()
                release.wait(2)
            return build_sample_snapshot()
        controller = RefreshController(load, revision=lambda: rev[0])
        try:
            controller.request_refresh()
            entered.wait(1)
            rev[0] = 1
            for _ in range(20):
                controller.request_refresh(rerun=True)
            release.set()
            wait_until(lambda: len(calls) == 2)
            wait_until(lambda: not controller.pending)
            self.assertFalse(controller.request_refresh())
        finally:
            release.set()
            controller.close()

    def test_cached_loader_never_invokes_slow_backends_or_storage(self):
        runtime = RuntimeService(RuntimeSettings(), store=MemoryStore())
        status, modules, health, jobs, events, config = sample_payloads(False)
        app = Mock()
        app.status.return_value, app.modules.return_value, app.effective_config.return_value = status, modules, config
        network = Mock(return_value={})
        provider = OSYNUIDataProvider(app, runtime, network_provider=network, usb_provider=lambda: {"shared": {}},
            microcontrol_provider=lambda: {}, tools_provider=lambda: {}, activity_provider=runtime.ui_activity)
        provider.start_cached()
        try:
            wait_until(lambda: len(provider._backend_cache.snapshot()) == 5)
            counts = (app.status.call_count, app.modules.call_count, network.call_count)
            with patch.object(runtime, "health", side_effect=AssertionError("storage access")):
                for _ in range(20):
                    provider.load_cached()
            self.assertEqual(counts, (app.status.call_count, app.modules.call_count, network.call_count))
        finally:
            provider.close()
            runtime.close()

    def test_notifications_are_live_bounded_and_never_persisted(self):
        runtime = RuntimeService(RuntimeSettings(), store=MemoryStore())
        try:
            sub = runtime.events_bus.subscribe(capacity=2)
            for _ in range(100):
                runtime.events_bus.changed("tools")
            self.assertEqual(runtime.events_bus.snapshot(), [])
            self.assertEqual(runtime.store.list_events(), [])
            self.assertEqual(sub.get(timeout=0).event_type, "state.changed")
            sub.get(timeout=0)
            with self.assertRaises(queue.Empty):
                sub.get(timeout=0)
            sub.close()
        finally:
            runtime.close()

    def test_observer_repeat_is_visible_before_the_next_storage_batch(self):
        with tempfile.TemporaryDirectory() as directory:
            runtime = RuntimeService(RuntimeSettings(), store=MemoryStore())
            store = CaptureStore(Path(directory) / "capture.sqlite")
            service = ToolsService(runtime, Mock(), Mock(), store=store)
            buffer = ObservationBuffer(service.record_passive, clock=lambda: 0)
            capture = PassiveDecoder().decode("infrared", {"pulses_us": nec_pulses(), "truncated": False})
            try:
                pending = buffer.add(capture)
                service.live_observation(capture, pending)
                before = runtime.events_bus.revision
                later = replace(capture, created_at="2026-09-12T10:00:00+00:00")
                pending = buffer.add(later)
                service.live_observation(later, pending)
                self.assertEqual(service._recent["infrared"][0]["count"], 2)
                self.assertEqual(service._recent["infrared"][0]["last_seen"], later.created_at)
                self.assertEqual(store.recent("infrared")[0]["count"], 1)
                self.assertEqual(buffer.writes, 1)
                self.assertGreater(runtime.events_bus.revision, before)
                self.assertEqual(service._captures, {})
            finally:
                runtime.close()


class KeyboardInteractionTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest("Tk unavailable")
        self.root.geometry("1024x600")
        configure_osyn_theme(self.root)
        self.play = Mock()
        self.feedback = PressFeedback(self.play, clock=time.monotonic)
        self.bindings = KeyboardFeedbackBindings(self.root, self.feedback)
        self.keyboard = VirtualKeyboardController(self.root, self.root)
        self.runner = PythonRunner(OSYNConfig().python_runner)
        self.screen = PythonScreen(self.root, self.runner)
        self.screen.pack(fill="both", expand=True)
        self.root.update()

    def tearDown(self):
        if hasattr(self, "root"):
            self.screen.close()
            self.keyboard.close()
            self.bindings.close()
            self.feedback.close()
            self.root.destroy()
        gc.collect()

    def key(self, keysym, state=None, native=False):
        options = {"keysym": keysym, "time": 123 if native else 0}
        if state is not None:
            options["state"] = state
        self.screen._editor.event_generate("<KeyPress>", **options)
        self.root.update()

    def test_editor_title_gutter_and_placeholder_delegate_focus_synchronously(self):
        editor = self.screen._editor
        self.root.focus_force()  # Test harness brings its test window forward.
        for surface in (editor.master.winfo_children()[0], self.screen._line_numbers, self.screen._placeholder):
            self.root.focus_set()
            self.screen._focus_editor(SimpleNamespace(widget=surface, y_root=editor.winfo_rooty() + 4))
            self.assertIs(self.root.focus_get(), editor)
            self.key("a")
        self.assertEqual(editor.get("1.0", "end-1c"), "aaa")

    def test_native_editing_shortcuts_and_observer_never_swallow_input(self):
        self.root.focus_force()
        self.screen._focus_editor()
        self.keyboard.show_for(self.screen._editor)
        for key in ("a", "b", "1", "space", "parenleft", "parenright", "Return", "x", "BackSpace", "Left", "Right"):
            self.key(key, native=True)
        self.assertEqual(self.screen._editor.get("1.0", "end-1c"), "ab1 ()\n")
        self.key("a", state=4)
        self.assertEqual(self.screen._editor.get("sel.first", "sel.last"), "ab1 ()\n")
        self.key("c", state=4)
        self.assertEqual(self.root.clipboard_get(), "ab1 ()\n")
        self.key("x", state=4)
        self.assertEqual(self.screen._editor.get("1.0", "end-1c"), "")
        self.key("v", state=4)
        self.assertEqual(self.screen._editor.get("1.0", "end-1c"), "ab1 ()\n")
        self.key("z", state=4)
        self.assertEqual(self.screen._editor.get("1.0", "end-1c"), "")
        self.assertIn("Text", self.screen._editor.bindtags())
        self.feedback._executor.submit(lambda: None).result(1)
        self.play.assert_called_with(1600, 12)

    def test_programmatic_and_synthetic_input_are_silent(self):
        self.root.focus_force()
        self.keyboard.show_for(self.screen._editor)
        self.screen._editor.insert("insert", "programmatic")
        self.key("b")
        self.screen._editor.event_generate("<KeyPress>", keysym="c", time=123, sendevent=True)
        self.root.update()
        self.play.assert_not_called()

    def test_disabled_and_unavailable_sound_never_block_typing(self):
        self.root.focus_force()
        self.keyboard.show_for(self.screen._editor)
        self.feedback.set_enabled(False)
        self.key("a", native=True)
        self.play.assert_not_called()
        self.feedback.set_enabled(True)
        self.play.side_effect = OSError("Pico absent")
        self.key("b", native=True)
        self.assertEqual(self.screen._editor.get("1.0", "end-1c"), "ab")

    def test_ir_updates_do_not_recreate_the_rfid_scan_button(self):
        from app.ui.tools_screen import ToolsScreen
        screen = ToolsScreen(self.root, Mock())
        screen.select("rfid")
        data = {"statuses": {"rfid": {"available": True}}, "recent": {"rfid": [], "infrared": []}}
        screen.render(SimpleNamespace(tools=data))
        original = screen._body.winfo_children()[0]
        screen.render(SimpleNamespace(tools={**data, "recent": {"rfid": [], "infrared": [{"id": "signal"}]}}))
        self.assertIs(screen._body.winfo_children()[0], original)


class KeyboardSoundBoundsTests(unittest.TestCase):
    def test_keyboard_is_deeper_shorter_and_has_no_backlog(self):
        self.assertLess(KEYBOARD_TOUCH.frequency_hz, TOOLS_TOUCH.frequency_hz)
        self.assertLess(KEYBOARD_TOUCH.duration_ms, NORMAL_TOUCH.duration_ms)
        release = threading.Event()
        play = Mock(side_effect=lambda *args: release.wait(2))
        feedback = PressFeedback(play)
        try:
            self.assertTrue(feedback.press(KEYBOARD_TOUCH))
            for _ in range(1000):
                self.assertFalse(feedback.press(KEYBOARD_TOUCH))
            release.set()
            feedback._executor.submit(lambda: None).result(2)
            play.assert_called_once_with(1600, 12)
        finally:
            release.set()
            feedback.close()


if __name__ == "__main__":
    unittest.main()
