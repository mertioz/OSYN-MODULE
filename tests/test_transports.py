import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from app.errors import (
    TransportConnectionError,
    TransportTimeoutError,
    TransportUnavailableError,
)
from app.transports.fake import MemoryTransport
from app.transports.serial import SerialTransport


class FakeSerialConnection:
    def __init__(self, read_data=b"data", line_data=b"line\n"):
        self.is_open = True
        self.read_data = read_data
        self.line_data = line_data
        self.writes = []
        self.closed = False
        self.read_error = None
        self.write_error = None

    def read(self, size):
        if self.read_error is not None:
            raise self.read_error
        result = self.read_data[:size]
        self.read_data = self.read_data[size:]
        return result

    def readline(self, _size):
        if self.read_error is not None:
            raise self.read_error
        return self.line_data

    def write(self, data):
        if self.write_error is not None:
            raise self.write_error
        self.writes.append(data)
        return len(data)

    def close(self):
        self.closed = True
        self.is_open = False


class SerialTransportTests(unittest.TestCase):
    def test_settle_drains_residual_bytes_without_writing_and_restores_timeout(self):
        connection=FakeSerialConnection(read_data=b"residual frame")
        connection.timeout=0.7
        transport=SerialTransport("fixture",serial_factory=lambda **kwargs:connection)
        transport.open()
        self.assertEqual(transport.settle_input(quiet=.005,maximum=.05),14)
        self.assertEqual(connection.timeout,0.7)
        self.assertEqual(connection.writes,[])
        transport.close()

    def test_settle_has_size_and_cancellation_bounds(self):
        from app.runtime.jobs import JobContext, JobCancelled
        import threading
        connection=FakeSerialConnection(read_data=b"too much")
        connection.timeout=.8
        transport=SerialTransport("fixture",serial_factory=lambda **kwargs:connection)
        transport.open()
        with self.assertRaises(TransportTimeoutError):transport.settle_input(max_bytes=1)
        self.assertEqual(connection.timeout,.8)
        cancelled=threading.Event();cancelled.set()
        with self.assertRaises(JobCancelled):transport.settle_input(JobContext("x",cancelled,lambda *args:None))
        self.assertEqual(connection.timeout,.8)
        with self.assertRaises(ValueError):transport.settle_input(maximum=float("inf"))
        transport.close()

    def test_does_not_open_automatically(self):
        factory = Mock()

        transport = SerialTransport("COM7", serial_factory=factory)

        self.assertFalse(transport.is_open)
        factory.assert_not_called()

    def test_open_uses_configured_parameters(self):
        connection = FakeSerialConnection()
        factory = Mock(return_value=connection)
        transport = SerialTransport(
            "COM7", baudrate=9600, timeout=0.5, serial_factory=factory
        )

        transport.open()

        self.assertTrue(transport.is_open)
        factory.assert_called_once_with(
            port="COM7",
            baudrate=9600,
            timeout=0.5,
            write_timeout=0.5,
        )

    def test_open_forwards_non_default_serial_format(self):
        connection = FakeSerialConnection()
        factory = Mock(return_value=connection)
        transport = SerialTransport(
            "COM7",
            baudrate=19200,
            timeout=0.5,
            bytesize=7,
            parity="E",
            stopbits=2,
            serial_factory=factory,
        )

        transport.open()

        self.assertEqual(factory.call_args.kwargs["bytesize"], 7)
        self.assertEqual(factory.call_args.kwargs["parity"], "E")
        self.assertEqual(factory.call_args.kwargs["stopbits"], 2.0)

    def test_close_is_guaranteed_and_idempotent(self):
        connection = FakeSerialConnection()
        transport = SerialTransport("COM7", serial_factory=lambda **_kwargs: connection)
        transport.open()

        transport.close()
        transport.close()

        self.assertTrue(connection.closed)
        self.assertFalse(transport.is_open)

    def test_context_manager_opens_and_closes(self):
        connection = FakeSerialConnection()
        transport = SerialTransport("COM7", serial_factory=lambda **_kwargs: connection)

        with transport as opened:
            self.assertIs(opened, transport)
            self.assertTrue(opened.is_open)

        self.assertTrue(connection.closed)

    def test_reads_bytes(self):
        connection = FakeSerialConnection(read_data=b"abcdef")
        transport = SerialTransport("COM7", serial_factory=lambda **_kwargs: connection)
        transport.open()

        self.assertEqual(transport.read(3), b"abc")

    def test_writes_bytes(self):
        connection = FakeSerialConnection()
        transport = SerialTransport("COM7", serial_factory=lambda **_kwargs: connection)
        transport.open()

        self.assertEqual(transport.write(b"hello"), 5)
        self.assertEqual(connection.writes, [b"hello"])

    def test_empty_read_becomes_timeout(self):
        connection = FakeSerialConnection(read_data=b"")
        transport = SerialTransport("COM7", serial_factory=lambda **_kwargs: connection)
        transport.open()

        with self.assertRaises(TransportTimeoutError):
            transport.read(1)

    def test_open_error_is_normalized(self):
        transport = SerialTransport(
            "COM7",
            serial_factory=Mock(side_effect=OSError("port refuse")),
        )

        with self.assertRaisesRegex(TransportConnectionError, "port refuse"):
            transport.open()

    def test_open_rejects_missing_connection_result(self):
        transport = SerialTransport("COM7", serial_factory=Mock(return_value=None))

        with self.assertRaisesRegex(TransportConnectionError, "aucune connexion"):
            transport.open()

    def test_pyserial_timeout_error_is_normalized(self):
        class FakeSerialTimeout(Exception):
            pass

        fake_serial_module = SimpleNamespace(
            SerialTimeoutException=FakeSerialTimeout,
        )
        transport = SerialTransport(
            "COM7",
            serial_factory=Mock(side_effect=FakeSerialTimeout("timeout")),
        )

        with patch("app.transports.serial._serial", fake_serial_module):
            with self.assertRaises(TransportTimeoutError):
                transport.open()

    def test_read_error_is_normalized(self):
        connection = FakeSerialConnection()
        connection.read_error = OSError("cable retire")
        transport = SerialTransport("COM7", serial_factory=lambda **_kwargs: connection)
        transport.open()

        with self.assertRaisesRegex(TransportConnectionError, "cable retire"):
            transport.read(1)

    def test_readline_uses_bounded_serial_read(self):
        connection = FakeSerialConnection(line_data=b"message\n")
        transport = SerialTransport("COM7", serial_factory=lambda **_kwargs: connection)
        transport.open()

        self.assertEqual(transport.readline(max_bytes=64), b"message\n")

    def test_incomplete_readline_becomes_timeout(self):
        connection = FakeSerialConnection(line_data=b"partial")
        transport = SerialTransport("COM7", serial_factory=lambda **_kwargs: connection)
        transport.open()

        with self.assertRaises(TransportTimeoutError):
            transport.readline(max_bytes=64)

    @patch("app.transports.serial._serial", None)
    def test_missing_pyserial_is_explicit(self):
        with self.assertRaises(TransportUnavailableError):
            SerialTransport("COM7").open()


