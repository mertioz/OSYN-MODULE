import unittest
from io import StringIO

from app.configuration import RuntimeSettings
from app.devices.filesystems import (
    DeviceDirectory,
    DeviceCommandRunner,
    DeviceFileEntry,
    DeviceFilesystemRouter,
    DeviceOperationError,
    FilesystemRoute,
    _parse_mpremote_listing,
)
from app.devices.models import DeviceAction, DeviceCapability, DeviceState
from app.devices.registry import SharedDeviceRegistry, stable_usb_identity
from app.devices.service import DeviceFilesystemService
from app.microcontrol.service import MicrocontrolService
from app.microcontrol.models import microcontrol_ui_state
from app.runtime.models import JobState
from app.runtime.service import RuntimeService
from app.runtime.storage import MemoryStore
from app.usb.models import USBDevice
from app.wireless.service import WirelessService


def usb_device(**changes):
    values = {
        "identifier": "usb:001:002:source",
        "sysfs_name": "1-1",
        "sysfs_path": "/sys/bus/usb/devices/1-1",
        "bus_number": 1,
        "device_number": 2,
        "vendor_id": 0x2E8A,
        "product_id": 0x0005,
        "manufacturer": "Raspberry Pi",
        "product": "Pico 2 W",
        "serial_number": "ABC123",
        "serial_ports": ("/dev/ttyACM0",),
        "capabilities": ("SERIAL", "PICO CANDIDATE"),
    }
    values.update(changes)
    return USBDevice(**values)


class SharedDeviceModelTests(unittest.TestCase):
    def test_identity_survives_bus_and_port_number_changes(self):
        registry = SharedDeviceRegistry()
        first = usb_device()
        second = usb_device(
            identifier="usb:001:009:source",
            device_number=9,
            serial_ports=("/dev/ttyACM4",),
        )

        added = registry.replace_usb((first,))
        changed = registry.replace_usb((second,))

        self.assertEqual(stable_usb_identity(first), stable_usb_identity(second))
        self.assertEqual(len(added.added), 1)
        self.assertEqual(changed.added, ())
        self.assertEqual(changed.removed, ())
        self.assertEqual(changed.changed[0].endpoints["serial"], ("/dev/ttyACM4",))

    def test_capability_actions_never_offer_impossible_generic_operations(self):
        registry = SharedDeviceRegistry()
        registry.replace_usb(
            (
                usb_device(
                    product="Unsupported",
                    capabilities=(),
                    serial_ports=(),
                    serial_number="UNSUPPORTED",
                ),
            )
        )
        record = registry.list()[0]

        self.assertEqual(record.actions, (DeviceAction.DETAILS,))
        self.assertNotIn(DeviceAction.OPEN, record.actions)
        self.assertNotIn(DeviceAction.SEND_FILES, record.actions)

    def test_one_shared_pico_identity_can_gain_files_and_microcontrol(self):
        registry = SharedDeviceRegistry()
        registry.replace_usb((usb_device(),))
        identifier = registry.list()[0].identifier

        updated = registry.enhance(
            identifier,
            capabilities={
                DeviceCapability.MICROCONTROL,
                DeviceCapability.REMOTE_FILESYSTEM,
                DeviceCapability.FILE_TRANSFER,
            },
        )

        self.assertEqual(registry.snapshot()["devices"][0]["id"], identifier)
        self.assertIn(DeviceAction.OPEN, updated.actions)
        self.assertIn(DeviceAction.MICROCONTROL, updated.actions)
        self.assertIn(DeviceAction.SEND_FILES, updated.actions)


class DeviceFilesystemTests(unittest.TestCase):
    def test_device_tooling_uses_structured_argv_without_shell(self):
        captured = {}

        class Process:
            stdout = StringIO("ok\n")
            stderr = StringIO("")
            returncode = 0

            def poll(self):
                return 0

        def popen(argv, **kwargs):
            captured["argv"] = argv
            captured["kwargs"] = kwargs
            return Process()

        result = DeviceCommandRunner(popen_factory=popen).run(
            ("mpremote", "connect", "/dev/ttyACM0", "fs", "ls", ":/")
        )

        self.assertEqual(result.stdout, "ok\n")
        self.assertFalse(captured["kwargs"]["shell"])
        self.assertIsInstance(captured["argv"], list)

    def test_local_and_remote_open_routes_are_capability_driven(self):
        local_registry = SharedDeviceRegistry()
        local_registry.replace_usb(
            (
                usb_device(
                    serial_number="DISK",
                    product="USB Drive",
                    serial_ports=(),
                    mount_points=("/media/osyn/DISK",),
                    capabilities=("STORAGE",),
                ),
            )
        )
        local = local_registry.list()[0]
        self.assertEqual(
            DeviceFilesystemRouter(local_registry).open_route(local.identifier),
            FilesystemRoute(local.identifier, "local", "/media/osyn/DISK"),
        )

        remote_registry = SharedDeviceRegistry()
        remote_registry.replace_usb((usb_device(),))
        remote = remote_registry.list()[0]
        remote_registry.enhance(
            remote.identifier,
            capabilities={DeviceCapability.REMOTE_FILESYSTEM},
        )
        self.assertEqual(
            DeviceFilesystemRouter(remote_registry).open_route(remote.identifier).kind,
            "remote",
        )

    def test_remote_listing_parser_is_bounded_and_sorts_folders_first(self):
        entries = _parse_mpremote_listing("12 main.py\nlib/\n4 boot.py\n", "/")

        self.assertEqual([entry.name for entry in entries], ["lib", "boot.py", "main.py"])
        self.assertTrue(entries[0].is_directory)

    def test_disconnect_during_remote_listing_fails_with_structured_error(self):
        registry = SharedDeviceRegistry()
        source = usb_device()
        registry.replace_usb((source,))
        identifier = registry.list()[0].identifier
        registry.enhance(identifier, capabilities={DeviceCapability.REMOTE_FILESYSTEM})

        class DisconnectingAdapter:
            def list(self, device, path, context=None):
                registry.replace_usb(())
                return DeviceDirectory(
                    device.identifier,
                    path,
                    (DeviceFileEntry("main.py", "/main.py", "file", 12),),
                )

        runtime = RuntimeService(
            RuntimeSettings(max_workers=1, queue_capacity=4),
            store=MemoryStore(),
        )
        self.addCleanup(runtime.close)
        service = DeviceFilesystemService(
            runtime,
            DeviceFilesystemRouter(registry, DisconnectingAdapter()),
        )

        record = service.submit_list(identifier)
        finished = runtime.jobs_manager.wait(record.id, timeout=2)

        self.assertIs(finished.state, JobState.FAILED)
        self.assertEqual(finished.error.code, "DEVICE_DISCONNECTED")


