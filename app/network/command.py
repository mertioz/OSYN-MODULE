from __future__ import annotations

import logging
import os
import re
import subprocess
import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol, Sequence

from app.network.errors import NetworkBackendError
from app.network.models import SecretText


COMMAND_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
MAX_OUTPUT_CHARS = 131_072
PAIRING_CODE_PATTERN = re.compile(
    r"(?i)(\b(?:confirm\s+)?passkey|\bpin(?:\s+code)?)"
    r"(\s*[:=]?\s*)[0-9A-Za-z]{1,16}"
)
PAIRING_CHALLENGE_PATTERN = re.compile(
    r"(?i)\bconfirm\s+passkey\s+([0-9]{1,6})\s+\(yes/no\)"
)


@dataclass(frozen=True, slots=True)
class CommandResult:
    stdout: str
    stderr: str = ""
    returncode: int = 0


class CommandExecutor(Protocol):
    def run(
        self,
        args: Sequence[str],
        *,
        timeout: float,
        backend: str,
        operation: str,
        secret_input: SecretText | None = None,
        secret_format: str = "{}",
        input_text: str | None = None,
        confirmation: Callable[[str], bool] | None = None,
    ) -> CommandResult: ...


class SubprocessCommandRunner:
    """Finite subprocess boundary that never logs command arguments or secrets."""

    def __init__(self) -> None:
        self._logger = logging.getLogger("osyn.network.command")

    def run(
        self,
        args: Sequence[str],
        *,
        timeout: float,
        backend: str,
        operation: str,
        secret_input: SecretText | None = None,
        secret_format: str = "{}",
        input_text: str | None = None,
        confirmation: Callable[[str], bool] | None = None,
    ) -> CommandResult:
        if not 0 < timeout <= 120:
            raise ValueError("timeout reseau invalide")
        command = tuple(str(value) for value in args)
        if not command or not command[0]:
            raise ValueError("commande reseau vide")
        if secret_input is not None and input_text is not None:
            secret_input.clear()
            raise ValueError("une seule source stdin est autorisee")
        if confirmation is not None and (secret_input is not None or input_text is not None):
            if secret_input is not None:
                secret_input.clear()
            raise ValueError("la confirmation interactive exige un stdin dedie")
        secret_value = secret_input.reveal() if secret_input is not None else None
        stdin_value = (
            secret_format.format(secret_value)
            if secret_value is not None
            else input_text
        )
        log = self._logger.debug if _routine_operation(operation) else self._logger.info
        log("Operation reseau %s/%s demarree", backend, operation)
        if confirmation is not None:
            result = self._run_with_confirmation(
                command,
                timeout=timeout,
                backend=backend,
                operation=operation,
                confirmation=confirmation,
            )
            log("Operation reseau %s/%s terminee", backend, operation)
            return result
        try:
            completed = subprocess.run(
                command,
                input=stdin_value,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
                shell=False,
                env=_command_environment(),
            )
        except FileNotFoundError as exc:
            raise NetworkBackendError(
                "BACKEND_UNAVAILABLE",
                backend,
                operation,
                f"outil systeme indisponible: {command[0]}",
            ) from exc
        except subprocess.TimeoutExpired as exc:
            raise NetworkBackendError(
                "TIMEOUT",
                backend,
                operation,
                "operation reseau expiree",
                retryable=True,
                details={"timeout_seconds": timeout},
            ) from exc
        finally:
            if secret_input is not None:
                secret_input.clear()

        result = _checked_result(
            completed.stdout,
            completed.stderr,
            completed.returncode,
            secret_value,
            backend,
            operation,
        )
        log("Operation reseau %s/%s terminee", backend, operation)
        return result

    def _run_with_confirmation(
        self,
        command: tuple[str, ...],
        *,
        timeout: float,
        backend: str,
        operation: str,
        confirmation: Callable[[str], bool],
    ) -> CommandResult:
        try:
            process = subprocess.Popen(
                command,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                shell=False,
                env=_command_environment(),
            )
        except FileNotFoundError as exc:
            raise NetworkBackendError(
                "BACKEND_UNAVAILABLE",
                backend,
                operation,
                f"outil systeme indisponible: {command[0]}",
            ) from exc

        output: list[str] = []
        responded = threading.Event()

        def read_output() -> None:
            recent = ""
            if process.stdout is None:
                return
            while True:
                character = process.stdout.read(1)
                if not character:
                    return
                if len(output) < MAX_OUTPUT_CHARS:
                    output.append(character)
                recent = (recent + character)[-256:]
                match = PAIRING_CHALLENGE_PATTERN.search(recent)
                if match is None or responded.is_set():
                    continue
                responded.set()
                try:
                    accepted = bool(confirmation(match.group(1)))
                except Exception:
                    accepted = False
                try:
                    if process.stdin is not None:
                        process.stdin.write("yes\n" if accepted else "no\n")
                        process.stdin.flush()
                except (BrokenPipeError, OSError, ValueError):
                    return

        reader = threading.Thread(
            target=read_output,
            name="osyn-bluetooth-confirmation",
            daemon=True,
        )
        reader.start()
        try:
            returncode = process.wait(timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            process.kill()
            process.wait(timeout=2)
            raise NetworkBackendError(
                "TIMEOUT",
                backend,
                operation,
                "operation reseau expiree",
                retryable=True,
                details={"timeout_seconds": timeout},
            ) from exc
        finally:
            if process.stdin is not None:
                process.stdin.close()
            reader.join(timeout=1)

        return _checked_result(
            "".join(output),
            "",
            returncode,
            None,
            backend,
            operation,
        )


def _bounded_redacted(
    value: str | None,
    secret: str | None,
    operation: str,
) -> str:
    text = value or ""
    if secret:
        text = text.replace(secret, "<redacted>")
    if operation == "device.pair":
        text = PAIRING_CODE_PATTERN.sub(r"\1\2<redacted>", text)
    return text[:MAX_OUTPUT_CHARS]


def _checked_result(
    stdout_value: str | None,
    stderr_value: str | None,
    returncode: int,
    secret: str | None,
    backend: str,
    operation: str,
) -> CommandResult:
    stdout = _bounded_redacted(stdout_value, secret, operation)
    stderr = _bounded_redacted(stderr_value, secret, operation)
    if returncode != 0:
        message = stderr.strip() or stdout.strip() or "commande systeme en echec"
        lowered = message.casefold()
        permission_denied = any(
            marker in lowered
            for marker in (
                "not authorized",
                "permission denied",
                "access denied",
                "insufficient privileges",
                "operation not permitted",
                "not permitted",
                "must be root",
                "org.freedesktop.dbus.error.accessdenied",
                "rejected send message",
            )
        )
        raise NetworkBackendError(
            "PRIVILEGE_DENIED" if permission_denied else "COMMAND_FAILED",
            backend,
            operation,
            message,
            retryable=not permission_denied,
            details={"returncode": returncode},
        )
    return CommandResult(stdout=stdout, stderr=stderr, returncode=0)


def _command_environment() -> dict[str, str]:
    return {
        "LANG": "C",
        "LC_ALL": "C",
        "NO_COLOR": "1",
        "PATH": COMMAND_PATH,
    }


def _routine_operation(operation: str) -> bool:
    return operation in {
        "status",
        "profiles.list",
        "profile.details",
        "device.details",
        "wifi.current",
        "wifi.radio.status",
        "wifi.scan.interfaces",
        "wifi.scan.device_path",
        "wifi.scan.last_scan",
        "wifi.scan.results",
        "controller.status",
        "controller.rfkill_status",
        "devices.list",
        "devices.paired",
        "devices.trusted",
        "devices.connected",
        "device.info",
    }
