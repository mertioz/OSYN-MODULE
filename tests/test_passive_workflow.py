import gc
import sqlite3
import tempfile
import threading
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from app.captures.analysis import analyze
from app.captures.models import Capture, ToolKind
from app.captures.passive import PassiveDecoder
from app.captures.store import CaptureStore
from app.configuration import RuntimeSettings
from app.runtime.jobs import JobContext
from app.runtime.service import RuntimeService
from app.runtime.storage import MemoryStore
from app.tools.models import ToolError, TOOLS
from app.tools.observers import ObserverService, ObservationBuffer
from app.tools.rfid_search import parse_hf
from app.tools.service import ToolsService
from firmware.pico_controller.osyn_controller.observer import EdgeObserver, ActivityDetector
from firmware.pico_controller.osyn_controller.infrared import Infrared
from tests.test_capture_firmware import Clock, Pin
from tests.test_captures import nec_pulses
from tests import test_tools_backends


def card(uid="11223344", blocks=None):
    return analyze(Capture(ToolKind.RFID, "MIFARE Classic", {"uid": uid, "blocks": blocks or [None] * 20},
                           decoded={"uid": uid, "block_count": 20, "frequency_hz": 13560000},
                           title="MIFARE Classic Mini", hardware={"backend": "proxmark3-legacy", "band": "hf"}))


def emit(observer, pin, clock, pulses=None):
    clock.now += 25000
    pin.toggle()
    for duration in pulses or nec_pulses():
        clock.now += duration
        pin.toggle()
    clock.now += 21000
    observer.service()


class RFIDScanTests(unittest.TestCase):
    def adapter(self):
        adapter, _, _ = test_tools_backends.ProxmarkTests().classic_setup()
        adapter._probe = Mock(return_value={"backend": "proxmark3-legacy"})
        adapter.lf = Mock()
        adapter.lf.detect_hf.return_value = {"uid": "11223344", "technology": "MIFARE Classic Mini", "block_count": 20}
        adapter.lf.detect.return_value = {"uid": "0102030405", "technology": "EM410x", "block_count": None}
        return adapter, JobContext("scan", threading.Event(), lambda *args: None)

    def test_one_route_and_hf_first(self):
        self.assertEqual(sum(t.kind is ToolKind.RFID for t in TOOLS), 1)
        self.assertNotIn(ToolKind.LF, [t.kind for t in TOOLS])
        adapter, context = self.adapter()
        found = adapter.capture("rfid", context, band="auto")
        self.assertEqual(found.decoded["frequency_hz"], 13560000)
        adapter.lf.detect.assert_not_called()

    def test_lf_only_after_confirmed_hf_no_card(self):
        adapter, context = self.adapter()
        adapter.lf.detect_hf.side_effect = ToolError("NO_CARD", "none")
        found = adapter.capture("rfid", context, band="auto")
        self.assertEqual(found.kind, ToolKind.LF)
        self.assertEqual(found.raw["uid"], "0102030405")
        self.assertEqual(found.decoded["frequency_hz"], 125000)
        self.assertEqual(adapter.lf.mock_calls[:2], [unittest.mock.call.detect_hf(adapter._candidate(), context), unittest.mock.call.detect(adapter._candidate(), context)])

    def test_hf_error_timeout_disconnect_exception_never_falls_back(self):
        for error in (ToolError("HF_PROTOCOL", "bad"), ToolError("PROXMARK_TIMEOUT", "timeout"),
                      ToolError("DEVICE_DISCONNECTED", "gone"), RuntimeError("backend")):
            adapter, context = self.adapter()
            adapter.lf.detect_hf.side_effect = error
            with self.assertRaises(type(error)):
                adapter.capture("rfid", context, band="auto")
            adapter.lf.detect.assert_not_called()
            self.assertEqual(adapter.ownership.snapshot(), {})

    def test_generic_parser_does_not_misclassify_unknown_output_as_absence(self):
        with self.assertRaises(ToolError) as error:
            parse_hf("UID: incomplete")
        self.assertEqual(error.exception.code, "HF_PROTOCOL")
        with self.assertRaises(ToolError) as error:
            parse_hf("no known/supported 13.56 MHz tags found")
        self.assertEqual(error.exception.code, "NO_CARD")
        output = "UID: 11 22 33 44\nATQA: 00 04\nSAK: 08\nValid ISO14443A Tag Found - Quiting Search"
        found = parse_hf(output)
        self.assertEqual((found["block_count"], found["frequency_hz"], found["atqa"]), (64, 13560000, "0004"))

    def test_non_14a_tag_is_kept_even_without_uid(self):
        result = parse_hf("Valid ISO15693 Tag Found - Quiting Search")
        self.assertEqual(result["technology"], "ISO 15693")
        self.assertNotIn("uid", result)


class ObservationHistoryTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.store = CaptureStore(Path(self.directory.name) / "library.sqlite")

    def tearDown(self):
        self.directory.cleanup()

    def test_stable_identity_timestamps_and_protocol_metadata(self):
        first = self.store.observe(card())
        second = self.store.observe(replace(card(), created_at="2026-09-11T12:00:00+00:00"))
        self.assertEqual(first.identifier, second.identifier)
        self.assertEqual(second.decoded["observation"]["count"], 2)
        restored = CaptureStore(self.store.path).load(first.identifier)
        self.assertEqual(restored.decoded["frequency_hz"], 13560000)
        self.assertEqual(len(self.store.recent("rfid")), 1)

    def test_partial_autosave_and_distinct_changed_dumps(self):
        source = self.store.observe(card())
        partial = replace(source, raw={**source.raw, "blocks": ["11" * 16] + [None] * 19})
        self.store.observe(partial, sighting=False)
        self.assertEqual(self.store.load(source.identifier).state.value, "PARTIAL")
        full = replace(source, raw={**source.raw, "blocks": ["11" * 16] * 20})
        self.store.observe(full, sighting=False)
        self.store.observe(card())
        self.assertEqual(self.store.load(source.identifier).state.value, "COMPLETE")
        changed = self.store.observe(replace(full, raw={**full.raw, "blocks": ["22" * 16] * 20}), sighting=False)
        self.assertNotEqual(changed.identifier, source.identifier)
        self.assertEqual(len(self.store.recent("rfid")), 2)
        self.assertEqual(self.store.load(source.identifier).raw["blocks"][0], "11" * 16)

    def test_retention_and_timestamp_bounds(self):
        self.store.HISTORY_LIMIT = 5
        for index in range(30):
            self.store.observe(card(f"{index:08X}"))
        self.assertEqual(len(self.store.recent("rfid")), 5)
        for _ in range(80):
            capture = self.store.observe(card("ABCDEF01"))
        self.assertEqual(len(capture.decoded["observation"]["timestamps"]), 32)
        self.assertEqual(capture.decoded["observation"]["count"], 80)

    def test_changed_recovered_key_retains_a_distinct_private_dump(self):
        source = card(blocks=["11" * 16] * 20)
        first = self.store.observe(replace(source, decoded={**source.decoded, "credentials": {"0": {"a": "AAAAAAAAAAAA"}}}))
        second = self.store.observe(replace(source, decoded={**source.decoded, "credentials": {"0": {"a": "BBBBBBBBBBBB"}}}), sighting=False)
        self.assertNotEqual(first.identifier, second.identifier)
        self.assertEqual(self.store.load(first.identifier).decoded["credentials"]["0"]["a"], "AAAAAAAAAAAA")

    def test_service_detection_persists_without_save_and_partial_export_denied(self):
        runtime = RuntimeService(RuntimeSettings(), store=MemoryStore())
        try:
            proxmark = Mock()
            proxmark.capture.return_value = card()
            service = ToolsService(runtime, Mock(), proxmark, store=self.store)
            job = service.capture("rfid")
            self.assertEqual(runtime.jobs_manager.wait(job.id, 3).state.value, "SUCCEEDED")
            proxmark.capture.assert_called_once()
            self.assertEqual(proxmark.capture.call_args.kwargs["band"], "auto")
            capture = service.current("rfid")
            self.assertEqual(self.store.load(capture.identifier).raw, capture.raw)
            with self.assertRaises(ToolError):
                service.export("rfid", Path(self.directory.name) / "partial.osyn")
            full = replace(capture, raw={**capture.raw, "blocks": ["11" * 16] * 20})
            service._remember(full)
            target = Path(self.directory.name) / "office.osyn"
            job = service.export("rfid", target, title="Office")
            self.assertEqual(runtime.jobs_manager.wait(job.id, 3).state.value, "SUCCEEDED")
            self.assertEqual(Capture.decode(target.read_bytes()).title, "Office")
            job = service.export("rfid", target, title="Office")
            self.assertEqual(runtime.jobs_manager.wait(job.id, 3).state.value, "FAILED")
            self.assertEqual(len(list(Path(self.directory.name).glob("*.osyn"))), 1)
        finally:
            runtime.close()

    def test_background_signal_does_not_replace_selected_capture(self):
        runtime = RuntimeService(RuntimeSettings(), store=MemoryStore())
        try:
            service = ToolsService(runtime, Mock(), Mock(), store=self.store)
            capture = PassiveDecoder().decode("infrared", {"pulses_us": nec_pulses(), "truncated": False})
            service._publish(capture)
            other = replace(capture, identifier="a" * 32)
            service.record_passive(other)
            self.assertEqual(service.current("infrared").identifier, capture.identifier)
        finally:
            runtime.close()


