"""EM410x identifier copy to a positively read, unprotected T55x7 test target.

Data blocks first, configuration last. Page 1 traceability and password block
are preserved. Other families/configurations cannot use this write path.
"""
import re
from app.captures.models import ToolKind
from app.tools.models import ToolError
from app.tools.restore import Change, RestorePlan, fingerprint

EM_CONFIG = "00148040"  # RF/64, Manchester, last transmitted block 2.


def em410x_blocks(identifier):
    if not isinstance(identifier, str) or not re.fullmatch(r"[0-9A-Fa-f]{10}", identifier):
        raise ToolError("INCOMPATIBLE", "Un identifiant EM410x de 40 bits est requis.")
    rows = [[int(bit) for bit in f"{int(nibble,16):04b}"] for nibble in identifier]
    bits = [1]*9
    for row in rows:
        bits.extend([*row, sum(row)%2])
    bits.extend(sum(row[column] for row in rows)%2 for column in range(4))
    bits.append(0)
    data = f"{int(''.join(map(str,bits)),2):016X}"
    return (data[:8], data[8:])


def block_values(output):
    rows = re.findall(r"(?m)^\s*([0-7])\s*\|\s*([0-9A-Fa-f]{8})\s*\|", output)
    return [(int(number), value.upper()) for number, value in rows]


class T55Session:
    def __init__(self, client, device):
        self.client, self.device = client, device

    def inspect(self, context):
        output = self.client._run(self.device, ["lf t55xx detect", "lf t55xx read b 0",
                                    "lf t55xx read b 1 1", "lf t55xx read b 2 1"], context)
        configs = re.findall(r"Block0\s*:\s*0x([0-9A-Fa-f]{8})", output)
        rows = block_values(output)
        if output.count("Chip Type  : T55x7") != 1 or len(configs) != 1 or len(rows) != 3 or [n for n,_ in rows] != [0,1,2]:
            raise ToolError("T55_TARGET_UNVERIFIED", "Cible T55x7 non identifiée avec lecture mémoire et traçabilité fiables.")
        config = configs[0].upper()
        if rows[0][1] != config or int(config,16) & 0x10:
            raise ToolError("T55_PROTECTED", "Configuration incohérente ou protégée ; écriture indisponible.")
        trace = rows[1][1] + rows[2][1]
        if trace in {"0"*16, "F"*16}:
            raise ToolError("T55_TARGET_UNVERIFIED", "Traçabilité de la cible non confirmée.")
        return {"protocol": "T55x7", "trace": trace, "configuration": config, "device_id": self.device.identifier}

    def check_target(self, target, context):
        current = self.inspect(context)
        if current["trace"] != target["trace"]:
            raise ToolError("TARGET_CHANGED", "Le badge cible a changé.")
        # Configuration may change only at the final planned step.
        if current["configuration"] not in {target["configuration"], EM_CONFIG}:
            raise ToolError("TARGET_CHANGED", "La configuration cible a changé.")

    def read(self, change, context):
        output = self.client._run(self.device, ["lf t55xx detect", f"lf t55xx read b {change.address}"], context)
        rows = block_values(output)
        if len(rows) != 1 or rows[0][0] != change.address:
            raise ToolError("LF_READ", "Bloc LF non confirmé par relecture.")
        return rows[0][1]

    def write(self, change, context):
        if change.address not in {0,1,2} or (change.address == 0 and change.after != EM_CONFIG):
            raise ToolError("LF_WRITE_POLICY", "Seule la copie EM410x prévue est disponible.")
        self.client._run(self.device, ["lf t55xx detect", f"lf t55xx write b {change.address} d {change.after}"], context)

    def prepare(self, source, context):
        if source.kind is not ToolKind.LF or source.protocol != "EM410x":
            raise ToolError("INCOMPATIBLE", "La copie LF actuelle concerne EM410x vers une cible T55x7 compatible.")
        first = self.inspect(context)
        if first != self.inspect(context):
            raise ToolError("T55_TARGET_UNSTABLE", "Les lectures de la cible ne sont pas stables.")
        first["expected_identifier"] = source.raw["uid"].upper()
        data = em410x_blocks(source.raw["uid"])
        changes, unchanged, checks = [], 0, []
        for address, after in ((1,data[0]), (2,data[1]), (0,EM_CONFIG)):
            before = self.read(Change(address, "", ""), context)
            if before == after:
                unchanged += 1
                checks.append(Change(address, before, before))
            else:
                changes.append(Change(address, before, after))
        return RestorePlan(source.identifier, fingerprint(source), source.title, "lf-em410x-copy", first,
            tuple(changes), ("Traçabilité usine page 1", "Bloc mot de passe 7 et blocs 3 à 6", "Copie d’identifiant EM410x, pas un clone universel"), unchanged=unchanged, checks=tuple(checks))

    def capture_memory(self, context):
        from app.captures.models import Capture
        from app.captures.analysis import analyze
        target = self.inspect(context)
        if target != self.inspect(context):
            raise ToolError("T55_TARGET_UNSTABLE", "Les lectures de la cible diffèrent.")
        blocks = []
        for address in range(8):
            context.check_cancelled()
            context.progress(address, 8, f"Lecture T55x7 · bloc {address}/7")
            blocks.append(self.read(Change(address, "", ""), context))
        self.check_target(target, context)
        return analyze(Capture(ToolKind.LF,"T55x7",{"uid":target["trace"],"memory_blocks":blocks},
                               title="Mémoire T55x7",decoded={"identifier_type":"factory_trace","configuration":target["configuration"],"password_required":False},
                               hardware={"backend":"proxmark3-legacy-lf","band":"lf","device":self.device.name}))
