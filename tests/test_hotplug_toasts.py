import time
import unittest
import subprocess
from io import StringIO
from unittest.mock import Mock, patch

from app.devices.hotplug import (
    HotplugDebouncer,
    HotplugEvent,
    UdevMonitor,
    parse_udev_properties,
)
from app.ui.toasts import ToastQueue
from app.usb.models import USBDevice, USBInventory
from app.usb.service import USBService


class HotplugEventTests(unittest.TestCase):
    def test_udev_stop_closes_pipes_waits_and_is_idempotent(self):
        class Process:
            def __init__(self):
                self.stdin = StringIO("")
                self.stdout = StringIO("")
                self.stderr = StringIO("")
                self.returncode = None
                self.terminate_calls = 0
                self.wait_calls = 0

            def poll(self):
                return self.returncode

            def terminate(self):
                self.terminate_calls += 1
                self.returncode = 0

            def wait(self, timeout=None):
                self.wait_calls += 1
                return self.returncode

            def kill(self):
                self.returncode = -9

        process = Process()
        monitor = UdevMonitor(lambda _event: None, popen_factory=lambda *_a, **_k: process)
        with patch("app.devices.hotplug.os.name", "posix"):
            self.assertTrue(monitor.start())
        monitor.stop()
        monitor.stop()

        self.assertEqual(process.terminate_calls, 1)
        self.assertGreaterEqual(process.wait_calls, 1)
        self.assertTrue(process.stdin.closed)
        self.assertTrue(process.stdout.closed)
        self.assertTrue(process.stderr.closed)
        self.assertFalse(monitor.running)

    def test_udev_stop_kills_only_after_bounded_grace_wait(self):
        class Process:
            stdin = None

            def __init__(self):
                self.stdout = StringIO("")
                self.stderr = None
                self.returncode = None
                self.killed = False
                self.wait_calls = 0

            def poll(self):
                return self.returncode

            def terminate(self):
                return None

            def wait(self, timeout=None):
                self.wait_calls += 1
                if not self.killed:
                    raise subprocess.TimeoutExpired("udevadm", timeout)
                self.returncode = -9
                return self.returncode

            def kill(self):
                self.killed = True

        process = Process()
        monitor = UdevMonitor(lambda _event: None, popen_factory=lambda *_a, **_k: process)
        with patch("app.devices.hotplug.os.name", "posix"):
            monitor.start()
        monitor.stop(timeout=0.05)

        self.assertTrue(process.killed)
        self.assertGreaterEqual(process.wait_calls, 2)
        self.assertTrue(process.stdout.closed)
    def test_parser_accepts_only_relevant_udev_properties(self):
        event = parse_udev_properties(
            {
                "ACTION": "add",
                "SUBSYSTEM": "usb",
                "DEVPATH": "/devices/platform/usb1/1-1",
                "SEQNUM": "42",
            }
        )

        self.assertEqual(event.action, "add")
        self.assertIsNone(
            parse_udev_properties(
                {"ACTION": "add", "SUBSYSTEM": "net", "DEVPATH": "/devices/net0"}
            )
        )

    def test_duplicate_event_is_debounced_with_bounded_state(self):
        debouncer = HotplugDebouncer(interval=0.5, capacity=2)
        event = HotplugEvent("add", "usb", "/devices/1-1")

        self.assertTrue(debouncer.accept(event, now=1.0))
        self.assertFalse(debouncer.accept(event, now=1.2))
        self.assertTrue(debouncer.accept(event, now=1.8))

    def test_started_usb_service_reads_cached_snapshot_without_reenumeration(self):
        device = USBDevice(
            "source",
            "1-1",
            "/sys/1-1",
            1,
            2,
            1,
            2,
            product="Device",
        )
        discovery = Mock()
        discovery.discover.return_value = USBInventory(True, "now", (device,))

        class FakeMonitor:
            running = True
            error = None

            def start(self):
                return True

            def stop(self):
                return None

        service = USBService(Mock(), discovery=discovery, hotplug_monitor=FakeMonitor())
        service.start()
        deadline = time.monotonic() + 1
        while discovery.discover.call_count < 1 and time.monotonic() < deadline:
            time.sleep(0.005)

        service.snapshot()
        service.snapshot()
        service.snapshot()
        service.close()

        self.assertEqual(discovery.discover.call_count, 1)

    def test_hotplug_burst_uses_only_one_deferred_refresh_timer(self):
        class FakeMonitor:
            running = True
            error = None

            def start(self):
                return True

            def stop(self):
                return None

        service = USBService(Mock(), discovery=Mock(), hotplug_monitor=FakeMonitor())
        event = HotplugEvent("add", "usb", "/devices/1-1")
        service._on_hotplug(event)
        timer = service._hotplug_timer
        for _index in range(20):
            service._on_hotplug(event)

        self.assertIs(service._hotplug_timer, timer)
        service.close()


class ToastQueueTests(unittest.TestCase):
    def test_queue_is_bounded_debounced_and_expires(self):
        queue = ToastQueue(capacity=2, duration=2.0, debounce=1.0)
        payload = {"device_id": "one", "name": "Pico 2 W"}

        self.assertTrue(queue.push_device_event("device.connected", payload, now=0.0))
        self.assertFalse(queue.push_device_event("device.connected", payload, now=0.2))
        queue.push_device_event(
            "device.connected", {"device_id": "two", "name": "Drive"}, now=0.3
        )
        queue.push_device_event(
            "device.disconnected", {"device_id": "three", "name": "Radio"}, now=0.4
        )

        self.assertEqual(len(queue), 2)
        self.assertEqual(queue.current(now=0.5).message, "Drive")
        self.assertIsNone(queue.current(now=3.0))

    def test_tapping_state_can_return_connected_device_identity(self):
        queue = ToastQueue()
        queue.push_device_event(
            "device.connected",
            {"device_id": "pico-stable", "name": "Raspberry Pi Pico 2 W"},
            now=1.0,
        )

        notice = queue.dismiss()

        self.assertEqual(notice.device_id, "pico-stable")
        self.assertEqual(notice.title, "Appareil connecté")


if __name__ == "__main__":
    unittest.main()
