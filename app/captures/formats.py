"""MCT-compatible complete Classic dumps; partial reads use OSYN JSON."""
from app.captures.analysis import analyze, validate_blocks
from app.captures.models import Capture, ToolKind, MAX_CAPTURE_BYTES


def import_mifare(data: bytes, extension: str, title: str = "Dump MIFARE") -> Capture:
    if len(data) > MAX_CAPTURE_BYTES:
        raise ValueError("dump trop volumineux")
    if extension == ".bin":
        if len(data) not in {320, 1024, 2048, 4096}:
            raise ValueError("taille de dump binaire invalide")
        blocks = [data[i:i + 16].hex().upper() for i in range(0, len(data), 16)]
    else:
        blocks = [line.strip() for line in data.decode("ascii").splitlines() if line.strip() and not line.startswith("+Sector:")]
    blocks = validate_blocks(blocks)
    return analyze(Capture(ToolKind.RFID, "MIFARE Classic", {"blocks": blocks}, title=title[:100],
                           decoded={"uid": "Non vérifié · dump importé", "keys": [], "imported": True},
                           hardware={"source": "import"}))


def export_mifare(capture: Capture, extension: str) -> bytes:
    if capture.kind is not ToolKind.RFID or "blocks" not in capture.raw:
        raise ValueError("ce format nécessite un dump MIFARE Classic")
    blocks = validate_blocks(capture.raw["blocks"])
    if any(block is None for block in blocks):
        raise ValueError("dump partiel : exportez au format .osyn pour préserver les états non lus")
    if capture.raw.get("keys_redacted"):
        from app.captures.analysis import sector_blocks
        from app.captures.mifare import SECTORS
        credentials = capture.decoded.get("credentials", {})
        for sector in range(SECTORS[len(blocks)]):
            pair = credentials.get(str(sector), {})
            if not pair.get("a") or not pair.get("b"):
                raise ValueError("clés manquantes : exportez au format .osyn pour préserver les états non lus")
            index = sector_blocks(sector).stop-1
            blocks[index] = pair["a"] + blocks[index][12:20] + pair["b"]
    return bytes.fromhex("".join(blocks)) if extension == ".bin" else ("\n".join(blocks) + "\n").encode("ascii")
