"""Request a normal shutdown through the system's existing power service."""
import shutil
import subprocess
import sys


class PowerOffError(RuntimeError):
    pass


def request_power_off() -> None:
    client = shutil.which("busctl") if sys.platform == "linux" else None
    if client is None:
        raise PowerOffError("Le service d’arrêt est indisponible sur cet appareil.")
    try:
        result = subprocess.run(
            (client, "--system", "--timeout=5s", "--allow-interactive-authorization=no",
             "call", "org.freedesktop.login1", "/org/freedesktop/login1",
             "org.freedesktop.login1.Manager", "PowerOff", "b", "false"),
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
            encoding="utf-8", errors="replace", timeout=7, check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise PowerOffError("Le système n’a pas confirmé la demande d’arrêt.") from exc
    except OSError as exc:
        raise PowerOffError("Impossible de contacter le service d’arrêt.") from exc
    if result.returncode:
        reason = result.stderr.casefold()
        if any(word in reason for word in ("authentication", "access denied", "permission", "not authorized")):
            raise PowerOffError("Le compte OSYN n’a pas l’autorisation d’éteindre cet appareil.")
        raise PowerOffError("Le système a refusé l’arrêt. Vérifiez les opérations en cours.")
