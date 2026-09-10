"""Generic HF results from the installed d1057e7 historical client.

Only a positive decoder marker or an explicit completed no-tag marker is a
result. Unknown output, transport errors and timeouts must never trigger LF.
"""
import re

from app.tools.models import ToolError


def parse_hf(output):
    from app.tools.proxmark import parse_card
    families = (("ISO14443A", "ISO 14443-A"), ("iClass", "iCLASS / PicoPass"),
                ("ISO14443B", "ISO 14443-B"), ("ISO15693", "ISO 15693"))
    for marker, family in families:
        if re.search(r"Valid " + marker + r" Tag", output, re.I):
            if marker == "ISO14443A":
                try:
                    card = parse_card(output)
                except ToolError as error:
                    if error.code != "NO_CARD":
                        raise
                    card = {"technology": family, "block_count": None}
            else:
                card = {"technology": family, "block_count": None}
                uid = re.search(r"(?:UID|CSN|PUPI)\s*:\s*((?:[0-9a-f]{2}[ \t]*){4,10})", output, re.I)
                if uid:
                    card["uid"] = re.sub(r"\s", "", uid.group(1)).upper()
            ats = re.search(r"\bATS\s*:\s*((?:[0-9a-f]{2}[ \t]*){1,32})", output, re.I)
            if ats:
                card["ats"] = re.sub(r"\s", "", ats.group(1)).upper()
            card.update(frequency_hz=13560000, confidence="decoder_match", search="hf search")
            if card.get("block_count"):
                card["technology"] = "MIFARE Classic " + {20: "Mini", 64: "1K", 128: "2K", 256: "4K"}[card["block_count"]]
            return card
    if "no known/supported 13.56 mhz tags found" in output.casefold():
        raise ToolError("NO_CARD", "Aucune carte HF détectée")
    raise ToolError("HF_PROTOCOL", "La recherche HF n’a pas fourni de résultat complet.")
