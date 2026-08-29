import threading
import time
import unittest

from app.configuration import RuntimeSettings
from app.runtime.models import JobState
from app.runtime.service import RuntimeService
from app.runtime.storage import MemoryStore
from app.transports.fake import MemoryTransport
from app.usb.errors import USBError
from app.usb.serial_session import SerialSettings, USBSerialSession
from app.usb.service import USBService


def wait_until(predicate, timeout=1.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.005)
    raise AssertionError("condition USB série non atteinte")


class USBSerialSessionTests(unittest.TestCase):
    def setUp(self):
        self.transport = MemoryTransport(timeout=0.05)
        self.session = USBSerialSession(lambda _settings: self.transport)
        self.addCleanup(self.session.disconnect)

    def connect(self):
        self.session.connect(SerialSettings("/dev/ttyACM0", timeout=0.05))

    def test_discovery_does_not_open_or_transmit(self):
        self.assertFalse(self.transport.is_open)
        self.assertEqual(self.transport.written_data, b"")

    def test_connect_disconnect_text_and_hex_transmission(self):
        self.connect()

        self.assertEqual(self.session.send_text("hello"), 5)
        self.assertEqual(self.session.send_hex("DE AD BE EF"), 4)
        self.session.disconnect()

        self.assertEqual(self.transport.written_data, b"hello\xde\xad\xbe\xef")
        self.assertFalse(self.session.connected)

    def test_receive_and_malformed_utf8_are_bounded_and_safe(self):
        session = USBSerialSession(
            lambda _settings: self.transport,
            max_records=3,
            max_rx_bytes=6,
        )
        self.addCleanup(session.disconnect)
        session.connect(SerialSettings("/dev/ttyACM0", timeout=0.05))
        for payload in (b"ab", b"cd", b"\xff\xfe", b"gh"):
            self.transport.queue_rx(payload)
            wait_until(lambda: session.snapshot()["records"] and session.snapshot()["records"][-1]["hex"] == payload.hex(" ").upper())

        snapshot = session.snapshot()

        self.assertLessEqual(snapshot["record_count"], 3)
        self.assertLessEqual(snapshot["buffer_bytes"], 6)
        self.assertIn("�", "".join(item["text"] for item in snapshot["records"]))

    def test_read_timeout_keeps_session_connected(self):
        self.connect()
        time.sleep(0.06)

        self.assertTrue(self.session.connected)
        self.assertIsNone(self.session.snapshot()["error"])

    def test_port_disappearance_disconnects_cleanly(self):
        self.connect()

        self.session.reconcile_ports(set())

        self.assertFalse(self.session.connected)
        self.assertIn("Port disparu", self.session.snapshot()["error"])

        self.session.connect(SerialSettings("/dev/ttyACM1", timeout=0.05))
        self.assertTrue(self.session.connected)
        self.assertIsNone(self.session.snapshot()["error"])

    def test_permission_or_busy_open_is_structured(self):
        failing = USBSerialSession(
            lambda _settings: MemoryTransport(fail_on_open=True)
        )

        with self.assertRaises(USBError) as raised:
            failing.connect(SerialSettings("/dev/ttyUSB0"))

        self.assertEqual(raised.exception.code, "SERIAL_OPEN_FAILED")

    def test_invalid_hex_is_never_transmitted(self):
        self.connect()

        with self.assertRaises(ValueError):
            self.session.send_hex("GG 12")

        self.assertEqual(self.transport.written_data, b"")


class USBSerialServiceTests(unittest.TestCase):
    def setUp(self):
        self.runtime = RuntimeService(
            RuntimeSettings(max_workers=1, queue_capacity=4),
            store=MemoryStore(),
        )
        self.addCleanup(self.runtime.close)
        self.transport = MemoryTransport(timeout=0.05)
        self.session = USBSerialSession(lambda _settings: self.transport)
        self.service = USBService(self.runtime, serial_session=self.session)
        self.addCleanup(self.service.close)

    def wait(self, record):
        return self.runtime.jobs_manager.wait(record.id, timeout=2)

    def test_runtime_jobs_connect_send_and_disconnect(self):
        connected = self.wait(
            self.service.submit_serial_connect(SerialSettings("COM7", timeout=0.05))
        )
        sent = self.wait(self.service.submit_serial_text("OSYN"))
        disconnected = self.wait(self.service.submit_serial_disconnect())

        self.assertEqual(connected.state, JobState.SUCCEEDED)
        self.assertEqual(sent.result["written"], 4)
        self.assertEqual(disconnected.state, JobState.SUCCEEDED)
        self.assertEqual(self.transport.written_data, b"OSYN")

    def test_connect_job_cancellation_closes_transport(self):
        opened = threading.Event()
        release = threading.Event()

        class SlowTransport(MemoryTransport):
            def open(self):
                opened.set()
                release.wait(1)
                super().open()

        slow = SlowTransport(timeout=0.05)
        service = USBService(
            self.runtime,
            serial_session=USBSerialSession(lambda _settings: slow),
        )
        self.addCleanup(service.close)
        record = service.submit_serial_connect(SerialSettings("COM8", timeout=0.05))
        self.assertTrue(opened.wait(1))

        self.runtime.jobs_manager.cancel(record.id)
        release.set()
        finished = self.wait(record)

        self.assertEqual(finished.state, JobState.CANCELLED)
        self.assertFalse(slow.is_open)


if __name__ == "__main__":
    unittest.main()
