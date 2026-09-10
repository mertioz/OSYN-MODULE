"""Synthetic card transitions; no reader, real identifiers or dictionary files."""
import threading
import unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock, patch

from app.captures.analysis import analyze
from app.captures.models import Capture, ToolKind
from app.runtime.jobs import JobContext, JobCancelled
from app.tools.classic_read import read_classic
from app.tools.models import ToolError
from app.tools.presence import LiveReadContext, TargetPresence, ReadPaused
from tests.test_passive_workflow import card


class Clock:
    def __init__(self):
        self.now = 0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class LiveCardTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.cancel = threading.Event()
        self.states = []
        self.context = LiveReadContext(JobContext("fixture", self.cancel, lambda *args: None), self.states.append)
        self.target = {"uid": "11223344", "block_count": 20}
        self.calls = []
        self.probes = 0
        self.snapshots = []
        self.reader = Mock(side_effect=self.read)
        self.detect_action = None
        self.publish_action = None
        self.patcher = patch("app.tools.classic_read.TargetPresence", self.guard)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)

    def guard(self, *args, **kwargs):
        return TargetPresence(*args, **kwargs, monotonic=self.clock, sleep=self.clock.sleep,
                              wait_seconds=0.3, interval=0.1)

    def detect(self):
        self.probes += 1
        if self.detect_action:
            self.detect_action()
        if self.target is None:
            raise ToolError("NO_CARD", "fixture")
        return dict(self.target)

    def read(self, block, slot, key):
        # This assertion catches even one auth accidentally started during loss.
        self.assertEqual(self.target, {"uid": "11223344", "block_count": 20})
        self.calls.append((block, slot, key))
        return "01" * 16 if key == "FFFFFFFFFFFF" else None

    def publish(self, capture):
        self.snapshots.append(capture)
        if self.publish_action:
            self.publish_action(capture)

    def run_read(self, source=None, keys=("FFFFFFFFFFFF",)):
        return read_classic(source or card(), self.context, keys, self.detect, self.reader,
                            on_partial=self.publish, monotonic=self.clock)

    def test_absent_card_never_starts_dictionary_even_with_saved_keys(self):
        self.target = None
        source = replace(card(), decoded={**card().decoded, "credentials": {"0": {"a": "FFFFFFFFFFFF"}}})
        result = self.run_read(source)
        self.reader.assert_not_called()
        self.assertEqual(result.decoded["credentials"], source.decoded["credentials"])
        self.assertIn("removed", self.states)
        self.assertGreaterEqual(self.probes, 3)
        self.assertLessEqual(self.probes, 5)

    def test_removal_mid_dictionary_stops_next_auth_and_preserves_key_and_block(self):
        def removed(value):
            if value.analysis["readable_blocks"]:
                self.target = None
        self.publish_action = removed
        result = self.run_read()
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(result.raw["blocks"][0], "01" * 16)
        self.assertEqual(result.decoded["credentials"]["0"]["a"], "FFFFFFFFFFFF")
        self.assertEqual(result.raw, self.snapshots[-1].raw)
        self.assertIn("removed", self.states)

    def test_same_uid_resumes_automatically_after_debounced_loss(self):
        removed = False
        def remove_once(value):
            nonlocal removed
            if not removed and value.analysis["readable_blocks"] == 1:
                removed = True
                self.target = None
        self.publish_action = remove_once
        def replace_card():
            if self.clock.now >= 0.3:
                self.target = {"uid": "11223344", "block_count": 20}
        self.detect_action = replace_card
        result = self.run_read()
        self.assertEqual(result.analysis["readable_blocks"], 20)
        self.assertIn("removed", self.states)
        self.assertEqual(self.states[-1], "reading")
        self.assertEqual(self.calls.count((0, "a", "FFFFFFFFFFFF")), 1)

    def test_one_rf_miss_debounces_without_losing_progress(self):
        def transient():
            if self.probes == 4:
                raise ToolError("NO_CARD", "fixture")
        self.detect_action = transient
        result = self.run_read()
        self.assertEqual(result.analysis["readable_blocks"], 20)
        self.assertNotIn("removed", self.states)
        self.assertIn("checking", self.states)

    def test_wrong_uid_after_partial_read_cannot_receive_next_auth(self):
        def swap(value):
            if value.analysis["readable_blocks"]:
                self.target = {"uid": "55667788", "block_count": 20}
        self.publish_action = swap
        with self.assertRaises(ToolError) as error:
            self.run_read()
        self.assertEqual(error.exception.code, "CARD_CHANGED")
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.snapshots[-1].analysis["readable_blocks"], 1)
        self.assertEqual(self.states[-1], "wrong_target")

    def test_same_uid_wrong_geometry_is_also_rejected_before_auth(self):
        self.target["block_count"] = 64
        with self.assertRaises(ToolError):
            self.run_read()
        self.reader.assert_not_called()

    def test_checkpoint_continues_only_missing_blocks_after_restart(self):
        def stop(value):
            if value.analysis["readable_blocks"] == 5:
                self.cancel.set()
        self.publish_action = stop
        with self.assertRaises(JobCancelled):
            self.run_read()
        source = Capture.decode(self.snapshots[-1].encode())  # persisted checkpoint
        self.assertEqual(source.analysis["readable_blocks"], 5)
        self.cancel.clear()
        self.publish_action = None
        self.calls.clear()
        result = self.run_read(source)
        self.assertEqual(result.analysis["readable_blocks"], 20)
        self.assertTrue(all(block >= 4 for block, _, _ in self.calls))
        self.assertNotIn((4, "a", "FFFFFFFFFFFF"), self.calls)
        self.assertEqual(result.raw["blocks"][:4], source.raw["blocks"][:4])

    def test_failed_attempts_are_checkpointed_and_not_repeated_on_resume(self):
        def read(block, slot, key):
            result = self.read(block, slot, key)
            if key == "000000000000":
                self.cancel.set()
            return result
        self.reader.side_effect = read
        # A cancelled in-flight operation is unconfirmed; it must be retried.
        with self.assertRaises(JobCancelled):
            self.run_read(keys=("000000000000", "FFFFFFFFFFFF"))
        self.assertEqual(self.snapshots[-1].decoded["read_attempts"]["0"]["a"], [])
        self.cancel.clear()
        self.reader.side_effect = self.read
        def stop_on_success(value):
            if value.analysis["readable_blocks"] == 1:
                self.cancel.set()
        self.publish_action = stop_on_success
        with self.assertRaises(JobCancelled):
            self.run_read(keys=("000000000000", "FFFFFFFFFFFF"))
        source = self.snapshots[-1]
        self.assertEqual(len(source.decoded["read_attempts"]["0"]["a"]), 1)
        self.cancel.clear()
        self.publish_action = None
        self.calls.clear()
        result = self.run_read(source, keys=("000000000000", "FFFFFFFFFFFF"))
        self.assertEqual(result.analysis["readable_blocks"], 20)
        self.assertNotIn((0, "a", "000000000000"), self.calls)

    def test_result_spanning_replacement_is_never_committed_to_source(self):
        def swap_during_read(*args):
            self.target = {"uid": "55667788", "block_count": 20}
            return "AB" * 16
        self.reader.side_effect = swap_during_read
        with self.assertRaises(ToolError):
            self.run_read()
        self.assertEqual(self.snapshots[-1].analysis["readable_blocks"], 0)
        self.assertEqual(self.snapshots[-1].decoded["credentials"], {})

    def test_cancel_while_waiting_stops_presence_queries(self):
        self.target = None
        def stop():
            if self.probes == 2:
                self.cancel.set()
        self.detect_action = stop
        with self.assertRaises(JobCancelled):
            self.run_read()
        self.reader.assert_not_called()
        self.assertEqual(self.probes, 2)

    def test_repeated_read_timeouts_are_bounded_even_if_select_succeeds(self):
        def timeout(*args):
            self.clock.now += 0.2
            raise ToolError("PROXMARK_TIMEOUT", "fixture")
        self.reader.side_effect = timeout
        result = self.run_read()
        self.assertEqual(result.analysis["readable_blocks"], 0)
        self.assertLessEqual(self.reader.call_count, 2)

    def test_largest_dictionary_checkpoint_fits_capture_storage_limit(self):
        self.target["block_count"] = 256
        source = Capture(ToolKind.RFID, "MIFARE Classic", {"uid": "11223344", "blocks": [None] * 256},
                         decoded={"uid": "11223344", "block_count": 256})
        self.reader.side_effect = None
        self.reader.return_value = None
        result = self.run_read(source, keys=tuple(f"{index:012X}" for index in range(32)))
        self.assertEqual(self.reader.call_count, 40 * 2 * 32)
        self.assertLess(len(result.encode()), 131072)
        self.assertEqual(Capture.decode(result.encode()).decoded["read_attempts"], result.decoded["read_attempts"])

    def test_restore_dictionary_stops_on_loss_between_attempts(self):
        from app.tools.mifare_restore import MifareSession
        client = Mock()
        client.detect.side_effect = lambda *args: self.detect()
        def removed(*args):
            self.target = None
            return None
        client.read_block.side_effect = removed
        session = MifareSession(client, SimpleNamespace(identifier="fixture"))
        with self.assertRaises(ToolError):
            session.prepare(card(blocks=["11" * 16] * 20), ("000000000000", "FFFFFFFFFFFF"), self.context)
        self.assertEqual(client.read_block.call_count, 1)
        client.write_data_block.assert_not_called()


