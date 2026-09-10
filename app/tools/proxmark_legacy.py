"""Bounded 544-byte Proxmark protocol used by the observed 2016 appliance.

Wire layout/command IDs: Proxmark/proxmark3 commit d1057e7, include/usb_cmd.h
and include/mifare.h. Explicit data-block writes exclude UID and trailers.
No flash, simulation or generic raw command API.
"""
import re
import struct
import time
from dataclasses import replace

from app.errors import TransportError, TransportTimeoutError
from app.transports.serial import SerialTransport
from app.tools.models import ToolError
from app.captures.analysis import analyze, sector_blocks

HEADER = struct.Struct("<QQQQ")
PACKET_SIZE = 544


class LegacyProxmarkClient:
    def __init__(self, transport_factory=None, *, monotonic=time.monotonic, device_resolver=None):
        self.transport_factory = transport_factory or (lambda device: SerialTransport(device.endpoints["serial"][0], timeout=0.5))
        self.monotonic = monotonic
        self.device_resolver = device_resolver

    def _exchange(self, device, context, command, args=(0, 0, 0), data=b"", *, stop_field=False):
        if command not in {0x0107, 0x0385, 0x0620, 0x0622}:
            raise ToolError("UNSUPPORTED", "Commande historique non autorisée")
        if self.device_resolver is not None:
            current = self.device_resolver(device)
            if current is None or current.endpoints != device.endpoints:
                raise ToolError("DEVICE_DISCONNECTED", "Proxmark déconnecté ou port modifié")
        request = HEADER.pack(command, *args) + data.ljust(512, b"\0")
        transport = self.transport_factory(device)
        buffer = bytearray()
        debug = []
        deadline = self.monotonic() + 2.5
        packets = 0
        received = 0
        try:
            context.check_cancelled()
            transport.open()
            settle = getattr(transport, "settle_input", None)
            if settle:
                # Legacy FPGA_OFF blocks firmware for 200 ms and this device
                # emits a zero command notification. Quiesce it before probing.
                if command == 0x0107:
                    settle(context, quiet=0.25, maximum=0.8)
                else:
                    settle(context)
            else:
                reset = getattr(transport, "discard_input", None)
                if reset:
                    reset()
            if stop_field:
                if command != 0x0107:
                    raise ToolError("UNSUPPORTED", "L’arrêt du champ requiert une vérification de version.")
                if transport.write(HEADER.pack(0x0500, 0, 0, 0) + bytes(512)) != PACKET_SIZE:
                    raise ToolError("PROXMARK_IO", "Commande d’arrêt incomplète")
                time.sleep(0.25)
                if settle:
                    settle(context)
            if transport.write(request) != PACKET_SIZE:
                raise ToolError("PROXMARK_IO", "Requête Proxmark incomplète")
            while packets < 16 and self.monotonic() < deadline:
                context.check_cancelled()
                try:
                    chunk = transport.read(PACKET_SIZE - len(buffer))
                except TransportTimeoutError:
                    continue
                if not chunk:
                    continue
                buffer.extend(chunk)
                received += len(chunk)
                if len(buffer) < PACKET_SIZE:
                    continue
                if len(buffer) != PACKET_SIZE:
                    raise ToolError("PROXMARK_PROTOCOL", "Trame historique invalide")
                code, a, b, c = HEADER.unpack(buffer[:32])
                payload = bytes(buffer[32:])
                buffer.clear()
                packets += 1
                if code == 0x0100 and a <= 512:
                    if command == 0x0107:
                        debug.append(payload[:a].decode("ascii", "replace"))
                elif code == 0x00FF:
                    return (a, b, c), payload, "\n".join(debug)
                else:
                    raise ToolError("PROXMARK_PROTOCOL", "Réponse historique désynchronisée ou non prise en charge",
                                    details={"packet": packets, "received_bytes": received, "zero_header": code == 0})
            raise ToolError("PROXMARK_TIMEOUT", "Le Proxmark ne répond pas dans le délai prévu",
                            details={"operation": {0x0107: "version", 0x0385: "hf_select", 0x0620: "read_block", 0x0622: "write_block"}[command],
                                     "received_bytes": received, "packets": packets, "timeout_s": 2.5})
        except TransportError as exc:
            permission = "permission" in str(exc).casefold() or "errno 13" in str(exc).casefold()
            raise ToolError("PROXMARK_PERMISSION" if permission else "PROXMARK_IO",
                            "Le compte OSYN n’a pas accès au Proxmark" if permission else "Proxmark déconnecté ou port occupé",
                            details={"operation": "serial", "port": device.endpoints["serial"][0],
                                     "cause": str(exc)[:300], "received_bytes": received}) from exc
        finally:
            try:
                transport.close()
            except TransportError:
                pass

    def version(self, device, context):
        _args, _payload, text = self._exchange(device, context, 0x0107)
        if "Prox/RFID mark3" not in text or not re.search(r"(?im)^os:.*2016-", text):
            raise ToolError("PROXMARK_INCOMPATIBLE", "Firmware historique 2016 non confirmé")
        return "legacy-2016"

    def detect(self, device, context):
        args, payload, _debug = self._exchange(device, context, 0x0385, (1, 0, 0))
        if args[0] == 0:
            raise ToolError("NO_CARD", "Aucune carte HF lue · rapprochez-la de l’antenne")
        if args[0] not in {1, 2} or payload[10] not in {4, 7, 10}:
            raise ToolError("PROXMARK_PROTOCOL", "Réponse de sélection HF non prise en charge")
        uid = payload[:payload[10]].hex().upper()
        sak = payload[13]
        count = {0x09: 20, 0x08: 64, 0x18: 256}.get(sak)
        return {"uid": uid, "technology": "MIFARE Classic (probable)" if count else "ISO 14443-A",
                "sak": f"{sak:02X}", "atqa": payload[11:13][::-1].hex().upper(), "block_count": count}

    def read_block(self, device, context, block, slot, key):
        if type(block) is not int or not 0 <= block < 256 or slot not in {"a", "b"}:
            raise ToolError("INVALID_BLOCK", "Bloc ou type de clé invalide")
        if not isinstance(key, str) or not re.fullmatch(r"[0-9A-Fa-f]{12}", key):
            raise ToolError("INVALID_KEYS", "Clé MIFARE invalide")
        args, payload, _debug = self._exchange(device, context, 0x0620, (block, 0 if slot == "a" else 1, 0), bytes.fromhex(key))
        if args[0] not in {0, 1}:
            raise ToolError("PROXMARK_PROTOCOL", "Réponse de lecture historique invalide")
        return payload[:16].hex().upper() if args[0] == 1 else None

    def field_off(self, device):
        if self.device_resolver is not None:
            current = self.device_resolver(device)
            if current is None or current.endpoints != device.endpoints:
                return
        from types import SimpleNamespace
        # OFF itself has no ACK. A subsequent version response on the SAME
        # connection confirms firmware processing before closing USB. Closing
        # immediately after write could discard a partially queued USB frame.
        _args, _payload, text = self._exchange(device, SimpleNamespace(check_cancelled=lambda: None), 0x0107, stop_field=True)
        if "Prox/RFID mark3" not in text or not re.search(r"(?im)^os:.*2016-", text):
            raise ToolError("PROXMARK_CLEANUP", "Réponse attendue après l’arrêt du champ non confirmée")

    def write_data_block(self, device, context, block, slot, key, value, *, confirmed=False):
        from app.captures.mifare import block_sector
        if not confirmed:
            raise ToolError("CONFIRM_REQUIRED", "Plan d’écriture confirmé requis.")
        if type(block) is not int or not 1 <= block < 256 or block == sector_blocks(block_sector(block)).stop - 1:
            raise ToolError("PROTECTED_BLOCK", "UID, bloc fabricant et trailers ne sont pas écrits.")
        if slot not in {"a", "b"} or not isinstance(key, str) or not re.fullmatch(r"[0-9A-Fa-f]{12}", key):
            raise ToolError("INVALID_KEYS", "Authentification invalide.")
        if not isinstance(value, str) or not re.fullmatch(r"[0-9A-Fa-f]{32}", value):
            raise ToolError("INVALID_BLOCK", "Bloc de 16 octets requis.")
        # Official legacy WRITEBL places the data at offset 10, after the key
        # and four padding bytes. Detection/read paths never call this method.
        args, _payload, _debug = self._exchange(device, context, 0x0622,
            (block, 0 if slot == "a" else 1, 0), bytes.fromhex(key) + bytes(4) + bytes.fromhex(value))
        if args[0] != 1:
            raise ToolError("WRITE_FAILED", "Le Proxmark n’a pas acquitté l’écriture du bloc.")


