"""Reversible DWC2 host selection for the observed Pi 3 USB ACM/FIQ failures."""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import stat
import tempfile
from pathlib import Path

BOOT_CONFIG = Path("/boot/firmware/config.txt")
STATE = Path("/var/lib/osyn-usb-host/state.json")
START = "# >>> OSYN USB HOST (managed) >>>"
END = "# <<< OSYN USB HOST (managed) <<<"
BLOCK = f"\n[all]\n{START}\ndtoverlay=dwc2,dr_mode=host\n{END}\n"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def proposed_config(data: bytes) -> bytes:
    if len(data) > 65536:
        raise ValueError("configuration de démarrage trop volumineuse")
    text = data.decode("utf-8")
    if START in text or END in text:
        if text.count(START) == 1 and text.count(END) == 1 and BLOCK.strip() in text:
            return data
        raise ValueError("bloc USB OSYN modifié ou incomplet")
    section = "all"
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1].casefold()
        if section in {"all", "pi3", "pi3+", "pi3a+"} and line.startswith("dtoverlay=dwc2"):
            if line == "dtoverlay=dwc2,dr_mode=host":
                return data
            raise ValueError("une autre configuration DWC2 est déjà active ; ne pas la remplacer automatiquement")
    return (text.rstrip("\n") + "\n" + BLOCK).encode("utf-8")


def atomic_write(path: Path, data: bytes, mode=0o600):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    descriptor, temporary = tempfile.mkstemp(prefix=".osyn-usb-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def apply(config=BOOT_CONFIG, state=STATE):
    config, state = Path(config), Path(state)
    if config.is_symlink() or not stat.S_ISREG(config.stat().st_mode):
        raise ValueError("config.txt doit être un fichier régulier")
    original = config.read_bytes()
    modified = proposed_config(original)
    if state.exists():
        saved = json.loads(state.read_text())
        if saved.get("version") != 1 or saved.get("path") != str(config):
            raise ValueError("sauvegarde USB non conforme")
        if saved.get("applied_sha256") == digest(original):
            return {"changed": False, "driver": "dwc2", "reboot_required": True}
        if saved.get("original_sha256") != digest(original) or saved.get("applied_sha256") != digest(modified):
            raise ValueError("configuration modifiée depuis la sauvegarde ; intervention refusée")
        atomic_write(config, modified, saved["mode"])
        return {"changed": True, "driver": "dwc2", "reboot_required": True, "backup": str(state)}
    if modified == original:
        return {"changed": False, "driver": "dwc2", "reboot_required": True}
    saved = {"version": 1, "path": str(config), "original_base64": base64.b64encode(original).decode("ascii"),
             "original_sha256": digest(original), "applied_sha256": digest(modified), "mode": stat.S_IMODE(config.stat().st_mode)}
    # Save before touching boot configuration. It remains usable even if a
    # later write is interrupted; original bytes are never overwritten.
    atomic_write(state, json.dumps(saved, indent=2).encode() + b"\n")
    atomic_write(config, modified, saved["mode"])
    if config.read_bytes() != modified:
        raise RuntimeError("relecture du fichier de démarrage non conforme")
    return {"changed": True, "driver": "dwc2", "reboot_required": True, "backup": str(state)}


def restore(config=BOOT_CONFIG, state=STATE):
    config, state = Path(config), Path(state)
    saved = json.loads(state.read_text())
    if saved.get("version") != 1 or saved.get("path") != str(config):
        raise ValueError("sauvegarde USB non conforme")
    original = base64.b64decode(saved["original_base64"], validate=True)
    if digest(original) != saved.get("original_sha256"):
        raise ValueError("sauvegarde USB corrompue")
    current = config.read_bytes()
    if digest(current) == digest(original):
        return {"restored": False, "reboot_required": True}
    if digest(current) != saved.get("applied_sha256"):
        raise ValueError("config.txt a changé depuis l’application ; restauration refusée")
    atomic_write(config, original, saved["mode"])
    return {"restored": True, "reboot_required": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("plan", "apply", "restore"), nargs="?", default="plan")
    args = parser.parse_args()
    try:
        model = Path("/proc/device-tree/model").read_text().rstrip("\0")
        if not model.startswith("Raspberry Pi 3"):
            raise ValueError("ce réglage est réservé à la famille Raspberry Pi 3 inspectée")
        if args.action == "plan":
            current = BOOT_CONFIG.read_bytes()
            proposed = proposed_config(current)
            result = {"model": model, "path": str(BOOT_CONFIG), "changes_required": current != proposed,
                      "append": BLOCK.strip(), "reboot_required": True, "backup": str(STATE)}
        else:
            if os.geteuid() != 0:
                raise PermissionError("l’application du réglage de démarrage exige sudo sur le Pi")
            result = apply() if args.action == "apply" else restore()
        print(json.dumps(result, ensure_ascii=True, indent=2))
        return 0
    except (OSError, ValueError, RuntimeError) as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=True))
        return 1