class MicrocontrolStateTests(unittest.TestCase):
    def test_candidate_becomes_ready_only_after_explicit_probe(self):
        registry = SharedDeviceRegistry()
        registry.replace_usb((usb_device(),))
        identifier = registry.list()[0].identifier

        class ProbeAdapter:
            def probe(self, device, context=None):
                return {"runtime": "MicroPython", "firmware": "v1.24-test"}

        runtime = RuntimeService(
            RuntimeSettings(max_workers=1, queue_capacity=4),
            store=MemoryStore(),
        )
        self.addCleanup(runtime.close)
        service = MicrocontrolService(runtime, registry, adapter=ProbeAdapter())

        before = service.snapshot()["current"]
        record = service.reconnect(identifier)
        finished = runtime.jobs_manager.wait(record.id, timeout=2)
        after = service.snapshot()["current"]

        self.assertEqual(before["state"], "CANDIDATE")
        self.assertIs(finished.state, JobState.SUCCEEDED)
        self.assertEqual(after["state"], "MICROPYTHON")
        self.assertTrue(after["validated"])
        self.assertIn("remote_filesystem", after["capabilities"])

    def test_no_controller_is_a_clean_offline_state(self):
        runtime = RuntimeService(RuntimeSettings(), store=MemoryStore())
        self.addCleanup(runtime.close)

        snapshot = MicrocontrolService(runtime, SharedDeviceRegistry()).snapshot()

        self.assertEqual(snapshot["current"]["state"], "OFFLINE")
        self.assertFalse(snapshot["current"]["connected"])

    def test_generic_pico_usb_is_visible_without_claiming_validation(self):
        registry = SharedDeviceRegistry()
        registry.replace_usb(
            (usb_device(capabilities=("SERIAL",), serial_number="GENERIC"),)
        )
        runtime = RuntimeService(RuntimeSettings(), store=MemoryStore())
        self.addCleanup(runtime.close)

        current = MicrocontrolService(runtime, registry).snapshot()["current"]

        self.assertEqual(current["state"], "DETECTED")
        self.assertFalse(current["validated"])
        self.assertNotIn("remote_filesystem", current["capabilities"])

    def test_beginner_microcontrol_state_hides_maintenance_actions(self):
        current = {
            "connected": True,
            "capabilities": ["remote_filesystem", "serial_console"],
            "hardware_test_supported": False,
            "restart_supported": False,
        }

        beginner = microcontrol_ui_state(current)
        developer = microcontrol_ui_state(current, advanced=True)

        self.assertEqual(beginner.primary_actions, ("details",))
        self.assertIn("remote_filesystem", beginner.maintenance_actions)
        self.assertFalse(beginner.advanced_visible)
        self.assertTrue(developer.advanced_visible)

    def test_future_modules_are_not_claimed_installed_for_micropython(self):
        registry = SharedDeviceRegistry()
        registry.replace_usb((usb_device(),))
        identifier = registry.list()[0].identifier
        registry.enhance(
            identifier,
            capabilities={DeviceCapability.MICROCONTROL},
            metadata={"microcontrol": {"firmware": "MicroPython 1.29"}},
        )
        runtime = RuntimeService(RuntimeSettings(), store=MemoryStore())
        self.addCleanup(runtime.close)

        current = MicrocontrolService(runtime, registry).snapshot()["current"]
        modules = {item["id"]: item for item in current["modules"]}

        self.assertEqual(current["connection"], "USB")
        self.assertEqual(current["firmware"], "OSYN Pico non installé")
        self.assertEqual(modules["cc1101_433"]["state"], "UNAVAILABLE")
        self.assertEqual(modules["infrared"]["detail"], "Non installé")


class WirelessCapabilityTests(unittest.TestCase):
    def test_unavailable_backends_expose_no_active_actions(self):
        snapshot = WirelessService(SharedDeviceRegistry()).snapshot()

        self.assertEqual(snapshot["status"], "UNAVAILABLE")
        self.assertTrue(all(not backend["actions"] for backend in snapshot["backends"]))
        self.assertFalse(snapshot["safety"]["rolling_code_bypass"])

    def test_backend_actions_appear_only_with_matching_shared_capability(self):
        registry = SharedDeviceRegistry()
        registry.replace_usb((usb_device(),))
        identifier = registry.list()[0].identifier
        registry.enhance(identifier, capabilities={DeviceCapability.RFID_HF})

        snapshot = WirelessService(registry).snapshot()
        backend = next(item for item in snapshot["backends"] if item["id"] == "proxmark-hf")

        self.assertTrue(backend["available"])
        self.assertIn("capture", backend["actions"])
        self.assertNotIn("replay", backend["actions"])


if __name__ == "__main__":
    unittest.main()