class OtherTargetTests(unittest.TestCase):
    def test_removing_ibutton_preserves_last_page_and_prevents_next_read(self):
        from app.tools.ibutton_memory import IButtonSession
        from tests.test_tools_workspace import rom
        clock = Clock()
        session = IButtonSession(Mock(), SimpleNamespace())
        session.request = Mock(return_value={"rom": rom()})
        session.read = Mock(return_value="11" * 32)
        saved = []
        def publish(value):
            saved.append(value)
            if value.raw["pages"][0]:
                session.request.return_value = {}
        def guard(*args, **kwargs):
            return TargetPresence(*args, **kwargs, monotonic=clock, sleep=clock.sleep, wait_seconds=0.2, interval=0.1)
        source = Capture(ToolKind.IBUTTON, "DS1992", {"rom": rom()})
        with patch("app.tools.presence.TargetPresence", guard):
            result = session.read_capture(source, JobContext("fixture", threading.Event(), lambda *args: None), publish)
        session.read.assert_called_once()
        self.assertEqual(result.raw["pages"], ["11" * 32, None, None, None])
        self.assertEqual(saved[-1].raw, result.raw)

    def test_ibutton_absence_and_wrong_rom_never_read_a_page(self):
        from app.tools.ibutton_memory import IButtonSession
        from tests.test_tools_workspace import rom
        for response in ({}, {"rom": rom(1)}):
            clock = Clock()
            session = IButtonSession(Mock(), SimpleNamespace())
            session.request = Mock(return_value=response)
            session.read = Mock()
            source = analyze(Capture(ToolKind.IBUTTON, "DS1992", {"rom": rom()}))
            context = JobContext("fixture", threading.Event(), lambda *args: None)
            def guard(*args, **kwargs):
                return TargetPresence(*args, **kwargs, monotonic=clock, sleep=clock.sleep, wait_seconds=0.2, interval=0.1)
            with patch("app.tools.presence.TargetPresence", guard):
                if response:
                    with self.assertRaises(ToolError):
                        session.read_capture(source, context)
                else:
                    result = session.read_capture(source, context)
                    self.assertTrue(all(page is None for page in result.raw["pages"]))
            session.read.assert_not_called()

    def test_ibutton_and_t55_resume_missing_memory_with_their_own_identity(self):
        from app.tools.ibutton_memory import IButtonSession
        from app.tools.lf_restore import T55Session
        from tests.test_tools_workspace import rom
        context = JobContext("fixture", threading.Event(), lambda *args: None)
        ibutton = IButtonSession(Mock(), SimpleNamespace())
        ibutton.request = Mock(return_value={"rom": rom()})
        ibutton.read = Mock(return_value="11" * 32)
        source = Capture(ToolKind.IBUTTON, "DS1992", {"rom": rom(), "pages": ["22" * 32, None, None, None], "page_size": 32})
        result = ibutton.read_capture(source, context)
        self.assertEqual([call.args[0].address for call in ibutton.read.call_args_list], [1, 2, 3])
        self.assertEqual(result.raw["pages"][0], source.raw["pages"][0])
        session = T55Session(Mock(), SimpleNamespace())
        session.inspect = Mock(return_value={"trace": "123456789ABCDEF0", "configuration": "00148040"})
        session.read = Mock(return_value="11223344")
        source = Capture(ToolKind.LF, "T55x7", {"uid": "123456789ABCDEF0", "memory_blocks": ["00148040"] + [None] * 7}, decoded={"configuration": "00148040"})
        result = session.capture_memory(context, source)
        self.assertEqual([call.args[0].address for call in session.read.call_args_list], list(range(1, 8)))
        self.assertEqual(result.raw["memory_blocks"][0], "00148040")
        session.read.reset_mock()
        session.inspect.return_value = {"trace": "FFFFFFFFFFFFFFFF", "configuration": "00148040"}
        with self.assertRaises(ToolError):
            session.capture_memory(context, source)
        session.read.assert_not_called()
