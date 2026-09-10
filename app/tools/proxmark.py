from __future__ import annotations

import re
import shutil
import tempfile
import time
import importlib.util
from dataclasses import replace
from pathlib import Path

from app.captures.analysis import analyze, sector_blocks
from app.captures.models import Capture, ToolKind
from app.devices.filesystems import DeviceCommandRunner, DeviceOperationError
from app.devices.models import DeviceCapability
from app.microcontrol.ownership import PicoTransportMode
from app.tools.keys import COMMON_KEYS, parse_keys
from app.tools.models import ToolError
from app.tools.proxmark_legacy import LegacyProxmarkClient

ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")


def clean_output(text: str) -> str:
    return ANSI.sub("", text)[-65536:]


def parse_card(output: str) -> dict:
    text = clean_output(output)
    uid = re.search(r"\bUID\s*:\s*((?:[0-9A-Fa-f]{2}[ \t]*){4,10})", text)
    if uid:
        uid_value = re.sub(r"\s", "", uid.group(1)).upper()
        if len(uid_value) not in {8, 14, 20}:
            raise ToolError("PARSE_ERROR", "Identifiant de carte invalide")
        sak = re.search(r"\bSAK\s*:\s*([0-9A-Fa-f]{2})\b", text)
        atqa = re.search(r"\bATQA\s*:\s*([0-9A-Fa-f]{2})\s*([0-9A-Fa-f]{2})", text)
        sak_value = int(sak.group(1), 16) if sak else None
        # SAK is indicative, not proof that a card is genuine or cloneable.
        blocks = {0x09: 20, 0x08: 64, 0x18: 256}.get(sak_value)
        return {"uid": uid_value, "technology": "MIFARE Classic (probable)" if blocks else "ISO 14443-A",
                "sak": f"{sak_value:02X}" if sak_value is not None else None,
                "atqa": "".join(atqa.groups()).upper() if atqa else None, "block_count": blocks}
    em = re.search(r"EM\s*410(?:0|x)\s+(?:ID\s*[:=]?\s*)?([0-9A-Fa-f]{10})\b", text, re.I)
    if em:
        return {"uid": em.group(1).upper(), "technology": "EM410x", "block_count": None}
    raise ToolError("NO_CARD", "Aucune carte reconnue · rapprochez-la de l’antenne")


def parse_key_table(output: str, sector_count: int) -> dict[int, tuple[str | None, str | None]]:
    found = {}
    for line in clean_output(output).splitlines():
        row = re.search(r"\b(\d{1,3})\s*\|\s*(\d{1,3})\s*\|\s*([0-9A-Fa-f]{12}|-{12})\s*\|\s*([01])\s*\|\s*([0-9A-Fa-f]{12}|-{12})\s*\|\s*([01])", line)
        if row:
            sector, trailer, a, a_ok, b, b_ok = row.groups()
            number = int(sector)
            if not 0 <= number < sector_count or int(trailer) != sector_blocks(number).stop - 1:
                raise ToolError("PARSE_ERROR", "Table des secteurs Proxmark incohérente")
            found[number] = (a.upper() if a_ok == "1" and a != "------------" else None,
                             b.upper() if b_ok == "1" and b != "------------" else None)
    if not found:
        raise ToolError("PARSE_ERROR", "Résultats d’authentification Proxmark non reconnus")
    return found


def parse_block(output: str, number: int) -> str | None:
    for line in clean_output(output).splitlines():
        row = re.search(r"\b(\d{1,3})\s*\|\s*((?:[0-9A-Fa-f]{2}\s+){15}[0-9A-Fa-f]{2})(?:\s*\||\s*$)", line)
        if row and int(row.group(1)) == number:
            return re.sub(r"\s", "", row.group(2)).upper()
    text = clean_output(output).casefold()
    if any(word in text for word in ("auth error", "authentication failed", "failed to read", "card select failed")):
        return None
    raise ToolError("PARSE_ERROR", "Réponse de lecture Proxmark non reconnue")