class MemoryTransportTests(unittest.TestCase):
    def test_receives_and_consumes_rx_data(self):
        transport = MemoryTransport(rx_data=b"abcdef")
        transport.open()

        self.assertEqual(transport.read(2), b"ab")
        self.assertEqual(transport.read(4), b"cdef")

    def test_records_transmitted_data(self):
        transport = MemoryTransport()
        transport.open()

        transport.write(b"hello")
        transport.writeline(b"world")

        self.assertEqual(transport.written_data, b"helloworld\n")

    def test_rejects_non_byte_payloads(self):
        transport = MemoryTransport()
        transport.open()

        with self.assertRaises(TypeError):
            transport.write("text")

    def test_readline_uses_memory_rx(self):
        transport = MemoryTransport(rx_data=b"line one\nrest")
        transport.open()

        self.assertEqual(transport.readline(), b"line one\n")

    def test_empty_rx_simulates_timeout(self):
        transport = MemoryTransport()
        transport.open()

        with self.assertRaises(TransportTimeoutError):
            transport.read()

    def test_explicit_timeout_simulation(self):
        transport = MemoryTransport(rx_data=b"ready")
        transport.open()
        transport.simulate_timeout()

        with self.assertRaises(TransportTimeoutError):
            transport.read()

    def test_connection_error_simulation(self):
        transport = MemoryTransport()
        transport.open()
        transport.simulate_connection_error()

        with self.assertRaises(TransportConnectionError):
            transport.write(b"data")

    def test_context_manager_closes_transport(self):
        transport = MemoryTransport()

        with transport:
            self.assertTrue(transport.is_open)

        self.assertFalse(transport.is_open)

    def test_fail_on_open(self):
        with self.assertRaises(TransportConnectionError):
            MemoryTransport(fail_on_open=True).open()


if __name__ == "__main__":
    unittest.main()
