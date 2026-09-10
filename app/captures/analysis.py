from __future__ import annotations

import re
from dataclasses import replace

from app.captures.models import Capture, ToolKind


def validate_pulses(value: object, *, max_duration_us: int = 200_000) -> list[int]:
    if not isinstance(value, (list, tuple)) or not 3 <= len(value) <= 1024:
        raise ValueError("entre 3 et 1024 durées sont nécessaires")
    if any(type(item) is not int or not 50 <= item <= 30_000 for item in value):
        raise ValueError("durée d'impulsion hors limites (50–30 000 µs)")
    if sum(value) > max_duration_us:
        raise ValueError("signal trop long")
    return list(value)


def crc8(data: bytes) -> int:
    crc = 0
    for value in data:
        for _ in range(8):
            mix = (crc ^ value) & 1
            crc >>= 1
            if mix:
                crc ^= 0x8C
            value >>= 1
    return crc


def decode_ibutton(rom: object) -> dict:
    if not isinstance(rom, str) or not re.fullmatch(r"[0-9a-fA-F]{16}", rom):
        raise ValueError("ROM 1-Wire attendue sur 8 octets")
    data = bytes.fromhex(rom)
    family = {1: "DS1990A / identifiant", 2: "DS1991", 4: "DS1994", 6: "DS1993",
              8: "DS1992", 9: "DS1982", 0x14: "DS1971", 0x23: "DS1973"}.get(data[0], "Famille inconnue")
    return {"rom": rom.upper(), "family_code": f"{data[0]:02X}", "family": family,
            "crc_valid": crc8(data) == 0, "memory_read": False,
            "memory_size": {6: 512, 8: 128}.get(data[0]),
            "memory_supported": data[0] in {6, 8}, "rom_writable": False}


def decode_nec(pulses: list[int]) -> dict:
    def near(value, target):
        return abs(value - target) <= target * 0.30
    if len(pulses) == 3 and all(near(value, target) for value, target in zip(pulses, (9000, 2250, 560))):
        return {"protocol": "NEC repeat", "repeat": True}
    if len(pulses) < 67 or not near(pulses[0], 9000) or not near(pulses[1], 4500):
        return {}
    bits = []
    for mark, space in zip(pulses[2:66:2], pulses[3:66:2]):
        if not near(mark, 560):
            return {}
        if near(space, 560):
            bits.append(0)
        elif near(space, 1690):
            bits.append(1)
        else:
            return {}
    if not near(pulses[66], 560):
        return {}
    octets = [sum(bits[start + index] << index for index in range(8)) for start in (0, 8, 16, 24)]
    if octets[2] ^ octets[3] != 255:
        return {}
    extended = octets[0] ^ octets[1] != 255
    address = octets[0] | octets[1] << 8 if extended else octets[0]
    return {"protocol": "NEC extended" if extended else "NEC", "address": f"0x{address:04X}" if extended else f"0x{address:02X}",
            "command": f"0x{octets[2]:02X}", "integrity": "Octet commande et inverse cohérents"}


def sector_blocks(sector: int) -> range:
    if type(sector) is not int or not 0 <= sector < 40:
        raise ValueError("secteur MIFARE invalide")
    return range(sector * 4, sector * 4 + 4) if sector < 32 else range(128 + (sector - 32) * 16, 144 + (sector - 32) * 16)


def validate_blocks(value: object) -> list[str | None]:
    if not isinstance(value, list) or len(value) not in {20, 64, 128, 256}:
        raise ValueError("taille de dump MIFARE Classic invalide")
    if any(item is not None and (not isinstance(item, str) or not re.fullmatch(r"[0-9A-Fa-f]{32}", item)) for item in value):
        raise ValueError("bloc MIFARE invalide : 16 octets ou non lu")
    return [item.upper() if item is not None else None for item in value]


