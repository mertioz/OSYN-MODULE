import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from app.configuration import RuntimeSettings
from app.devices.models import DeviceCapability
from app.devices.registry import SharedDeviceRegistry
from app.microcontrol.controller import MicrocontrolActionController
from app.microcontrol.ownership import PicoTransportMode
from app.microcontrol.protocol_client import ControllerHandshake, ControllerProtocolError
from app.microcontrol.reconnect import PicoReconnectManager, PicoPolicyStore
from app.microcontrol.service import MicrocontrolService
from app.runtime.service import RuntimeService
from app.runtime.storage import MemoryStore
from tests.test_device_architecture import usb_device


class ReconnectTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.runtime = RuntimeService(RuntimeSettings(), store=MemoryStore())
        self.addCleanup(self.runtime.close)
        self.registry = SharedDeviceRegistry()
        self.client = Mock()
        self.client.handshake.return_value = ControllerHandshake({"device_id": "fixture-pico", "firmware_version": "1.3.0"}, {}, ("system", "status_led", "buzzer"))
        self.client.request.return_value = {"status": "ok"}
        self.micro = MicrocontrolService(self.runtime, self.registry, controller_client=self.client)
        self.store = PicoPolicyStore(Path(self.directory.name) / "pico.json")
        self.now = 0
        self.manager = PicoReconnectManager(self.micro, enabled=True, store=self.store, monotonic=lambda: self.now)
        self.actions = MicrocontrolActionController(self.micro, self.manager)
        self.addCleanup(self.manager.close)

    def appear(self):
        self.registry.replace_usb((usb_device(),))
        return self.registry.list()[0].identifier

    def finish(self):
        job_id = self.manager._pending
        self.assertIsNotNone(job_id)
        result = self.runtime.jobs_manager.wait(job_id, 2)
        self.manager.tick()
        return result

    def test_absent_startup_and_delayed_appearance(self):
        self.manager.tick()
        self.client.handshake.assert_not_called()
        identifier = self.appear()
        self.manager.tick()
        self.assertEqual(self.finish().state.value, "SUCCEEDED")
        self.assertTrue(self.micro.snapshot()["current"]["controller_ready"])
        self.assertEqual(self.store.load().device_id, identifier)
        self.assertEqual(self.store.load().controller_id, "fixture-pico")
        self.assertEqual(self.micro.transport_ownership.snapshot(), {})

    def test_restart_loads_identity_and_reconnects_without_manual_ui_action(self):
        identifier = self.appear()
        self.manager.tick()
        self.finish()
        self.manager.close()
        self.micro.invalidate_controller(identifier)
        restarted = PicoReconnectManager(self.micro, enabled=True, store=PicoPolicyStore(self.store.path), monotonic=lambda: self.now)
        self.addCleanup(restarted.close)
        restarted.tick()
        job = self.runtime.jobs_manager.wait(restarted._pending, 2)
        self.assertEqual(job.state.value, "SUCCEEDED")
        self.assertEqual(self.client.handshake.call_count, 2)

    def test_usb_disconnect_reconnect_requires_a_new_handshake(self):
        self.appear()
        self.manager.tick()
        self.finish()
        self.registry.replace_usb(())
        self.manager.tick()
        self.assertFalse(self.micro.snapshot()["current"]["controller_ready"])
        self.appear()
        self.manager.tick()
        self.finish()
        self.assertEqual(self.client.handshake.call_count, 2)

    def test_failure_backoff_and_single_pending_job(self):
        self.appear()
        self.client.handshake.side_effect = ControllerProtocolError("CONTROLLER_UNAVAILABLE", "fixture unavailable")
        self.manager.tick()
        job_id = self.manager._pending
        for _ in range(20):
            self.manager.tick()
        self.runtime.jobs_manager.wait(job_id, 2)
        self.manager.tick()
        self.client.handshake.assert_called_once()
        self.now = 1
        self.manager.tick()
        self.client.handshake.assert_called_once()
        self.now = 2
        self.manager.tick()
        self.finish()
        self.assertEqual(self.client.handshake.call_count, 2)
        self.assertEqual(self.manager._next, 7)

    def test_known_ready_loss_does_not_wait_for_idle_health_deadline(self):
        identifier = self.appear()
        self.manager.tick()
        self.finish()
        self.assertEqual(self.manager._next, 30)
        self.now = 1
        self.micro.invalidate_controller(identifier)
        self.manager.tick()
        self.finish()
        self.assertEqual(self.client.handshake.call_count, 2)
        self.assertTrue(self.micro.snapshot()["current"]["controller_ready"])

    def test_maintenance_manual_disconnect_and_restart_keep_auto_paused(self):
        identifier = self.appear()
        self.manager.tick()
        self.finish()
        self.actions.disconnect_controller(identifier)
        self.assertTrue(self.store.load().paused)
        self.now = 100
        self.manager.tick()
        self.client.handshake.assert_called_once()
        other = PicoReconnectManager(self.micro, enabled=True, store=PicoPolicyStore(self.store.path))
        self.addCleanup(other.close)
        other.tick()
        self.client.handshake.assert_called_once()
        job = self.actions.connect_controller(identifier)
        self.runtime.jobs_manager.wait(job.id, 2)
        self.assertFalse(self.store.load().paused)

    def test_serial_owner_prevents_auto_open(self):
        identifier = self.appear()
        with self.micro.transport_ownership.reserve(identifier, "console", PicoTransportMode.SERIAL_CONSOLE):
            self.manager.tick()
            self.client.handshake.assert_not_called()
        self.now = 2
        self.manager.tick()
        self.finish()
        self.client.handshake.assert_called_once()

    def test_lost_link_invalidates_capabilities_and_recovers(self):
        identifier = self.appear()
        self.manager.tick()
        self.finish()
        self.client.request.side_effect = ControllerProtocolError("CONTROLLER_UNAVAILABLE", "fixture")
        self.now = 30
        self.manager.tick()
        self.finish()
        self.assertNotIn(DeviceCapability.OSYN_CONTROLLER, self.registry.get(identifier).capabilities)
        self.client.request.side_effect = None
        self.now = 32
        self.manager.tick()
        self.finish()
        self.assertTrue(self.micro.snapshot()["current"]["controller_ready"])

    def test_development_and_simulation_context_never_autoconnect(self):
        self.appear()
        self.manager.enabled = False
        self.manager.tick()
        self.client.handshake.assert_not_called()

    def test_known_identity_mismatch_does_not_replace_trust(self):
        identifier = self.appear()
        self.manager.tick()
        self.finish()
        self.micro.invalidate_controller(identifier)
        self.client.handshake.return_value = ControllerHandshake({"device_id": "different"}, {}, ("system",))
        self.now = 31
        self.manager.tick()
        result = self.finish()
        self.assertEqual(result.error.code, "CONTROLLER_ID_MISMATCH")
        self.assertEqual(self.store.load().controller_id, "fixture-pico")
        self.assertFalse(self.micro.snapshot()["current"]["controller_ready"])


if __name__ == "__main__":
    unittest.main()