def client_path(configured: str | None = None) -> str | None:
    if configured:
        path = Path(configured).expanduser()
        return str(path) if path.is_file() else shutil.which(configured)
    system = shutil.which("proxmark3")
    if system:
        return system
    local = Path.home() / ".local/share/osyn-proxmark3/client/proxmark3"
    return str(local) if local.is_file() else None


class ProxmarkAdapter:
    """RRG client adapter. No generic command, shell, attack or write surface."""

    def __init__(self, devices, ownership, *, executable=None, runner=None, legacy=None, monotonic=time.monotonic):
        self.devices = devices
        self.ownership = ownership
        self.executable = client_path(executable)
        self.runner = runner or DeviceCommandRunner(timeout=20, max_output=65536)
        self.monotonic = monotonic
        self.legacy = legacy or LegacyProxmarkClient(device_resolver=lambda device: self.devices.get(device.identifier, require_connected=True))
        self._legacy_available = legacy is not None or importlib.util.find_spec("serial") is not None
        from app.tools.proxmark_lf import LegacyLFClient
        self.lf = LegacyLFClient(cleanup=self.legacy.field_off, device_resolver=lambda device: self.devices.get(device.identifier, require_connected=True))
        self._legacy_identity = None
        self._diagnostics = {}
        self._diagnostics_identity = None

    @staticmethod
    def _identity(device):
        return (device.identifier, tuple(device.endpoints.get("serial", ()))) if device else None

    def _candidate(self):
        return next((item for item in self.devices.list() if item.connected and item.endpoints.get("serial")
                     and (DeviceCapability.PROXMARK_CANDIDATE in item.capabilities or
                          "proxmark" in (item.name + " " + (item.manufacturer or "") + " " + (item.product or "")).casefold())), None)

    def status(self, _kind=ToolKind.RFID):
        device = self._candidate()
        if not device:
            self._legacy_identity = None
        is_lf = ToolKind(_kind) is ToolKind.LF
        historical = device is not None and self._identity(device) == self._legacy_identity
        diagnostics = self._diagnostics if self._identity(device) == self._diagnostics_identity else {}
        available = bool(device and (self.lf.executable if is_lf else self.executable or self._legacy_available))
        return {"available": available, "state": "CANDIDATE" if available else "UNAVAILABLE",
                "message": ("Présentez un badge à l’antenne LF" if is_lf else "Présentez une carte à l’antenne HF") if available else
                ("Client historique LF non installé" if is_lf else "Client Proxmark3 non installé") if device else "Branchez le Proxmark3 en USB au Raspberry Pi",
                "can_transmit": False, "can_restore": bool(available and self._legacy_available), "device_id": device.identifier if device else None,
                "lf_available": bool(device and diagnostics.get("lf_supported") is True),
                "diagnostics": {"client": "Protocole historique 2016 vérifié" if historical else self.executable or "Protocole historique disponible",
                                "connection": "USB du Pi · séparé du Pico", **diagnostics}}

    def _require(self):
        device = self._candidate()
        if device is None:
            raise ToolError("PROXMARK_UNAVAILABLE", self.status()["message"])
        if not (self.executable or self._legacy_available):
            raise ToolError("PROXMARK_CLIENT_MISSING", "Client Proxmark compatible introuvable")
        return device

    def _command(self, device, command, context):
        # Only internal, constant commands and strictly validated hex/integers
        # reach this method. Send key-bearing commands over stdin, never argv.
        current = self.devices.get(device.identifier, require_connected=True)
        if current is None or current.endpoints != device.endpoints:
            raise ToolError("DEVICE_DISCONNECTED", "Proxmark déconnecté ou port modifié")
        context.check_cancelled()
        try:
            with tempfile.TemporaryDirectory(prefix="osyn-pm3-") as directory:
                result = self.runner.run((self.executable, "-p", current.endpoints["serial"][0], "--incognito", "-f"),
                                         context, input_text=command + "\nquit\n", cwd=directory, check=False)
        except DeviceOperationError as error:
            code, message = {"TOOL_UNAVAILABLE": ("PROXMARK_CLIENT_MISSING", "Client Proxmark introuvable"),
                             "COMMAND_TIMEOUT": ("PROXMARK_TIMEOUT", "Le Proxmark ne répond pas dans le délai prévu")}.get(
                                 error.code, ("PROXMARK_IO", "Impossible d’ouvrir le client Proxmark"))
            raise ToolError(code, message, details={"client": self.executable, "cause_code": error.code}) from error
        context.check_cancelled()
        text = clean_output(result.stdout + "\n" + result.stderr)
        details = {"client": self.executable, "returncode": result.returncode, "incognito": True}
        if "permission denied" in text.casefold():
            raise ToolError("PROXMARK_PERMISSION", "Le compte OSYN n’a pas accès au Proxmark", details=details)
        if any(word in text.casefold() for word in ("offline", "unknown command", "invalid command", "firmware mismatch", "client/firmware mismatch", "cannot open", "not found on serial", "cannot communicate")):
            raise ToolError("PROXMARK_INCOMPATIBLE", "Client et firmware Proxmark incompatibles ou connexion interrompue", details=details)
        if result.returncode:
            raise ToolError("PROXMARK_FAILED", "La commande Proxmark a échoué", details=details)
        return text

    def _probe(self, device, context):
        self._diagnostics_identity = self._identity(device)
        failures = {}
        if self._legacy_available:
            try:
                firmware = self.legacy.version(device, context)
                self._legacy_identity = self._identity(device)
                result = {"backend": "proxmark3-legacy", "firmware": firmware,
                          "runtime_client": "OSYN / protocole historique", "hf_supported": True, "lf_supported": bool(self.lf.executable)}
                self._diagnostics = result
                return result
            except ToolError as error:
                self._legacy_identity = None
                failures["historical"] = error.to_dict()
                if error.code in {"PROXMARK_PERMISSION", "PROXMARK_IO", "DEVICE_DISCONNECTED"} or not self.executable:
                    self._diagnostics = {"last_error": error.to_dict()}
                    raise
        if not self.executable:
            raise ToolError("PROXMARK_CLIENT_MISSING", "Client Proxmark compatible introuvable", details=failures)
        try:
            version = self._command(device, "hw version", context)
            match = re.search(r"(?im)^.*(?:ARM|OS)\s*:\s*(.*(?:Iceman|RRG).*)", version)
            if not match:
                raise ToolError("PROXMARK_INCOMPATIBLE", "Firmware RRG/Iceman compatible non confirmé")
            result = {"backend": "proxmark3-rrg", "firmware": match.group(1)[:180],
                      "runtime_client": self.executable, "hf_supported": True, "lf_supported": True}
            self._diagnostics = result
            return result
        except ToolError as error:
            failures["external"] = error.to_dict()
            self._diagnostics = {"last_error": failures}
            raise ToolError(error.code, str(error), details=failures) from error

    def probe(self, context):
        device = self._require()
        with self.ownership.reserve(device.identifier, context.job_id, PicoTransportMode.CONTROLLER):
            return self._probe(device, context)

    def probe_lf(self, context):
        device = self._require()
        with self.ownership.reserve(device.identifier, context.job_id, PicoTransportMode.CONTROLLER):
            self.legacy.version(device, context)
            return self.lf.probe(device, context)

    def read_lf_memory(self, context):
        from app.tools.lf_restore import T55Session
        from app.tools.restore import DeadlineContext
        context = DeadlineContext(context, 120)
        device = self._require()
        with self.ownership.reserve(device.identifier, context.job_id, PicoTransportMode.CONTROLLER):
            self.legacy.version(device, context)
            return T55Session(self.lf, device).capture_memory(context)

    def prepare_restore(self, source, context, keys):
        from app.tools.mifare_restore import MifareSession
        from app.tools.lf_restore import T55Session
        from app.tools.restore import DeadlineContext
        context = DeadlineContext(context, 120)
        device = self._require()
        with self.ownership.reserve(device.identifier, context.job_id, PicoTransportMode.CONTROLLER):
            self.legacy.version(device, context)
            if source.kind is ToolKind.LF:
                return T55Session(self.lf, device).prepare(source, context)
            return MifareSession(self.legacy, device).prepare(source, keys, context)

    def execute_restore(self, plan, context, *, confirmed=False, publish=None):
        from app.tools.mifare_restore import MifareSession
        from app.tools.lf_restore import T55Session
        from app.tools.restore import execute_plan
        device = self._require()
        if plan.target.get("device_id") != device.identifier:
            raise ToolError("TARGET_CHANGED", "Le lecteur a changé depuis le plan.")
        with self.ownership.reserve(device.identifier, context.job_id, PicoTransportMode.CONTROLLER):
            self.legacy.version(device, context)
            session = T55Session(self.lf, device, plan.kind) if plan.kind in {"lf-em410x-copy", "lf-t55-data"} else MifareSession(self.legacy, device)
            if plan.kind != "lf-em410x-copy":
                return execute_plan(plan, session, context, confirmed=confirmed, publish=publish)
            result = {}
            try:
                execute_plan(plan, session, context, confirmed=confirmed, publish=result.update)
                if result.get("state") == "VERIFIED":
                    if self.lf.detect(device, context)["uid"] != plan.target["expected_identifier"]:
                        raise ToolError("VERIFY_FAILED", "Le badge ne restitue pas l’identifiant EM410x prévu.")
                    result["protocol_verified"] = True
                return result
            except Exception:
                result["state"] = "PARTIAL" if result.get("verified") else "FAILED"
                raise
            finally:
                if publish:
                    publish(result)

    def capture(self, kind, context, *, band="hf"):
        if ToolKind(kind) not in {ToolKind.RFID, ToolKind.LF}:
            raise ToolError("INVALID_TOOL", "Cet adaptateur est réservé aux cartes RFID")
        if ToolKind(kind) is ToolKind.LF:
            band = "lf"
        if band not in {"hf", "lf", "auto", "hf_search"}:
            raise ToolError("INVALID_BAND", "Choisissez HF/NFC ou LF 125 kHz")
        device = self._require()
        with self.ownership.reserve(device.identifier, context.job_id, PicoTransportMode.CONTROLLER):
            context.progress(1, 3, "Vérification du Proxmark3…")
            historical = self._probe(device, context)["backend"] == "proxmark3-legacy"
            context.progress(2, 3, "Lecture de la carte…")
            if band in {"auto", "hf_search"}:
                from app.tools.rfid_search import parse_hf
                context.progress(1, 2, "Recherche de carte HF…")
                try:
                    card = self.lf.detect_hf(device, context) if historical else parse_hf(self._command(device, "hf search", context))
                    band = "hf"
                except ToolError as error:
                    if error.code != "NO_CARD" or band != "auto":
                        raise
                    context.check_cancelled()
                    context.progress(2, 2, "Recherche de badge LF…")
                    from app.tools.proxmark_lf import parse_lf
                    card = self.lf.detect(device, context) if historical else parse_lf(self._command(device, "lf search", context))
                    band = "lf"
            elif historical:
                card = self.lf.detect(device, context) if band == "lf" else self.legacy.detect(device, context)
            else:
                card = parse_card(self._command(device, "hf 14a reader" if band == "hf" else "lf em 410x reader", context))
        raw = {"uid": card["uid"]} if card.get("uid") else {"detected": True}
        if card["block_count"]:
            raw["blocks"] = [None] * card["block_count"]
        protocol = "MIFARE Classic" if card["block_count"] else card["technology"]
        if band == "hf":
            card.setdefault("frequency_hz", 13560000)
        elif card["technology"] in {"EM410x", "HID Prox", "Indala"}:
            card.setdefault("frequency_hz", 125000)
        if card.get("frequency_hz"):
            card.setdefault("frequency_basis", "nominal")
        return analyze(Capture(ToolKind.LF if band == "lf" else ToolKind.RFID, protocol, raw, title=card["technology"], decoded=card,
                               hardware={"backend": "proxmark3-legacy" if historical else "proxmark3-rrg", "device": device.name, "band": band}))

    def read_classic(self, capture, context, keys=COMMON_KEYS, *, on_partial=None):
        if capture.kind is not ToolKind.RFID or capture.protocol != "MIFARE Classic" or capture.hardware.get("backend") not in {"proxmark3-rrg", "proxmark3-legacy"}:
            raise ToolError("UNSUPPORTED", "Détectez d’abord une carte MIFARE Classic avec ce Proxmark")
        keys = parse_keys("\n".join(keys))
        count = capture.decoded.get("block_count")
        if type(count) is not int or count not in {20, 64, 128, 256}:
            raise ToolError("INVALID_CARD", "Taille de carte non prise en charge")
        if len(capture.raw.get("blocks", ())) != count:
            raise ToolError("INVALID_CARD", "Taille du dump incohérente avec la carte détectée")
        sectors = {20: 5, 64: 16, 128: 32, 256: 40}[count]
        size_option = {20: "--mini", 64: "--1k", 128: "--2k", 256: "--4k"}[count]
        device = self._require()
        if capture.hardware.get("backend") == "proxmark3-legacy":
            from app.tools.proxmark_legacy import read_classic_legacy
            with self.ownership.reserve(device.identifier, context.job_id, PicoTransportMode.CONTROLLER):
                # Revalidate the actual device even when reopening an imported capture.
                self.legacy.version(device, context)
                return read_classic_legacy(self.legacy, device, capture, context, keys, on_partial=on_partial)
        deadline = self.monotonic() + 120
        known = {}
        blocks = list(capture.raw.get("blocks", [None] * count))
        bounded = False
        def partial():
            statuses = [{"sector": sector, "a": bool(known[sector][0]) if sector in known else None,
                         "b": bool(known[sector][1]) if sector in known else None} for sector in range(sectors)]
            return analyze(replace(capture, raw={"uid": capture.raw["uid"], "blocks": blocks, "keys_redacted": True},
                                   decoded={**capture.decoded, "keys": statuses, "bounded_stop": bounded,
                                            "credentials": {str(sector): {slot: key for slot,key in zip(("a","b"),pair) if key is not None} for sector,pair in known.items()}}))
        def check_uid():
            if parse_card(self._command(device, "hf 14a reader", context))["uid"] != capture.decoded.get("uid"):
                raise ToolError("CARD_CHANGED", "La carte a changé · détectez-la à nouveau")
        try:
            with self.ownership.reserve(device.identifier, context.job_id, PicoTransportMode.CONTROLLER):
                check_uid()
                for index, key in enumerate(keys):
                    context.check_cancelled()
                    if self.monotonic() >= deadline:
                        bounded = True
                        break
                    context.progress(index, len(keys) + sectors, f"Clé {index + 1}/{len(keys)} · test borné")
                    table = parse_key_table(self._command(device, f"hf mf chk {size_option} -k {key}", context), sectors)
                    for sector, pair in table.items():
                        previous = known.get(sector, (None, None))
                        known[sector] = (previous[0] or pair[0], previous[1] or pair[1])
                    if on_partial:
                        on_partial(partial())
                    if len(known) == sectors and all(a and b for a, b in known.values()):
                        break
                for sector in range(sectors):
                    context.check_cancelled()
                    if self.monotonic() >= deadline:
                        bounded = True
                        break
                    pair = known.get(sector, (None, None))
                    if not any(pair):
                        continue
                    check_uid()
                    context.progress(len(keys) + sector, len(keys) + sectors, f"Lecture secteur {sector + 1}/{sectors}")
                    for block in sector_blocks(sector):
                        if blocks[block] is not None:
                            continue
                        if self.monotonic() >= deadline:
                            bounded = True
                            break
                        for slot, key in zip(("a", "b"), pair):
                            if key is None:
                                continue
                            value = parse_block(self._command(device, f"hf mf rdbl --blk {block} -{slot} -k {key}", context), block)
                            if value is not None:
                                # Do not persist authentication material from trailers.
                                blocks[block] = "0" * 12 + value[12:20] + "0" * 12 if block == sector_blocks(sector).stop - 1 else value
                                break
                    check_uid()
                    if on_partial:
                        on_partial(partial())
            return partial()
        finally:
            known.clear()  # Dictionaries/keys never appear in runtime persistence.