class ContinuousIRTests(unittest.TestCase):
    def test_irq_ring_decodes_and_keeps_listening_after_poll(self):
        clock, pin = Clock(), Pin(13)
        observer = EdgeObserver(SimpleNamespace(), clock, pin)
        observer.start()
        emit(observer, pin, clock)
        result = observer.poll()
        self.assertEqual(result["events"][0]["pulses_us"], nec_pulses())
        self.assertTrue(result["receiving"])
        self.assertIsNotNone(pin.handler)
        capture = PassiveDecoder().decode("infrared", result["events"][0])
        self.assertEqual(capture.protocol, "NEC")

    def test_noise_raw_fallback_and_repeat_link(self):
        decoder = PassiveDecoder()
        self.assertIsNone(decoder.decode("infrared", {"pulses_us": [100, 100, 100], "truncated": False}))
        raw = decoder.decode("infrared", {"pulses_us": [300] * 9, "truncated": False})
        self.assertEqual(raw.protocol, "IR inconnu")
        full = decoder.decode("infrared", {"pulses_us": nec_pulses(), "truncated": False, "age_ms": 100})
        repeat = decoder.decode("infrared", {"pulses_us": [9000, 2250, 560], "truncated": False})
        self.assertTrue(repeat.decoded["repeat"])
        self.assertEqual(repeat.decoded["command"], full.decoded["command"])

    def test_queue_remains_bounded_without_host_and_overflow_recovers(self):
        clock, pin = Clock(), Pin(13)
        observer = EdgeObserver(SimpleNamespace(), clock, pin)
        observer.start()
        for index in range(1000):
            pulses = nec_pulses()
            pulses[3] = 1690 if index % 2 else 560
            emit(observer, pin, clock, pulses)
        self.assertEqual(len(observer.frames), 8)
        self.assertEqual(observer.dropped, 992)
        for _ in range(3000):
            clock.now += 100
            pin.toggle()
        observer.service()
        self.assertFalse(observer.overflow)
        self.assertTrue(observer.enabled)
        self.assertEqual(len(observer.durations), 2048)

    def test_holding_remote_preserves_full_command_and_counts_before_usb(self):
        clock, pin = Clock(), Pin(13)
        observer = EdgeObserver(None, clock, pin)
        observer.start()
        emit(observer, pin, clock)
        for _ in range(100):
            emit(observer, pin, clock, [9000, 2250, 560])
        events = observer.poll()["events"]
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["count"], 101)
        self.assertEqual(events[0]["pulses_us"], nec_pulses())
        self.assertEqual(observer.dropped, 0)

    def test_tx_suppresses_self_echo_then_resumes_and_pwm_off(self):
        clock = Clock()
        pwm = Mock()
        ir = Infrared(SimpleNamespace(Pin=Pin, PWM=Mock(return_value=pwm)), clock)
        ir.observe()
        ir.transmit([500, 500, 500])
        self.assertEqual(ir.tx.value(), 0)
        self.assertFalse(ir.observer.enabled)
        self.assertFalse(ir.observe()["receiving"])
        clock.now += 151000
        ir.service()
        self.assertTrue(ir.observer.enabled)
        self.assertEqual(ir.observe()["events"], [])
        pwm.deinit.assert_called_once()


class ObserverLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.runtime = RuntimeService(RuntimeSettings(), store=MemoryStore())
        self.now = [0.0]
        self.paused = [False]
        self.pico = Mock()
        self.poll = Mock(return_value={"receiving": True, "events": []})
        self.radio = Mock(side_effect=ToolError("CC1101_REGISTERS", "SPI fail"))
        self.service = ObserverService(self.runtime, self.pico, Mock(), enabled=True, paused=lambda: self.paused[0],
                                       clock=lambda: self.now[0], backends={"infrared": self.poll, "subghz": self.radio})

    def tearDown(self):
        self.service.close()
        self.runtime.close()

    def test_failed_preflight_is_honest_and_other_receiver_independent(self):
        self.service.tick()
        states = self.service.snapshot()
        self.assertEqual(states["infrared"]["state"], "RUNNING")
        self.assertEqual(states["subghz"]["state"], "UNAVAILABLE")
        self.assertEqual(states["e07"]["state"], "NOT INSTALLED")
        self.service.tick()
        self.assertEqual(self.radio.call_count, 1)
        self.radio.side_effect = None
        self.radio.return_value = {"receiving": True, "events": []}
        self.now[0] = 3
        self.service.tick()
        self.assertEqual(self.service.snapshot()["subghz"]["state"], "RUNNING")
        self.pico.transmit.assert_not_called()

    def test_maintenance_stop_resume_and_foreground_ownership(self):
        self.service.tick()
        self.paused[0] = True
        self.service.tick()
        self.pico.stop_observers.assert_called_once()
        self.assertEqual(self.service.snapshot()["infrared"]["state"], "PAUSED")
        self.paused[0] = False
        self.service.tick()
        self.assertEqual(self.poll.call_count, 2)
        with self.runtime.jobs_manager.background_resources("foreground", ("pico",)) as acquired:
            self.assertTrue(acquired)
            self.now[0] = 10
            self.service.tick()
            self.assertEqual(self.poll.call_count, 2)

    def test_reconnect_backoff_and_no_idle_job_storage(self):
        self.poll.side_effect = ToolError("PICO_UNAVAILABLE", "unplugged")
        self.service.tick()
        self.now[0] = 1
        self.service.tick()
        self.assertEqual(self.poll.call_count, 1)
        self.poll.side_effect = None
        self.now[0] = 3
        self.service.tick()
        self.assertEqual(self.service.snapshot()["infrared"]["state"], "RUNNING")
        self.assertEqual(self.runtime.jobs_manager.list(), [])

    def test_successful_link_wakes_ir_without_resetting_failed_radio_backoff(self):
        self.service._next = {"infrared": 60, "subghz": 60}
        self.service.link_ready()
        self.service.tick()
        self.poll.assert_called_once()
        self.radio.assert_not_called()

    def test_repeat_aggregation_reduces_storage_writes(self):
        sink = Mock()
        buffer = ObservationBuffer(sink, clock=lambda: self.now[0])
        decoder = PassiveDecoder()
        capture = decoder.decode("infrared", {"pulses_us": nec_pulses(), "truncated": False})
        for _ in range(1000):
            buffer.add(capture)
        sink.assert_called_once()
        self.now[0] = 31
        buffer.flush()
        self.assertEqual(sink.call_count, 2)
        self.assertEqual(sink.call_args.args[1], 999)
        buffer.flush(force=True)
        self.assertEqual(sink.call_count, 2)

    def test_future_second_radio_has_its_own_profile_and_backoff(self):
        from app.captures.radio_profiles import WatchProfile
        sink = Mock()
        event = {"activity": True, "rssi_peak_dbm": -60, "rssi_average_dbm": -66, "duration_ms": 300}
        second = ObserverService(self.runtime, self.pico, sink, enabled=True,
            backends={"subghz": self.radio, "e07": lambda: {"receiving": True, "activity": [event]}},
            profiles={"e07": WatchProfile("e07", "868 MHz", 868350000)})
        second.tick()
        self.assertEqual(second.snapshot()["e07"]["state"], "RUNNING")
        self.assertEqual(second.snapshot()["subghz"]["state"], "UNAVAILABLE")
        self.assertEqual(sink.call_args.args[0].raw["frequency_hz"], 868350000)
        second.close()

    def test_activity_threshold_hysteresis_and_aggregation(self):
        detector = ActivityDetector()
        diff = lambda a, b: a - b
        for tick in range(1000):
            self.assertIsNone(detector.sample(-90, tick * 50, diff))
        self.assertIsNone(detector.sample(-70, 50000, diff))
        self.assertIsNone(detector.sample(-80, 50050, diff))
        self.assertIsNone(detector.sample(-73, 50100, diff))
        result = detector.sample(-90, 50200, diff)
        self.assertEqual(result["rssi_peak_dbm"], -70)
        self.assertEqual(result["duration_ms"], 200)
        capture = PassiveDecoder().decode("subghz", result)
        from app.captures.semantics import replay_compatibility
        self.assertFalse(replay_compatibility(capture)["supported"])
        self.assertNotIn("pulses_us", capture.raw)


if __name__ == "__main__":
    unittest.main()
