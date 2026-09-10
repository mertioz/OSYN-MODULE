import json
import sys
import tempfile
import threading
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from app.configuration import RuntimeSettings
from app.captures.models import Capture, ToolKind
from app.captures.store import CaptureStore
from app.devices.filesystems import DeviceCommandRunner, DeviceOperationError, CommandResult
from app.devices.registry import SharedDeviceRegistry
from app.microcontrol.service import MicrocontrolService
from app.microcontrol.protocol_client import ControllerHandshake
from app.runtime.service import RuntimeService
from app.runtime.jobs import JobContext, JobCancelled
from app.runtime.models import JobState
from app.runtime.storage import MemoryStore
from app.tools.models import ToolError
from app.tools.pico import PicoToolAdapter
from app.tools.keys import parse_keys, COMMON_KEYS, load_keys
from app.tools.proxmark import ProxmarkAdapter, parse_card, parse_key_table, parse_block
from app.tools.service import ToolsService
from tests.test_captures import synthetic_captures, nec_pulses
from tests.test_device_architecture import usb_device

FIXTURES = Path(__file__).parent / "fixtures/proxmark"


def fixture(name):
    return (FIXTURES / name).read_text()


class ProxmarkTests(unittest.TestCase):
    def test_lf_is_not_offered_before_a_compatible_client_proves_support(self):
        adapter, capture, commands = self.classic_setup()
        self.assertFalse(adapter.status()["lf_available"])
        adapter._diagnostics_identity = adapter._identity(adapter._candidate())
        adapter._diagnostics = {"lf_supported": True}
        self.assertTrue(adapter.status()["lf_available"])
        adapter._diagnostics = {"lf_supported": False}
        self.assertFalse(adapter.status()["lf_available"])

    def test_mismatched_dump_size_fails_before_device_access(self):
        adapter, capture, commands = self.classic_setup()
        capture = replace(capture, decoded={**capture.decoded, "block_count": 64})
        with self.assertRaises(ToolError) as caught:
            adapter.read_classic(capture, Mock())
        self.assertEqual(caught.exception.code, "INVALID_CARD")
        self.assertEqual(commands, [])

    def classic_setup(self):
        registry = SharedDeviceRegistry()
        registry.replace_usb((replace(usb_device(), product="Proxmark3", manufacturer="proxmark.org"),))
        from app.microcontrol.ownership import PicoTransportCoordinator
        adapter = ProxmarkAdapter(registry, PicoTransportCoordinator())
        adapter.executable = "proxmark3"
        capture = Capture(ToolKind.RFID, "MIFARE Classic", {"uid": "11223344", "blocks": [None] * 20},
                          decoded={"uid": "11223344", "block_count": 20}, hardware={"backend": "proxmark3-rrg"})
        commands = []
        def command(device, value, context):
            context.check_cancelled()
            commands.append(value)
            if value == "hf 14a reader":
                return fixture("card_hf.txt").replace("SAK: 08", "SAK: 09")
            if value.startswith("hf mf chk"):
                return "\n".join(f"[+] {i:03d} | {i * 4 + 3:03d} | FFFFFFFFFFFF | 1 | FFFFFFFFFFFF | 1" for i in range(5))
            number = int(value.split("--blk ")[1].split()[0])
            return f"[=] {number} | " + " ".join(f"{i:02X}" for i in range(16)) + " | ................"
        adapter._command = command
        return adapter, capture, commands

    def test_bounded_key_read_reports_sectors_and_redacts_keys(self):
        adapter, capture, commands = self.classic_setup()
        context = JobContext("read", threading.Event(), lambda *args: None)
        result = adapter.read_classic(capture, context, ("FFFFFFFFFFFF",))
        self.assertEqual(result.analysis["readable_blocks"], 20)
        self.assertTrue(all(row["a"] and row["b"] for row in result.decoded["keys"]))
        self.assertEqual(result.raw["blocks"][3][:12], "0" * 12)
        self.assertEqual(result.raw["blocks"][3][20:], "0" * 12)
        self.assertNotIn("FFFFFFFFFFFF", str(result.raw))
        self.assertEqual(result.decoded["credentials"]["0"]["a"], "FFFFFFFFFFFF")
        self.assertFalse(any(command.startswith("hf mf chk") for command in commands))
        self.assertEqual(sum(command.startswith("hf mf rdbl") for command in commands), 25)
        self.assertFalse(any("wr" in command or "autopwn" in command for command in commands))

    def test_cancel_keeps_completed_sector_without_recording_keys(self):
        adapter, capture, commands = self.classic_setup()
        cancel = threading.Event()
        context = JobContext("cancel", cancel, lambda *args: None)
        partial = []
        def publish(value):
            partial.append(value)
            if value.analysis["readable_blocks"] >= 4:
                cancel.set()
        with self.assertRaises(JobCancelled):
            adapter.read_classic(capture, context, ("FFFFFFFFFFFF",), on_partial=publish)
        self.assertEqual(partial[-1].analysis["readable_blocks"], 4)
        self.assertNotIn("FFFFFFFFFFFF", str(partial[-1].raw))
        self.assertIn("credentials", partial[-1].decoded)
        self.assertEqual(adapter.ownership.snapshot(), {})

    def test_card_change_is_rejected_before_reading_blocks(self):
        adapter, capture, commands = self.classic_setup()
        original = adapter._command
        uid_calls = 0
        def changed(device, command, context):
            nonlocal uid_calls
            if command == "hf 14a reader":
                uid_calls += 1
                if uid_calls > 1:
                    return fixture("card_hf.txt").replace("11 22 33 44", "55 66 77 88")
            return original(device, command, context)
        adapter._command = changed
        with self.assertRaises(ToolError) as caught:
            adapter.read_classic(capture, JobContext("x", threading.Event(), lambda *args: None), ("FFFFFFFFFFFF",))
        self.assertEqual(caught.exception.code, "CARD_CHANGED")
        self.assertFalse(any("rdbl" in command for command in commands))

    def test_rrg_absence_uses_only_presence_commands_and_no_batch_authentication(self):
        from app.tools.presence import TargetPresence
        from tests.test_live_card_presence import Clock
        clock = Clock()
        adapter, capture, commands = self.classic_setup()
        def command(device, value, context):
            commands.append(value)
            if value == "hf 14a reader":
                return "No card found"
            self.fail("Authentication must not run without a card")
        adapter._command = command
        def guard(*args, **kwargs):
            return TargetPresence(*args, **kwargs, monotonic=clock, sleep=clock.sleep, wait_seconds=0.2, interval=0.1)
        from unittest.mock import patch
        with patch("app.tools.classic_read.TargetPresence", guard):
            result = adapter.read_classic(capture, JobContext("fixture", threading.Event(), lambda *args: None))
        self.assertEqual(result.analysis["readable_blocks"], 0)
        self.assertGreaterEqual(len(commands), 3)
        self.assertTrue(all(value == "hf 14a reader" for value in commands))
        self.assertEqual(adapter.ownership.snapshot(), {})

    def test_fixture_parsers_preserve_protocol_specific_information(self):
        card = parse_card(fixture("card_hf.txt"))
        self.assertEqual(card["uid"], "11223344")
        self.assertEqual(card["block_count"], 64)
        self.assertEqual(parse_card(fixture("card_lf.txt"))["technology"], "EM410x")
        self.assertEqual(parse_key_table(fixture("key_table.txt"), 16)[0], ("FFFFFFFFFFFF", "FFFFFFFFFFFF"))
        self.assertEqual(parse_key_table(fixture("key_table.txt"), 16)[1], (None, None))
        self.assertEqual(parse_block(fixture("block.txt"), 1), bytes(range(16)).hex().upper())
        self.assertIsNone(parse_block("Auth error", 1))

    def test_unrecognized_or_wrong_sector_output_is_not_success(self):
        for parser in (parse_card, lambda value: parse_key_table(value, 16), lambda value: parse_block(value, 0)):
            with self.assertRaises(ToolError):
                parser("arbitrary client output")
        with self.assertRaises(ToolError):
            parse_key_table(fixture("key_table.txt").replace("003", "004"), 16)

    def test_dictionary_limits_and_no_secret_in_error(self):
        self.assertEqual(parse_keys("# comment\nFFFFFFFFFFFF\nffffffffffff\n"), ("FFFFFFFFFFFF",))
        for data in ("", "hello", "FFFFFFFFFFFF; quit", "\n".join(f"{i:012X}" for i in range(33)), "0" * 4097):
            with self.assertRaises(ToolError) as error:
                parse_keys(data)
            self.assertNotIn(data, str(error.exception)) if data else None
        self.assertLessEqual(len(COMMON_KEYS), 32)

    def test_client_uses_stdin_incognito_no_shell_and_isolated_directory(self):
        device = SimpleNamespace(identifier="pm3", endpoints={"serial": ("COM10",)})
        registry = Mock()
        registry.get.return_value = device
        runner = Mock()
        runner.run.return_value = CommandResult((), 0, fixture("key_table.txt"), "")
        adapter = ProxmarkAdapter(registry, Mock(), runner=runner)
        adapter.executable = "proxmark3"
        context = JobContext("job", threading.Event(), lambda *args: None)
        adapter._command(device, "hf mf chk --1k -k FFFFFFFFFFFF", context)
        argv = runner.run.call_args.args[0]
        self.assertIn("--incognito", argv)
        self.assertNotIn("FFFFFFFFFFFF", " ".join(argv))
        self.assertIn("FFFFFFFFFFFF", runner.run.call_args.kwargs["input_text"])
        self.assertFalse(Path(runner.run.call_args.kwargs["cwd"]).exists())

    def test_client_mismatch_and_missing_hardware_are_clean(self):
        adapter = ProxmarkAdapter(SharedDeviceRegistry(), Mock(), executable="missing-osyn-pm3")
        self.assertFalse(adapter.status()["available"])
        with self.assertRaises(ToolError):
            adapter.capture(ToolKind.RFID, Mock())

    def test_runner_timeout_cancel_and_stdin_are_bounded(self):
        context = JobContext("test", threading.Event(), lambda *args: None)
        result = DeviceCommandRunner(timeout=3).run((sys.executable, "-c", "import sys; print(sys.stdin.readline().strip())"), context, input_text="test\n")
        self.assertEqual(result.stdout.strip(), "test")
        with self.assertRaises(DeviceOperationError) as caught:
            DeviceCommandRunner(timeout=0.1).run((sys.executable, "-c", "import time; time.sleep(5)"), context)
        self.assertEqual(caught.exception.code, "COMMAND_TIMEOUT")
        cancellation = threading.Event()
        cancellation.set()
        with self.assertRaises(JobCancelled):
            DeviceCommandRunner(timeout=1).run((sys.executable, "-c", "import time; time.sleep(5)"), JobContext("x", cancellation, lambda *args: None))


