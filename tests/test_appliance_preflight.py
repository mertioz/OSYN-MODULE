import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from app.microcontrol.ownership import PicoTransportCoordinator
from app.tools.models import ToolError
from app.tools.preflight import run_preflight, PreflightReport
from app.tools.proxmark import ProxmarkAdapter
from app.tools.proxmark_legacy import LegacyProxmarkClient
from app.devices.filesystems import DeviceOperationError
from app.errors import TransportConnectionError
from app.runtime.jobs import JobContext
from app.devices.registry import SharedDeviceRegistry
from tests import test_tools_backends as backend_fixtures
import threading


class PreflightTests(unittest.TestCase):
    def test_fixture_plumbing_separates_driver_proofs_from_physical_stimulus(self):
        micro, pico, proxmark = Mock(), Mock(), Mock()
        micro.snapshot.return_value = {"current": {"device_id": "fixture", "controller_ready": True, "firmware": "test", "modules": []}}
        micro.runtime.jobs_manager.wait.return_value = SimpleNamespace(state=SimpleNamespace(value="SUCCEEDED"), error=None)
        micro.transport_ownership = PicoTransportCoordinator()
        micro.devices.get.return_value = SimpleNamespace(identifier="fixture", metadata={"controller":{"capabilities":["system","ibutton_memory"]}})
        def request(device, command, payload):
            return {"led.get": {"state": True}, "led.blink": {"state": True}, "buzzer.tone": {"active": False},
                    "ir.capture": {"status": "timeout"}, "ibutton.read": {"status": "idle"},
                    "subghz.capture": {"frequency_hz": 433920000},
                    "system.get_health": {"modules": {
                        "infrared": {"initialized": True, "rx_gpio": 13, "tx_gpio": 14, "receiving": False, "pwm_active": False, "tx_level": 0},
                        "ibutton": {"initialized": True, "data_gpio": 15},
                        "cc1101_433": {"receiving": False, "transmitting": False, "cs_high": True, "current_marcstate": 1}}}}[command]
        micro.controller_client.request.side_effect = request
        pico.status.return_value = {"available": True}
        pico.check_radio.return_value = {"verified": True}
        proxmark.probe.return_value = {"backend": "fixture"}
        proxmark.probe_lf.return_value = {"backend": "fixture", "communication_verified": True}
        proxmark.capture.side_effect = ToolError("NO_CARD", "no card")
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "actual-library.sqlite"
            report = run_preflight(micro, pico, proxmark, target)
            self.assertEqual(report["status"], "PASS")
            self.assertEqual(sum(row["status"] == "NEEDS PHYSICAL STIMULUS" for row in report["checks"]), 6)
            self.assertFalse(target.exists())
            self.assertEqual(list(Path(folder).iterdir()), [])
        self.assertEqual(pico.transmit.call_count, 1)
        self.assertEqual(pico.transmit.call_args.args[0].kind.value, "infrared")
        self.assertFalse(any("subghz.transmit" == call.args[1] for call in micro.controller_client.request.call_args_list))

    def test_failed_check_is_not_reclassified_as_needing_stimulus(self):
        report = PreflightReport()
        report.check("communication", lambda: (_ for _ in ()).throw(ToolError("PROXMARK_IO", "fixture")))
        report.stimulus("card", "real card")
        self.assertEqual(report.to_dict()["status"], "FAIL")
        self.assertEqual(report.checks[0]["status"], "FAIL")

    def test_proxmark_missing_client_is_distinct_from_missing_usb(self):
        adapter, capture, commands = backend_fixtures.ProxmarkTests().classic_setup()
        adapter.executable = None
        adapter._legacy_available = False
        with self.assertRaises(ToolError) as error:
            adapter.probe(Mock())
        self.assertEqual(error.exception.code, "PROXMARK_CLIENT_MISSING")

    def test_permission_failure_reports_the_actual_transport_boundary(self):
        transport = Mock()
        transport.open.side_effect = TransportConnectionError("[Errno 13] Permission denied")
        client = LegacyProxmarkClient(lambda device: transport)
        context = JobContext("test", threading.Event(), lambda *args: None)
        with self.assertRaises(ToolError) as error:
            client.version(SimpleNamespace(endpoints={"serial": ("/dev/test",)}), context)
        self.assertEqual(error.exception.code, "PROXMARK_PERMISSION")
        self.assertEqual(error.exception.details["port"], "/dev/test")
        transport.close.assert_called_once()

    def test_verified_runtime_probe_is_shared_with_card_capture(self):
        adapter, capture, commands = backend_fixtures.ProxmarkTests().classic_setup()
        adapter._legacy_available = True
        adapter.legacy = Mock()
        adapter.legacy.version.return_value = "legacy-2016"
        adapter.legacy.detect.side_effect = ToolError("NO_CARD", "fixture")
        context = JobContext("test", threading.Event(), lambda *args: None)
        self.assertEqual(adapter.probe(context)["backend"], "proxmark3-legacy")
        with self.assertRaises(ToolError) as error:
            adapter.capture("rfid", context)
        self.assertEqual(error.exception.code, "NO_CARD")
        adapter.legacy.detect.assert_called_once()
