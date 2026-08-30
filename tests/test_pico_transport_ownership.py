import unittest

from app.configuration import RuntimeSettings
from app.microcontrol.ownership import (
    PicoTransportBusyError,
    PicoTransportCoordinator,
    PicoTransportMode,
)
from app.runtime.service import RuntimeService
from app.runtime.storage import MemoryStore
from app.transports.fake import MemoryTransport
from app.usb.serial_session import SerialSettings, USBSerialSession
from app.usb.service import USBService
from app.devices.registry import SharedDeviceRegistry
from tests.test_device_architecture import usb_device


class PicoTransportCoordinatorTests(unittest.TestCase):
    def test_one_mode_owns_a_device_until_lease_closes(self):
        coordinator = PicoTransportCoordinator()
        lease = coordinator.acquire("pico", "console", PicoTransportMode.SERIAL_CONSOLE)

        with self.assertRaises(PicoTransportBusyError):
            coordinator.acquire("pico", "job", PicoTransportMode.MAINTENANCE)
        self.assertEqual(coordinator.snapshot()["pico"]["mode"], "serial_console")
        lease.close()

        with coordinator.reserve("pico", "job", PicoTransportMode.MAINTENANCE):
            self.assertEqual(coordinator.snapshot()["pico"]["mode"], "maintenance")
        self.assertEqual(coordinator.snapshot(), {})

    def test_reentrant_same_owner_is_counted_and_release_is_idempotent(self):
        coordinator = PicoTransportCoordinator()
        first = coordinator.acquire("pico", "controller", PicoTransportMode.CONTROLLER)
        second = coordinator.acquire("pico", "controller", PicoTransportMode.CONTROLLER)

        self.assertEqual(coordinator.snapshot()["pico"]["count"], 2)
        first.close()
        self.assertEqual(coordinator.snapshot()["pico"]["count"], 1)
        first.close()
        second.close()
        self.assertEqual(coordinator.snapshot(), {})

    def test_serial_console_holds_pico_ownership_beyond_connect_job(self):
        runtime = RuntimeService(
            RuntimeSettings(max_workers=1, queue_capacity=4),
            store=MemoryStore(),
        )
        self.addCleanup(runtime.close)
        registry = SharedDeviceRegistry()
        registry.replace_usb((usb_device(),))
        identifier = registry.list()[0].identifier
        coordinator = PicoTransportCoordinator()
        transport = MemoryTransport()
        session = USBSerialSession(lambda _settings: transport)
        service = USBService(
            runtime,
            device_registry=registry,
            serial_session=session,
            transport_ownership=coordinator,
        )
        self.addCleanup(service.close)

        connected = service.submit_serial_connect(
            SerialSettings("/dev/ttyACM0", timeout=0.05)
        )
        runtime.jobs_manager.wait(connected.id, timeout=1)

        self.assertEqual(coordinator.snapshot()[identifier]["mode"], "serial_console")
        with self.assertRaises(PicoTransportBusyError):
            coordinator.acquire(identifier, "protocol", PicoTransportMode.CONTROLLER)

        disconnected = service.submit_serial_disconnect()
        runtime.jobs_manager.wait(disconnected.id, timeout=1)
        with coordinator.reserve(identifier, "protocol", PicoTransportMode.CONTROLLER):
            self.assertEqual(coordinator.snapshot()[identifier]["mode"], "controller")


if __name__ == "__main__":
    unittest.main()