class PicoAdapterTests(unittest.TestCase):
    def test_radio_is_not_ready_until_spi_is_verified_and_failure_allows_retry(self):
        self.ready()
        before = self.adapter.status(ToolKind.SUBGHZ)
        self.assertFalse(before["available"])
        self.assertTrue(before["can_check"])
        self.micro.record_module_health(self.device.identifier, "cc1101_433", {"verified": False, "status": "unavailable"})
        failed = self.adapter.status(ToolKind.SUBGHZ)
        self.assertFalse(failed["available"])
        self.assertTrue(failed["can_check"])
        self.micro.record_module_health(self.device.identifier, "cc1101_433", {"verified": True, "status": "spi_ok"})
        self.assertTrue(self.adapter.status(ToolKind.SUBGHZ)["available"])

    def setUp(self):
        self.runtime = RuntimeService(RuntimeSettings(), store=MemoryStore())
        self.addCleanup(self.runtime.close)
        self.registry = SharedDeviceRegistry()
        self.registry.replace_usb((usb_device(),))
        self.device = self.registry.list()[0]
        self.client = Mock()
        self.micro = MicrocontrolService(self.runtime, self.registry, controller_client=self.client)
        self.adapter = PicoToolAdapter(self.micro)
        self.context = JobContext("tool-test", threading.Event(), lambda *args: None)

    def ready(self):
        self.micro._apply_handshake(self.device.identifier, ControllerHandshake({}, {}, ("system", "buzzer", "ir_rx", "ir_tx", "ibutton", "cc1101_433")))

    def test_passive_status_candidate_and_old_firmware_never_open_transport(self):
        for kind in (ToolKind.INFRARED, ToolKind.IBUTTON, ToolKind.SUBGHZ):
            self.assertFalse(self.adapter.status(kind)["available"])
        self.micro._apply_handshake(self.device.identifier, ControllerHandshake({}, {}, ("system", "buzzer")))
        self.assertFalse(self.adapter.status(ToolKind.INFRARED)["available"])
        self.client.request.assert_not_called()

    def test_three_real_adapters_convert_deterministic_protocol_fixtures(self):
        self.ready()
        for kind, raw in ((ToolKind.INFRARED, {"status": "captured", "pulses_us": nec_pulses(), "truncated": False}),
                          (ToolKind.SUBGHZ, {"status": "captured", "pulses_us": [300, 900, 300], "truncated": False}),
                          (ToolKind.IBUTTON, {"status": "read", "rom": synthetic_captures()[1].raw["rom"]})):
            self.client.request.return_value = raw
            capture = self.adapter.capture(kind, self.context)
            self.assertEqual(capture.kind, kind)
            self.assertEqual(self.micro.transport_ownership.snapshot(), {})
        self.assertTrue(self.micro.module_health(self.device.identifier)["cc1101_433"]["verified"])

    def test_capture_cancel_releases_lease_and_does_not_send(self):
        self.ready()
        self.context._cancellation.set()
        with self.assertRaises(JobCancelled):
            self.adapter.capture(ToolKind.INFRARED, self.context)
        self.assertEqual(self.micro.transport_ownership.snapshot(), {})
        self.client.request.assert_not_called()

    def test_capture_no_signal_has_finite_attempts(self):
        self.ready()
        self.context.sleep = lambda *args: None
        self.client.request.return_value = {"status": "timeout"}
        with self.assertRaises(ToolError) as caught:
            self.adapter.capture(ToolKind.INFRARED, self.context)
        self.assertEqual(caught.exception.code, "NO_SIGNAL")
        self.assertEqual(self.client.request.call_count, 16)

    def test_transmit_confirmation_capability_and_profile_are_checked(self):
        self.ready()
        capture = synthetic_captures()[2]
        with self.assertRaises(ToolError):
            self.adapter.transmit(capture, self.context)
        with self.assertRaises(ToolError):
            self.adapter.transmit(synthetic_captures()[3], self.context, confirmed=True)
        for raw in ({**capture.raw, "carrier_hz": 40000}, {**capture.raw, "truncated": True}):
            with self.assertRaises(ToolError):
                self.adapter.transmit(replace(capture, raw=raw), self.context, confirmed=True)
        self.client.request.assert_not_called()
        self.client.request.return_value = {"sent": True, "active": False}
        self.adapter.transmit(capture, self.context, confirmed=True)
        self.assertEqual(self.client.request.call_args.args[1], "ir.transmit")
        self.registry.replace_usb(())
        self.assertFalse(self.adapter.status(ToolKind.INFRARED)["available"])
        with self.assertRaises(ToolError):
            self.adapter.transmit(capture, self.context, confirmed=True)


class ToolsServiceTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.runtime = RuntimeService(RuntimeSettings(), store=MemoryStore())
        self.addCleanup(self.runtime.close)
        self.pico = Mock()
        self.proxmark = Mock()
        self.pico.status.return_value = self.proxmark.status.return_value = {"available": False}
        self.service = ToolsService(self.runtime, self.pico, self.proxmark, store=CaptureStore(Path(self.directory.name) / "captures.sqlite"))

    def wait(self, job):
        result = self.runtime.jobs_manager.wait(job.id, 3)
        self.assertIs(result.state, JobState.SUCCEEDED, result.error)
        return result

    def test_snapshot_is_passive_and_open_save_export_do_not_use_hardware(self):
        self.service.snapshot()
        self.pico.capture.assert_not_called()
        capture = synthetic_captures()[2]
        self.service._publish(capture)
        result = self.wait(self.service.save(capture.kind, "Test IR", "Une note"))
        self.assertEqual(result.result, {"operation": "save"})
        self.wait(self.service.library())
        self.wait(self.service.open(capture.identifier))
        export = Path(self.directory.name) / "capture.osyn"
        self.wait(self.service.export(capture.kind, export))
        self.wait(self.service.import_file(export))
        self.assertEqual(len(self.service.snapshot()["library"]), 2)
        self.pico.capture.assert_not_called()
        self.pico.transmit.assert_not_called()

    def test_job_history_contains_no_raw_data_or_identifier(self):
        capture = synthetic_captures()[1]
        self.pico.capture.return_value = capture
        result = self.wait(self.service.capture(ToolKind.IBUTTON))
        self.assertEqual(result.name, "tools.capture.ibutton")
        text = json.dumps(result.to_dict())
        self.assertNotIn(capture.raw["rom"], text)
        self.assertNotIn(capture.identifier, text)

    def test_key_and_transmit_requests_require_explicit_authorization(self):
        with self.assertRaises(ToolError):
            self.service.read_classic()
        with self.assertRaises(ToolError):
            self.service.transmit(ToolKind.INFRARED)
        self.proxmark.read_classic.assert_not_called()
        self.pico.transmit.assert_not_called()

    def test_card_history_analysis_compare_and_complete_export_are_entirely_offline(self):
        from tests.test_passive_workflow import card
        source = card(blocks=["01" * 16] * 20)
        other = replace(source, identifier="a" * 32)
        self.service.store.save(source)
        self.service.store.save(other)
        self.wait(self.service.open(source.identifier))
        self.assertEqual(self.service.snapshot()["opened_origin"], "history")
        self.assertIsNone(self.service.snapshot()["live_read"])
        self.wait(self.service.analyze("rfid"))
        self.wait(self.service.compare(source.identifier, other.identifier))
        path = Path(self.directory.name) / "offline.osyn"
        self.wait(self.service.export("rfid", path))
        self.assertEqual(Capture.decode(path.read_bytes()).analysis["readable_blocks"], 20)
        self.proxmark.capture.assert_not_called()
        self.proxmark.read_classic.assert_not_called()
        self.proxmark.read_lf_memory.assert_not_called()
        self.pico.read_memory.assert_not_called()

    def test_continue_passes_saved_blocks_keys_and_attempts_without_resetting_them(self):
        from tests.test_passive_workflow import card
        source = card(blocks=["01" * 16] + [None] * 19)
        source = replace(source, decoded={**source.decoded, "credentials": {"0": {"a": "FFFFFFFFFFFF"}},
                                         "read_attempts": {"0": {"b": ["0123456789abcdef"]}}})
        self.service.store.save(source)
        self.wait(self.service.open(source.identifier))
        def read(capture, context, keys, on_partial):
            self.assertEqual(capture.raw, source.raw)
            self.assertEqual(capture.decoded, source.decoded)
            self.assertIn("FFFFFFFFFFFF", keys)
            context.presence("removed")
            on_partial(capture)
            return capture
        self.proxmark.read_classic.side_effect = read
        self.wait(self.service.read_classic(authorized=True))
        snapshot = self.service.snapshot()
        self.assertEqual(snapshot["live_read"]["state"], "removed")
        self.assertEqual(self.service.store.load(source.identifier).raw, source.raw)
        self.wait(self.service.open(source.identifier))
        self.assertIsNone(self.service.snapshot()["live_read"])
        self.assertEqual(self.proxmark.read_classic.call_count, 1)

    def test_reader_failure_is_not_hidden_by_waiting_for_card_state(self):
        from tests.test_passive_workflow import card
        self.service._publish(card())
        self.proxmark.read_classic.side_effect = ToolError("DEVICE_DISCONNECTED", "Proxmark déconnecté")
        job = self.service.read_classic(authorized=True)
        self.assertIs(self.runtime.jobs_manager.wait(job.id, 3).state, JobState.FAILED)
        snapshot = self.service.snapshot()
        self.assertEqual(snapshot["live_read"]["state"], "idle")
        self.assertEqual(snapshot["job"]["message"], "Proxmark déconnecté")


if __name__ == "__main__":
    unittest.main()
