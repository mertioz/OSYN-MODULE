import io
import logging
import subprocess
import threading
import unittest
from unittest.mock import patch

from app.network.command import SubprocessCommandRunner
from app.network.errors import NetworkBackendError
from app.network.models import SecretText


class CommandRunnerTests(unittest.TestCase):
    @patch("app.network.command.subprocess.Popen")
    def test_interactive_bluez_confirmation_maps_confirm_and_reject(
        self,
        popen,
    ):
        for accepted, expected_input in ((True, "yes\n"), (False, "no\n")):
            with self.subTest(accepted=accepted):
                response_written = threading.Event()

                class Input(io.StringIO):
                    saved = ""

                    def flush(self):
                        response_written.set()
                        return super().flush()

                    def close(self):
                        self.saved = self.getvalue()
                        super().close()

                class Process:
                    stdout = io.StringIO("Confirm passkey 123456 (yes/no): ")
                    stdin = Input()

                    def wait(self, timeout):
                        response_written.wait(timeout=1)
                        return 0

                    def kill(self):
                        return None

                process = Process()
                popen.return_value = process
                challenges = []

                result = SubprocessCommandRunner().run(
                    ("bluetoothctl", "pair", "AA:BB:CC:DD:EE:FF"),
                    timeout=5,
                    backend="BlueZ",
                    operation="device.pair",
                    confirmation=(
                        lambda code, choice=accepted: challenges.append(code)
                        or choice
                    ),
                )

                self.assertEqual(challenges, ["123456"])
                self.assertEqual(process.stdin.saved, expected_input)
                self.assertNotIn("123456", result.stdout)
                self.assertIn("<redacted>", result.stdout)

    @patch("app.network.command.subprocess.run")
    def test_secret_uses_stdin_is_redacted_and_is_cleared(self, run):
        secret = SecretText("ultra-secret-45")
        run.return_value = subprocess.CompletedProcess(
            ["nmcli"],
            0,
            stdout="connected ultra-secret-45",
            stderr="",
        )
        runner = SubprocessCommandRunner()

        with self.assertLogs("osyn.network.command", logging.INFO) as logs:
            result = runner.run(
                ("nmcli", "connection", "up", "passwd-file", "/dev/stdin"),
                timeout=5,
                backend="NetworkManager",
                operation="wifi.connect",
                secret_input=secret,
                secret_format="wifi-sec.psk:{}\n",
            )

        self.assertEqual(run.call_args.kwargs["input"], "wifi-sec.psk:ultra-secret-45\n")
        self.assertNotIn("ultra-secret-45", run.call_args.args[0])
        self.assertEqual(result.stdout, "connected <redacted>")
        self.assertEqual(secret.reveal(), "")
        self.assertNotIn("ultra-secret-45", "\n".join(logs.output))

    @patch("app.network.command.subprocess.run", side_effect=subprocess.TimeoutExpired("nmcli", 2))
    def test_timeout_becomes_structured_retryable_error(self, _run):
        with self.assertRaises(NetworkBackendError) as raised:
            SubprocessCommandRunner().run(
                ("nmcli", "device", "status"),
                timeout=2,
                backend="NetworkManager",
                operation="status",
            )

        self.assertEqual(raised.exception.code, "TIMEOUT")
        self.assertTrue(raised.exception.retryable)
        self.assertEqual(raised.exception.details["timeout_seconds"], 2)

    @patch("app.network.command.subprocess.run", side_effect=FileNotFoundError())
    def test_missing_tool_is_backend_unavailable(self, _run):
        with self.assertRaises(NetworkBackendError) as raised:
            SubprocessCommandRunner().run(
                ("bluetoothctl", "show"),
                timeout=2,
                backend="BlueZ",
                operation="status",
            )

        self.assertEqual(raised.exception.code, "BACKEND_UNAVAILABLE")

    @patch("app.network.command.subprocess.run")
    def test_polkit_denial_is_structured_without_command_arguments(self, run):
        run.return_value = subprocess.CompletedProcess(
            ["nmcli"],
            4,
            stdout="",
            stderr="Not authorized to control networking",
        )

        with self.assertRaises(NetworkBackendError) as raised:
            SubprocessCommandRunner().run(
                ("nmcli", "radio", "wifi", "off"),
                timeout=2,
                backend="NetworkManager",
                operation="wifi.power",
            )

        self.assertEqual(raised.exception.code, "PRIVILEGE_DENIED")
        self.assertFalse(raised.exception.retryable)

    @patch("app.network.command.subprocess.run")
    def test_rfkill_permission_denial_is_structured(self, run):
        run.return_value = subprocess.CompletedProcess(
            ["rfkill"],
            1,
            stdout="",
            stderr="rfkill: /dev/rfkill: Operation not permitted",
        )

        with self.assertRaises(NetworkBackendError) as raised:
            SubprocessCommandRunner().run(
                ("rfkill", "unblock", "bluetooth"),
                timeout=5,
                backend="BlueZ",
                operation="controller.rfkill_unblock",
            )

        self.assertEqual(raised.exception.code, "PRIVILEGE_DENIED")
        self.assertFalse(raised.exception.retryable)

    @patch("app.network.command.subprocess.run")
    def test_bluez_dbus_access_denial_is_structured(self, run):
        run.return_value = subprocess.CompletedProcess(
            ["bluetoothctl"],
            1,
            stdout="",
            stderr=(
                "org.freedesktop.DBus.Error.AccessDenied: "
                "Rejected send message, 1 matched rules"
            ),
        )

        with self.assertRaises(NetworkBackendError) as raised:
            SubprocessCommandRunner().run(
                ("bluetoothctl", "power", "on"),
                timeout=5,
                backend="BlueZ",
                operation="controller.power",
            )

        self.assertEqual(raised.exception.code, "PRIVILEGE_DENIED")
        self.assertEqual(raised.exception.operation, "controller.power")

    @patch("app.network.command.subprocess.run")
    def test_bluez_generated_confirmation_code_is_redacted_from_failure(self, run):
        run.return_value = subprocess.CompletedProcess(
            ["bluetoothctl"],
            1,
            stdout="Confirm passkey 123456 (yes/no): no response",
            stderr="",
        )

        with self.assertRaises(NetworkBackendError) as raised:
            SubprocessCommandRunner().run(
                ("bluetoothctl", "pair", "AA:BB:CC:DD:EE:FF"),
                timeout=5,
                backend="BlueZ",
                operation="device.pair",
                input_text="yes\n",
            )

        self.assertNotIn("123456", raised.exception.message)
        self.assertIn("<redacted>", raised.exception.message)

    def test_timeout_and_stdin_sources_are_validated(self):
        runner = SubprocessCommandRunner()
        with self.assertRaises(ValueError):
            runner.run((), timeout=1, backend="x", operation="x")
        with self.assertRaises(ValueError):
            runner.run(("nmcli",), timeout=121, backend="x", operation="x")
        with self.assertRaises(ValueError):
            runner.run(
                ("nmcli",),
                timeout=1,
                backend="x",
                operation="x",
                secret_input=SecretText("secret"),
                input_text="other",
            )
        with self.assertRaises(ValueError):
            SecretText("line-one\nsetting.injection:value")


if __name__ == "__main__":
    unittest.main()
