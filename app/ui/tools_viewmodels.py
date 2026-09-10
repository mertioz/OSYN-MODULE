from app.captures.analysis import sector_blocks
from app.captures.models import Capture, ToolKind


def module_sections(module):
    return (("Module", (("Rôle", module.get("purpose")), ("Câblage V1 configuré", module.get("configured")),
                        ("Support du firmware", module.get("firmware_supported")),
                        ("État", module.get("detail")), ("Vérification physique", module.get("physical_state")))),
            ("Connexion", (("Interface", module.get("interface")), ("GPIO / broches physiques", module.get("wiring")),
                           ("Capacité contrôleur", module.get("capability")), ("Fréquence", module.get("frequency")))),
            ("Diagnostics", tuple((str(key), value) for key, value in module.get("diagnostics", {}).items()) or (("État", "Aucune mesure effectuée"),)))


def capture_summary(capture: Capture) -> str:
    if capture.kind in {ToolKind.RFID, ToolKind.LF}:
        identifier = capture.decoded.get("uid") or capture.raw.get("uid") or "Dump importé"
        return f"{capture.protocol} · {identifier}\n{capture.analysis.get('summary', capture.protocol)}"
    if capture.kind is ToolKind.IBUTTON:
        return f"{capture.decoded.get('family', 'iButton')}\n{capture.raw.get('rom', '—')} · {capture.analysis.get('summary', '')}"
    return f"Signal capturé\n{capture.analysis.get('summary', capture.protocol)}"


def capture_sections(capture: Capture):
    sections = [("Capture", (("Nom", capture.title), ("Protocole", capture.protocol), ("Date", capture.created_at),
                             ("État des données", capture.state.value), ("Notes", capture.notes), ("Matériel", capture.hardware))),
                ("Analyse", tuple((str(key), value) for key, value in capture.analysis.items())),
                ("Décodage", tuple((str(key), value) for key, value in capture.decoded.items() if key not in {"keys", "credentials"}))]
    if capture.kind is ToolKind.RFID and "blocks" in capture.raw:
        blocks = capture.raw["blocks"]
        key_status = {item["sector"]: item for item in capture.decoded.get("keys", ()) if isinstance(item, dict) and "sector" in item}
        count = {20: 5, 64: 16, 128: 32, 256: 40}.get(len(blocks), 0)
        for sector in range(count):
            auth = key_status.get(sector, {})
            rows = [("Clé A / Clé B", " / ".join("Authentifiée" if auth.get(key) is True else "Non confirmée" if auth.get(key) is False else "Non testée" for key in ("a", "b")))]
            trailer = blocks[sector_blocks(sector).stop-1]
            if trailer is not None:
                from app.captures.mifare import access_bits
                rights=access_bits(trailer)
                rows.append(("Intégrité des bits d’accès", rights["valid"]))
                rows.append(("Groupes C1/C2/C3", rights["groups"]))
                if rights["valid"]:
                    rows.extend((f"Groupe {i} · lecture / écriture", f"{access['read'].upper() or 'jamais'} / {access['write'].upper() or 'jamais'}") for i,access in enumerate(rights["data"]))
            for number in sector_blocks(sector):
                value = blocks[number]
                if value is None:
                    rows.append((f"Bloc {number}", "Non lu"))
                else:
                    data = bytes.fromhex(value)
                    text = "".join(chr(byte) if 32 <= byte < 127 else "." for byte in data)
                    suffix = " · clés masquées" if capture.raw.get("keys_redacted") and number == sector_blocks(sector).stop - 1 else ""
                    rows.append((f"Bloc {number} · lu{suffix}", f"{data.hex(' ').upper()}\n  {text}"))
            sections.append((f"Secteur {sector}", tuple(rows)))
    else:
        sections.append(("Données brutes", tuple((str(key), value) for key, value in capture.raw.items())))
    return tuple(sections)