def read_classic_legacy(client, device, capture, context, keys, *, on_partial=None, monotonic=time.monotonic):
    count = capture.decoded["block_count"]
    sectors = {20: 5, 64: 16, 128: 32, 256: 40}[count]
    deadline = monotonic() + 120
    blocks = list(capture.raw["blocks"])
    statuses = [{"sector": sector, "a": None, "b": None} for sector in range(sectors)]
    bounded = False
    credentials = dict(capture.decoded.get("credentials", {}))
    def partial():
        return analyze(replace(capture, raw={"uid": capture.raw["uid"], "blocks": blocks, "keys_redacted": True},
                               decoded={**capture.decoded, "keys": statuses, "bounded_stop": bounded, "credentials": credentials}))
    def check_uid():
        if client.detect(device, context)["uid"] != capture.decoded.get("uid"):
            raise ToolError("CARD_CHANGED", "La carte a changé · détectez-la à nouveau")
    check_uid()
    for sector in range(sectors):
        context.check_cancelled()
        if monotonic() >= deadline:
            bounded = True
            break
        indices = sector_blocks(sector)
        if all(blocks[index] is not None for index in indices):
            continue
        check_uid()
        known = {}
        pending = {}
        try:
            for slot in ("a", "b"):
                for index, key in enumerate(keys):
                    context.check_cancelled()
                    if monotonic() >= deadline:
                        bounded = True
                        break
                    context.progress(sector, sectors, f"Secteur {sector + 1}/{sectors} · clé {slot.upper()} · essai {index + 1}/{len(keys)}")
                    # Successful block read proves authentication as well; failure
                    # can also mean access conditions, so report it as unconfirmed.
                    value = client.read_block(device, context, indices.start, slot, key)
                    if value is not None:
                        known[slot] = key
                        credentials.setdefault(str(sector), {})[slot] = key
                        pending[indices.start] = value
                        statuses[sector][slot] = True
                        break
                if slot not in known and not bounded:
                    statuses[sector][slot] = False
            for block in indices:
                if block in pending or blocks[block] is not None:
                    continue
                for slot, key in known.items():
                    context.check_cancelled()
                    if monotonic() >= deadline:
                        bounded = True
                        break
                    value = client.read_block(device, context, block, slot, key)
                    if value is not None:
                        pending[block] = value
                        break
            check_uid()
            trailer = pending.get(indices.stop-1)
            if trailer is not None:
                from app.captures.mifare import access_bits
                if access_bits(trailer)["key_b_readable"]:
                    credentials.setdefault(str(sector), {})["b"] = trailer[20:32]
            for block, value in pending.items():
                blocks[block] = "0" * 12 + value[12:20] + "0" * 12 if block == indices.stop - 1 else value
            if on_partial:
                on_partial(partial())
        finally:
            known.clear()
    return partial()
