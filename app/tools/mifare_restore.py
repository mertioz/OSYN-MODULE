"""Authenticated data-block restore. UID and sector trailers are preserved."""
import time

from app.captures.analysis import sector_blocks, validate_blocks
from app.captures.mifare import SECTORS, write_slots
from app.captures.models import ToolKind
from app.tools.models import ToolError
from app.tools.restore import Change, RestorePlan, fingerprint


class MifareSession:
    def __init__(self, client, device):
        self.client, self.device = client, device

    def check_target(self, target, context):
        detected = self.client.detect(self.device, context)
        if detected.get("uid") != target["uid"] or detected.get("block_count") != target["block_count"]:
            raise ToolError("TARGET_CHANGED", "Carte cible absente ou remplacée.")

    def read(self, change, context):
        slot, key = change.credential
        return self.client.read_block(self.device, context, change.address, slot, key)

    def write(self, change, context):
        slot, key = change.credential
        self.client.write_data_block(self.device, context, change.address, slot, key, change.after, confirmed=True)

    def prepare(self, source, keys, context, *, monotonic=time.monotonic):
        if source.kind is not ToolKind.RFID or "blocks" not in source.raw:
            raise ToolError("INCOMPATIBLE", "Un dump MIFARE Classic est nécessaire.")
        blocks = validate_blocks(source.raw["blocks"])
        detected = self.client.detect(self.device, context)
        if detected.get("block_count") != len(blocks):
            raise ToolError("INCOMPATIBLE", "La capacité de la cible diffère du dump.")
        target = {"uid": detected["uid"], "block_count": len(blocks), "protocol": "MIFARE Classic",
                  "device_id": self.device.identifier, "backend": "proxmark3-legacy"}
        deadline = monotonic() + 120
        changes, skipped, unchanged, checks = [], [], 0, []
        def check():
            context.check_cancelled()
            if monotonic() >= deadline:
                raise ToolError("PLAN_TIMEOUT", "Vérification trop longue ; réduisez le dictionnaire de la cible.")
        def read_target(block, slot, key):
            check()
            self.check_target(target, context)
            value = self.client.read_block(self.device, context, block, slot, key)
            self.check_target(target, context)
            return value
        for sector in range(SECTORS[len(blocks)]):
            check()
            indices = sector_blocks(sector)
            requested = [b for b in indices if b != 0 and b != indices.stop-1 and blocks[b] is not None]
            skipped.extend({"address": b, "reason": "Source non lue"} for b in indices if b != 0 and b != indices.stop-1 and blocks[b] is None)
            if not requested:
                continue
            self.check_target(target, context)
            context.progress(sector, SECTORS[len(blocks)], f"Cible · accès au secteur {sector + 1}")
            credentials = {}
            trailer = None
            for slot in ("a", "b"):
                for key in keys:
                    check()
                    value = read_target(indices.stop-1, slot, key)
                    if value is not None:
                        credentials[slot] = key
                        trailer = value
                        break
            for block in requested:
                check()
                allowed = write_slots(block, trailer) if trailer else ""
                credential = next(((slot, credentials[slot]) for slot in allowed if slot in credentials), None)
                if credential is None:
                    skipped.append({"address": block, "reason": "Droit d’écriture ou clé non confirmé"})
                    continue
                before = read_target(block, *credential)
                if before is None:
                    skipped.append({"address": block, "reason": "Relecture de la cible impossible"})
                elif before == blocks[block]:
                    unchanged += 1
                    checks.append(Change(block, before, before, credential))
                else:
                    changes.append(Change(block, before, blocks[block], credential))
        self.check_target(target, context)
        if not changes and not unchanged:
            raise ToolError("NOT_WRITABLE", "Aucun bloc de données accessible en écriture avec ce dictionnaire.")
        return RestorePlan(source.identifier, fingerprint(source), source.title, "mifare-data", target,
            tuple(changes), ("UID et bloc fabricant 0", "Clés A/B et paramètres d’accès des trailers"), tuple(skipped), unchanged, tuple(checks))
