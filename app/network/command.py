from __future__ import annotations

import logging
import os
import re
import subprocess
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
    ) -> CommandResult:
        if not 0 < timeout <= 120:
            raise ValueError("timeout reseau invalide")
        command = tuple(str(value) for value in args)
        if not command or not command[0]:
            raise ValueError("commande reseau vide")
        if secret_input is not None and input_text is not None:
            secret_input.clear()
            raise ValueError("une seule source stdin est autorisee")
        secret_value = secret_input.reveal() if secret_input is not None else None
        stdin_value = (
            secret_format.format(secret_value)
            if secret_value is not None
            else input_text
        )
        log = self._logger.debug if _routine_operation(operation) else self._logger.info
        log("Operation reseau %s/%s demarree", backend, operation)
        try:
            completed = subprocess.run(
                command,
                input=stdin_value,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
                shell=False,
                env={
                    "LANG": "C",
                    "LC_ALL": "C",
                    "NO_COLOR": "1",
                    "PATH": COMMAND_PATH,
                },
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

        stdout = _bounded_redacted(completed.stdout, secret_value, operation)
        stderr = _bounded_redacted(completed.stderr, secret_value, operation)
        if completed.returncode != 0:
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
                details={"returncode": completed.returncode},
            )
        log("Operation reseau %s/%s terminee", backend, operation)
        return CommandResult(stdout=stdout, stderr=stderr, returncode=0)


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


def _routine_operation(operation: str) -> bool:
    return operation in {
        "status",
        "profiles.list",
        "profile.details",
        "device.details",
        "wifi.current",
        "wifi.scan.interfaces",
        "wifi.scan.device_path",
        "wifi.scan.last_scan",
        "wifi.scan.results",
        "controller.status",
        "controller.rfkill_status",
        "devices.list",
        "device.info",
    }
