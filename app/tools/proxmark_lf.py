"""Legacy Proxmark LF demodulators, using the validated d1057e7 client.

Only fixed command templates; private temporary cwd contains the client's log.
No shell, flasher, simulator, keyspace search, or commands from imported data.
"""
from pathlib import Path
import re
import tempfile

from app.devices.filesystems import DeviceCommandRunner, DeviceOperationError
from app.tools.models import ToolError


def parse_lf(output):
    candidates = (
        ("EM410x", r"EM TAG ID\s*:\s*([0-9a-fA-F]{10})\b", "Valid EM410x ID Found"),
        ("HID Prox", r"HID Prox TAG ID:\s*([0-9a-fA-F]{1,24})\b", "Valid HID Prox ID Found"),
        ("Indala", r"Indala UID=[^\n]*\(([0-9a-fA-F]{1,56})\)", "Valid Indala ID Found"),
    )
    for protocol, pattern, proof in candidates:
        match = re.search(pattern, output)
        if match and proof in output:
            result = {"uid": match.group(1).upper(), "technology": protocol, "block_count": None,
                    "confidence": "decoder_match", "frequency_hz": 125000,
                    "memory_read": False}
            if protocol == "HID Prox":
                fields = re.search(r"Format Len:\s*(\d+)bit\s*-\s*FC:\s*(\d+)\s*-\s*Card:\s*(\d+)", output)
                if fields:
                    result.update(zip(("format_bits", "facility_code", "card_number"), map(int, fields.groups())))
            return result
    if "No Known Tags Found!" in output or "No Data Found!" in output:
        raise ToolError("NO_CARD", "Aucun badge LF reconnu · placez-le sur l’antenne LF.")
    other = re.search(r"Valid ([A-Za-z0-9 /_-]{1,50}) ID Found", output)
    if other:
        return {"technology": other.group(1).strip(), "block_count": None,
                "confidence": "decoder_match", "memory_read": False,
                "decode_state": "Famille détectée · identifiant non interprété"}
    raise ToolError("LF_PROTOCOL", "La recherche LF n’a pas fourni de résultat complet.")


def legacy_lf_path():
    diagnostic = Path.home()/".local/share/osyn-proxmark3-observer/client/proxmark3"
    if diagnostic.is_file():
        return str(diagnostic)
    path = Path.home()/".local/share/osyn-proxmark3-legacy/client/proxmark3"
    return str(path) if path.is_file() else None


class LegacyLFClient:
    def __init__(self, executable=None, runner=None, cleanup=None, device_resolver=None):
        self.executable = executable or legacy_lf_path()
        self.runner = runner or DeviceCommandRunner(timeout=20, max_output=65536)
        self.cleanup = cleanup
        self.device_resolver = device_resolver

    def _run(self, device, commands, context):
        band = "HF" if commands == ["hf search"] else "LF"
        if self.device_resolver is not None:
            current = self.device_resolver(device)
            if current is None or current.endpoints != device.endpoints:
                raise ToolError("DEVICE_DISCONNECTED", "Le port Proxmark a changé.")
        if not self.executable:
            raise ToolError("LF_CLIENT_MISSING", "Client historique LF non installé.")
        allowed = (r"hf search", r"lf search", r"lf t55xx detect(?: p [0-9A-F]{8})?",
                   r"lf t55xx read b [0-7](?: p [0-9A-F]{8})?(?: 1)?",
                   r"lf t55xx write b [0-6] d [0-9A-F]{8}")
        if not commands or len(commands) > 14 or any(not any(re.fullmatch(pattern, c) for pattern in allowed) for c in commands):
            raise ToolError("LF_COMMAND", "Commande LF non autorisée.")
        primary = None
        try:
            with tempfile.TemporaryDirectory(prefix="osyn-lf-") as directory:
                path = Path(directory)/"commands.txt"
                path.write_text("\n".join([*commands, "hw fpgaoff", "quit"]) + "\n", encoding="ascii")
                result = self.runner.run((self.executable, device.endpoints["serial"][0], str(path)), context,
                                         cwd=directory, check=False)
            output = result.stdout + "\n" + result.stderr
            lower = output.casefold()
            if result.returncode or any(word in lower for word in ("unknown command", "offline", "timeout", "timed out", "cannot open", "permission denied", "usb communication error", "failed to communicate")):
                raise ToolError(band + "_RUNTIME", "Le client " + band + " n’a pas terminé correctement.", details={"returncode": result.returncode})
            return output
        except DeviceOperationError as error:
            primary = ToolError(band + ("_TIMEOUT" if error.code == "COMMAND_TIMEOUT" else "_RUNTIME"),
                                "Communication " + band + " interrompue ou délai dépassé.", details={"cause_code": error.code})
            raise primary from error
        except BaseException as error:
            primary = error
            raise
        finally:
            if self.cleanup:
                try:
                    self.cleanup(device)
                except Exception as error:
                    if isinstance(primary, ToolError):
                        primary.details["cleanup_error"] = getattr(error, "code", type(error).__name__)
                    else:
                        raise ToolError(band + "_CLEANUP", "Arrêt du champ " + band + " non confirmé.",
                                        details={"cause_code": getattr(error, "code", type(error).__name__),
                                                 "original_error": type(primary).__name__ if primary else None}) from error

    def detect(self, device, context):
        return parse_lf(self._run(device, ["lf search"], context))

    def detect_hf(self, device, context):
        from app.tools.rfid_search import parse_hf
        output = self._run(device, ["hf search"], context)
        if "OSYN_HF_SEARCH_OK" not in output:
            raise ToolError("HF_DIAGNOSTIC_CLIENT", "Installez le client historique avec diagnostic HF pour activer le scan automatique.")
        return parse_hf(output)

    def probe(self, device, context):
        try:
            self.detect(device, context)
            state = "target_detected"
        except ToolError as error:
            if error.code not in {"NO_CARD", "LF_UNSUPPORTED"}:
                raise
            state = "no_tag" if error.code == "NO_CARD" else "unsupported_family"
        return {"communication_verified": True, "state": state, "backend": "proxmark3-legacy-lf"}
