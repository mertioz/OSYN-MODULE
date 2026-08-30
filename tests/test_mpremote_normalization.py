import subprocess
import sys
import tempfile
import unittest
import zlib
from collections import deque
from io import StringIO
from pathlib import Path

from app.devices.filesystems import (
    CommandResult,
    DeviceCommandRunner,
    DeviceOperationError,
    MpremoteFilesystem,
    normalize_mpremote_cleanup,
)
from tests.test_device_architecture import usb_device
from app.devices.registry import SharedDeviceRegistry


CLEANUP_EPROTO = """Traceback (most recent call last):
  File "/venv/mpremote/transport_serial.py", line 140, in close
    self._serial.rts = False
  File "/venv/serial/serialposix.py", line 715, in _update_rts_state
OSError: [Errno 71] Protocol error
"""


def result(returncode=0, stdout="", stderr=""):
    return CommandResult(("mpremote",), returncode, stdout, stderr)


class MpremoteCleanupNormalizationTests(unittest.TestCase):
    def test_normal_zero_result_is_unchanged(self):
        normal = result(stdout="ok\n")

        self.assertIs(
            normalize_mpremote_cleanup(normal, evidence=lambda _value: True),
            normal,
        )

    def test_cleanup_eproto_is_normalized_only_with_operation_evidence(self):
        normalized = normalize_mpremote_cleanup(
            result(1, stdout="OSYN_OK\n", stderr=CLEANUP_EPROTO),
            evidence=lambda value: "OSYN_OK" in value.stdout,
        )

        self.assertEqual(normalized.returncode, 0)
        self.assertEqual(normalized.warnings[0].code, "MPREMOTE_CLEANUP_EPROTO")

    def test_cleanup_eproto_without_success_evidence_remains_failure(self):
        with self.assertRaises(DeviceOperationError) as raised:
            normalize_mpremote_cleanup(
                result(1, stderr=CLEANUP_EPROTO),
                evidence=lambda _value: False,
            )

        self.assertEqual(raised.exception.code, "COMMAND_FAILED")
        self.assertFalse(raised.exception.details["operation_evidence"])

    def test_ordinary_remote_failure_is_not_normalized(self):
        with self.assertRaises(DeviceOperationError) as raised:
            normalize_mpremote_cleanup(
                result(1, stderr="ValueError: remote command failed"),
                evidence=lambda _value: True,
            )

        self.assertEqual(raised.exception.code, "COMMAND_FAILED")

    def test_disconnect_and_permission_errors_keep_specific_codes(self):
        for message, code in (
            ("could not enter raw repl: no device", "DEVICE_DISCONNECTED"),
            ("Permission denied: /dev/ttyACM1", "DEVICE_PERMISSION"),
        ):
            with self.subTest(message=message):
                with self.assertRaises(DeviceOperationError) as raised:
                    normalize_mpremote_cleanup(
                        result(1, stderr=message),
                        evidence=lambda _value: True,
                    )
                self.assertEqual(raised.exception.code, code)


class DeviceCommandRunnerFailureTests(unittest.TestCase):
    def test_timeout_is_never_normalized(self):
        class Process:
            stdout = StringIO("")
            stderr = StringIO("")
            stdin = None
            returncode = None

            def poll(self):
                return self.returncode

            def terminate(self):
                self.returncode = -15

            def wait(self, timeout=None):
                return self.returncode

            def kill(self):
                self.returncode = -9

        with self.assertRaises(DeviceOperationError) as raised:
            DeviceCommandRunner(
                popen_factory=lambda *_args, **_kwargs: Process(),
                timeout=0.001,
            ).run(("mpremote", "connect", "port"), check=False)

        self.assertEqual(raised.exception.code, "COMMAND_TIMEOUT")