def analyze(capture: Capture) -> Capture:
    if capture.kind is ToolKind.SUBGHZ and capture.raw.get("activity") is True:
        return replace(capture, analysis={"summary": f"Activité RF · {capture.raw['rssi_peak_dbm']:g} dBm · {capture.raw['duration_ms']} ms",
                                        "state": "OBSERVED", "confidence": "RSSI · protocole inconnu"})
    result: dict = {}
    decoded = dict(capture.decoded)
    protocol = capture.protocol
    if capture.kind is ToolKind.IBUTTON:
        decoded.update(decode_ibutton(capture.raw.get("rom")))
        result = {"summary": "Identifiant valide" if decoded["crc_valid"] else "Identifiant corrompu · CRC invalide",
                  "memory": "La lecture ROM ne lit pas la mémoire du composant.",
                  "write": "Aucun pilote d’écriture de token compatible n’est intégré."}
        if decoded["memory_supported"]:
            result["write"] = "Lire la mémoire avant de préparer une restauration compatible ; le ROM est conservé."
        if "pages" in capture.raw:
            count = sum(page is not None for page in capture.raw["pages"])
            decoded["memory_read"] = count > 0
            result.update(summary=f"{count}/{len(capture.raw['pages'])} pages lues", readable_pages=count,
                          total_pages=len(capture.raw["pages"]), write="Restauration mémoire sur DS1992/DS1993 compatible ; ROM immuable.")
        elif decoded["family_code"] == "01":
            result.update(memory="Famille identifiant seul : aucun secteur ni dictionnaire.",
                          write="La ROM DS1990A est immuable ; aucun clone inscriptible identifié.")
    elif capture.kind in {ToolKind.INFRARED, ToolKind.SUBGHZ}:
        pulses = validate_pulses(capture.raw.get("pulses_us"))
        result = {"pulse_count": len(pulses), "duration_us": sum(pulses),
                  "shortest_us": min(pulses), "longest_us": max(pulses),
                  "summary": "Signal brut · protocole non reconnu"}
        if capture.kind is ToolKind.INFRARED:
            nec = decode_nec(pulses)
            if nec:
                decoded.update(nec)
                protocol = nec["protocol"]
                result["summary"] = "Répétition NEC" if nec.get("repeat") else f"{protocol} · adresse {nec['address']} · commande {nec['command']}"
        else:
            result["summary"] = "Impulsions OOK · protocole non identifié"
            result["frequency_hz"] = capture.raw.get("frequency_hz")
            result["modulation"] = "OOK"
            from app.captures.semantics import radio_classification
            result["classification"] = radio_classification(capture)
            if result["classification"] == "FIXED_CODE":
                from app.captures.radio import decode_fixed
                decoded.update(decode_fixed(pulses))
                protocol = decoded["protocol"]
                result["summary"] = "Format PT2262 compatible · code fixe probable · trames répétées"
    elif capture.kind is ToolKind.RFID:
        if "blocks" in capture.raw:
            blocks = validate_blocks(capture.raw["blocks"])
            readable = sum(value is not None for value in blocks)
            result = {"readable_blocks": readable, "total_blocks": len(blocks),
                      "summary": f"{readable}/{len(blocks)} blocs lus", "complete": capture.state.value == "COMPLETE", "data_complete": readable == len(blocks)}
            from app.captures.mifare import SECTORS, access_bits
            sectors = SECTORS[len(blocks)]
            complete_sectors = sum(all(blocks[b] is not None for b in sector_blocks(s)) for s in range(sectors))
            result.update(sectors=sectors, readable_sectors=complete_sectors, locked_or_partial_sectors=sectors-complete_sectors,
                          summary=f"{sectors} secteurs · {complete_sectors} lisibles · {sectors-complete_sectors} verrouillés ou incomplets",
                          access=[{"sector": s, **access_bits(blocks[sector_blocks(s).stop-1])} for s in range(sectors) if blocks[sector_blocks(s).stop-1] is not None])
        else:
            result = {"summary": "Identifiant lu · mémoire non lue"}
    elif capture.kind is ToolKind.LF:
        result = {"summary": f"{protocol} · identifiant lu" if capture.raw.get("uid") else f"{protocol} · famille détectée", "memory": "Un identifiant LF ne constitue pas un dump mémoire.",
                  "authentication": "Aucun dictionnaire applicable à un identifiant seul."}
        if "memory_blocks" in capture.raw:
            result.update(readable_blocks=sum(b is not None for b in capture.raw["memory_blocks"]),
                          total_blocks=8, memory="Blocs T55xx, distincts des secteurs MIFARE.")
    result["state"] = capture.state.value
    return replace(capture, protocol=protocol, decoded=decoded, analysis=result)


def compare(left: Capture, right: Capture) -> dict:
    if left.kind != right.kind:
        raise ValueError("choisissez deux captures du même outil")
    if left.kind is ToolKind.RFID and ("blocks" in left.raw) != ("blocks" in right.raw):
        raise ValueError("un dump mémoire ne se compare pas à un simple identifiant")
    if left.kind is ToolKind.LF and left.protocol != right.protocol:
        raise ValueError("les captures LF appartiennent à des protocoles différents")
    result = {"same_protocol": left.protocol == right.protocol, "same_raw": left.raw == right.raw,
              "left": left.title, "right": right.title}
    if left.kind is ToolKind.RFID and "blocks" in left.raw and "blocks" in right.raw:
        first, second = validate_blocks(left.raw["blocks"]), validate_blocks(right.raw["blocks"])
        result["compatible_memory"] = len(first) == len(second)
        result["different_blocks"] = [i for i in range(max(len(first), len(second)))
                                      if i >= len(first) or i >= len(second) or first[i] != second[i]]
        result["unreadable_left"] = [i for i, block in enumerate(first) if block is None]
        result["unreadable_right"] = [i for i, block in enumerate(second) if block is None]
    elif left.kind is ToolKind.IBUTTON:
        result["same_identifier"] = left.raw.get("rom") == right.raw.get("rom")
        if left.raw["rom"][:2] != right.raw["rom"][:2]:
            result["compatible_memory"] = False
        if "pages" in left.raw and "pages" in right.raw:
            result["different_pages"] = [i for i in range(max(len(left.raw["pages"]), len(right.raw["pages"])))
                                         if i >= len(left.raw["pages"]) or i >= len(right.raw["pages"]) or left.raw["pages"][i] != right.raw["pages"][i]]
    else:
        result["different_fields"] = [key for key in sorted(set(left.raw) | set(right.raw)) if left.raw.get(key) != right.raw.get(key)]
    return result
