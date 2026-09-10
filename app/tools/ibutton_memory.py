"""DS1992/DS1993 page operations through the existing osyn-pico owner."""
from dataclasses import replace

from app.captures.analysis import analyze, decode_ibutton
from app.captures.models import ToolKind
from app.tools.models import ToolError
from app.tools.restore import Change, RestorePlan, fingerprint


class IButtonSession:
    def __init__(self, adapter, device, rom=None):
        self.adapter, self.device, self.rom = adapter, device, rom

    def request(self, command, payload=None):
        return self.adapter._request(self.device, ToolKind.IBUTTON, command, payload or {})

    def check_target(self, target, context):
        context.check_cancelled()
        if self.request("ibutton.read").get("rom") != target["rom"]:
            raise ToolError("TARGET_CHANGED", "iButton retiré ou remplacé.")

    def read(self, change, context):
        context.check_cancelled()
        result = self.request("ibutton.read_page", {"rom": self.rom, "page": change.address})
        if result.get("rom") != self.rom or result.get("page") != change.address or result.get("repeated_read_match") is not True:
            raise ToolError("IBUTTON_MEMORY", "Réponse mémoire incohérente.")
        value = result.get("data")
        import re
        if not isinstance(value, str) or not re.fullmatch(r"[0-9A-Fa-f]{64}", value):
            raise ToolError("IBUTTON_MEMORY", "Page mémoire invalide.")
        return value.upper()

    def write(self, change, context):
        context.check_cancelled()
        result = self.request("ibutton.write_page", {"rom": self.rom, "page": change.address,
                             "data": change.after, "confirmed": True})
        if result.get("written") is not True or result.get("verified") is not True:
            raise ToolError("VERIFY_FAILED", "Le Pico n’a pas confirmé la page écrite.")

    def read_capture(self, source, context, publish=None):
        family = decode_ibutton(source.raw["rom"])
        if not family["crc_valid"] or not family["memory_supported"]:
            raise ToolError("IBUTTON_FAMILY", "Cette famille ne dispose pas d’un pilote mémoire compatible.")
        self.rom = family["rom"]
        count = family["memory_size"] // 32
        pages = list(source.raw.get("pages", [None] * count))
        from app.tools.presence import TargetPresence, ReadPaused
        presence = TargetPresence(lambda: self.request("ibutton.read").get("rom"), self.rom, context,
                                  absent_codes=("IBUTTON_REMOVED", "IBUTTON_CHANGED"))
        def checkpoint():
            return analyze(replace(source, raw={"rom": self.rom, "pages": list(pages), "page_size": 32}))
        try:
            presence.confirm()
            for page in range(count):
                if pages[page] is not None:
                    continue
                context.progress(page, count, f"Lecture page {page + 1}/{count}")
                pages[page] = presence.perform(lambda: self.read(Change(page, "", ""), context))
                if publish:
                    publish(checkpoint())
        except ReadPaused:
            pass
        finally:
            if publish:
                publish(checkpoint())
        return checkpoint()

    def prepare(self, source, context):
        if source.kind is not ToolKind.IBUTTON or "pages" not in source.raw:
            raise ToolError("INCOMPATIBLE", "Un dump mémoire DS1992/DS1993 est nécessaire.")
        response = self.request("ibutton.read")
        if response.get("status") != "read":
            raise ToolError("NO_TARGET", "Présentez un iButton mémoire compatible.")
        family = decode_ibutton(response["rom"])
        if not family["crc_valid"] or family["family_code"] != source.raw["rom"][:2].upper():
            raise ToolError("INCOMPATIBLE", "La cible doit appartenir à la même famille mémoire.")
        self.rom = family["rom"]
        target = {"rom": self.rom, "protocol": family["family"], "device_id": self.device.identifier}
        changes, skipped, unchanged, checks = [], [], 0, []
        for page, value in enumerate(source.raw["pages"]):
            context.check_cancelled()
            if value is None:
                skipped.append({"address": page, "reason": "Page source non lue"})
                continue
            value = value.upper()
            before = self.read(Change(page, "", ""), context)
            if before == value:
                unchanged += 1
                checks.append(Change(page, before, before))
            else:
                changes.append(Change(page, before, value))
        self.check_target(target, context)
        return RestorePlan(source.identifier, fingerprint(source), source.title, "ibutton-memory", target,
                           tuple(changes), ("ROM, famille et numéro de série immuables",), tuple(skipped), unchanged, tuple(checks))