class MpremoteAdapterVerificationTests(unittest.TestCase):
    def test_default_invocation_uses_current_python_module(self):
        adapter = MpremoteFilesystem()

        self.assertEqual(adapter.executable, (sys.executable, "-m", "mpremote"))

    def _device(self):
        registry = SharedDeviceRegistry()
        registry.replace_usb((usb_device(),))
        return registry.list()[0]

    def test_probe_accepts_proven_cleanup_eproto_and_exposes_warning(self):
        class Runner:
            def run(self, argv, context=None, check=True):
                compile(argv[-1], "<mpremote-probe>", "exec")
                return CommandResult(
                    tuple(argv),
                    1,
                    "OSYN_MICROPYTHON\n(version info)\n",
                    CLEANUP_EPROTO,
                )

        info = MpremoteFilesystem(Runner()).probe(self._device())

        self.assertEqual(info["runtime"], "MicroPython")
        self.assertEqual(info["warnings"][0]["code"], "MPREMOTE_CLEANUP_EPROTO")

    def test_probe_parses_structured_board_health_metadata(self):
        class Runner:
            def run(self, argv, context=None, check=True):
                return CommandResult(
                    tuple(argv),
                    0,
                    (
                        "OSYN_MICROPYTHON\n"
                        'OSYN_MICROPYTHON_INFO:{"firmware":"MicroPython 1.29",'
                        '"board":"Raspberry Pi Pico 2 W with RP2350",'
                        '"cpu_frequency_hz":150000000,"memory_free":100000,'
                        '"memory_allocated":20000}\n'
                    ),
                    "",
                )

        info = MpremoteFilesystem(Runner()).probe(self._device())

        self.assertEqual(info["board"], "Raspberry Pi Pico 2 W with RP2350")
        self.assertEqual(info["cpu_frequency_hz"], 150_000_000)

    def test_list_and_run_use_mpremote_command_terminator_before_marker(self):
        commands = []

        class Runner:
            def run(self, argv, context=None, check=True):
                commands.append(tuple(argv))
                marker = next(value for value in argv if "OSYN_MPREMOTE_OK_" in value)
                marker = marker.split("'")[1]
                return CommandResult(tuple(argv), 0, marker + "\n", "")

        adapter = MpremoteFilesystem(Runner(), marker_factory=lambda: "token")
        adapter.list(self._device(), "/")
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "ok.py"
            source.write_text("value = 1", encoding="utf-8")
            adapter.run_python(self._device(), source)

        self.assertIn("+", commands[0])
        self.assertIn("+", commands[1])
        self.assertLess(commands[0].index("+"), commands[0].index("exec"))

    def test_probe_rejects_eproto_before_handshake_marker(self):
        class Runner:
            def run(self, argv, context=None, check=True):
                return CommandResult(tuple(argv), 1, "", CLEANUP_EPROTO)

        with self.assertRaises(DeviceOperationError):
            MpremoteFilesystem(Runner()).probe(self._device())

    def test_upload_cleanup_eproto_requires_matching_remote_size_and_crc(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "payload.bin"
            source.write_bytes(b"verified payload")
            checksum = zlib.crc32(source.read_bytes()) & 0xFFFFFFFF
            marker = f"OSYN_MPREMOTE_VERIFY_token:{source.stat().st_size}:{checksum}\n"

            class Runner:
                def __init__(self):
                    self.results = deque(
                        (
                            result(1, stderr=CLEANUP_EPROTO),
                            result(0, stdout=marker),
                        )
                    )

                def run(self, argv, context=None, check=True):
                    return self.results.popleft()

            transfer = MpremoteFilesystem(
                Runner(), marker_factory=lambda: "token"
            ).upload(self._device(), source, "/payload.bin")

        self.assertEqual(transfer.bytes_transferred, len(b"verified payload"))
        self.assertEqual(transfer.warnings[0].code, "MPREMOTE_CLEANUP_EPROTO")

    def test_upload_cleanup_eproto_with_failed_verification_remains_failure(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "payload.bin"
            source.write_bytes(b"payload")

            class Runner:
                def __init__(self):
                    self.results = deque(
                        (
                            result(1, stderr=CLEANUP_EPROTO),
                            result(0, stdout="OSYN_MPREMOTE_VERIFY_token:0:0\n"),
                        )
                    )

                def run(self, argv, context=None, check=True):
                    return self.results.popleft()

            with self.assertRaises(DeviceOperationError) as raised:
                MpremoteFilesystem(
                    Runner(), marker_factory=lambda: "token"
                ).upload(self._device(), source, "/payload.bin")

        self.assertEqual(raised.exception.code, "UPLOAD_UNVERIFIED")

    def test_failed_remote_python_execution_is_preserved_even_with_rc_zero(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "fail.py"
            source.write_text("raise ValueError('boom')", encoding="utf-8")

            class Runner:
                def run(self, argv, context=None, check=True):
                    return result(
                        0,
                        stdout=(
                            "Traceback (most recent call last):\n"
                            "ValueError: boom\n"
                            "OSYN_MPREMOTE_OK_token\n"
                        ),
                    )

            with self.assertRaises(DeviceOperationError) as raised:
                MpremoteFilesystem(
                    Runner(), marker_factory=lambda: "token"
                ).run_python(self._device(), source)

        self.assertEqual(raised.exception.code, "REMOTE_EXECUTION_FAILED")


if __name__ == "__main__":
    unittest.main()
