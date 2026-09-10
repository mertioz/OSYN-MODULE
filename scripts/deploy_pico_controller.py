"""Explicit, verified update of an existing OSYN Pico controller.

Run on the Pi after pulling main, with osyn-ui.service stopped. The command
refuses a foreign main.py and overwrites only known OSYN controller files.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import zlib
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.configuration import OSYNConfig
from app.devices.filesystems import MpremoteFilesystem, DeviceOperationError, TransferResult
from app.microcontrol.ownership import PicoTransportCoordinator, PicoTransportMode
from app.microcontrol.protocol_client import PicoControllerClient
from app.runtime.service import RuntimeService
from app.runtime.storage import MemoryStore
from app.usb.service import USBService

SOURCE = Path(__file__).resolve().parents[1] / "firmware/pico_controller"


class FirmwareFilesystem(MpremoteFilesystem):
    """Read firmware as bounded hex, avoiding mpremote's fragile repr parser.

    The appliance's normal Files adapter is untouched. Size and CRC guard the
    backup; deployment additionally compares every byte with the local source.
    """
    def _command(self, device, *arguments):
        # The explicit hardware reset must not first auto-soft-reset into the
        # newly installed always-running server. Keep the established REPL
        # session, issue one reset, then prove boot with the normal handshake.
        if arguments == ("reset",):
            arguments = ("resume", "reset")
        return super()._command(device, *arguments)

    def verify_syntax(self, device, remote_path):
        marker = self._success_marker("COMPILE")
        code = (f"f=open({remote_path!r})\ns=f.read()\nf.close()\n"
                f"compile(s,{remote_path!r},'exec')\nprint('{marker}')")
        result = self._run_mpremote(self._command(device, "exec", code), None,
                                    evidence=lambda value: marker in value.stdout)
        if marker not in result.stdout or "Traceback" in result.stdout:
            raise DeviceOperationError("FIRMWARE_SYNTAX", "Le Pico ne peut pas compiler " + remote_path,
                                       details={"output": result.stdout[-600:]})

    def download(self, device, remote_path, local_path, context=None):
        if local_path.exists() or not local_path.parent.is_dir():
            raise DeviceOperationError("LOCAL_TARGET_INVALID", "destination de sauvegarde non disponible")
        marker = self._success_marker("READ")
        code = ("import binascii,time\n"
                f"f=open({remote_path!r},'rb')\nn=0\nc=0\nprint('{marker}')\ntime.sleep_ms(25)\n"
                "while True:\n b=f.read(128)\n if not b: break\n n+=len(b)\n"
                " if n>16384: raise ValueError('firmware file too large')\n"
                " c=binascii.crc32(b,c)\n print(binascii.hexlify(b).decode())\n time.sleep_ms(25)\n"
                f"f.close()\nprint('{marker}_END:%d:%d'%(n,c&0xffffffff))")
        result = self._run_mpremote(self._command(device, "exec", code), context,
                                    evidence=lambda value: marker + "_END:" in value.stdout)
        lines = result.stdout.splitlines()
        try:
            start = lines.index(marker)
            end = next(index for index in range(start + 1, len(lines)) if lines[index].startswith(marker + "_END:"))
            data = bytes.fromhex("".join(lines[start + 1:end]))
            _, length, crc = lines[end].split(":")
            if len(data) > 16384 or len(data) != int(length) or zlib.crc32(data) & 0xffffffff != int(crc):
                raise ValueError("checksum")
        except (ValueError, StopIteration) as error:
            raise DeviceOperationError("DOWNLOAD_UNVERIFIED", "sauvegarde firmware non vérifiée") from error
        with local_path.open("xb") as stream:
            stream.write(data)
        return TransferResult(len(data), result.warnings)


def transfer(adapter, operation, *args):
    """Retry only idempotent transfers to known, backed-up firmware paths."""
    for attempt in range(2):
        try:
            return getattr(adapter, operation)(*args)
        except DeviceOperationError as error:
            retryable = error.code in {"COMMAND_FAILED", "COMMAND_TIMEOUT", "DEVICE_DISCONNECTED"} or (operation == "download" and error.code == "DOWNLOAD_UNVERIFIED")
            if not retryable or attempt:
                raise
            if operation == "download":
                # This target was allocated in our new backup directory; never
                # retry into an existing user file or accept a partial download.
                args[-1].unlink(missing_ok=True)
            time.sleep(0.3)


def deploy(device, adapter, backup_root, *, source=SOURCE, apply=False):
    root = adapter.list(device, "/")
    if root.truncated:
        raise RuntimeError("Inventaire Pico tronqué : interrompre la maintenance")
    paths = {entry.path for entry in root.entries}
    if "/main.py" not in paths or "/osyn_controller" not in paths:
        raise RuntimeError("Installation OSYN existante requise")
    backup_root.mkdir(parents=True, exist_ok=False)
    main_backup = backup_root / "main.py"
    transfer(adapter, "download", device, "/main.py", main_backup)
    if "OSYN PICO CONTROLLER" not in main_backup.read_text(encoding="utf-8"):
        raise RuntimeError("main.py ne porte pas le marqueur OSYN : aucun fichier remplacé")
    listing = adapter.list(device, "/osyn_controller")
    if listing.truncated:
        raise RuntimeError("Inventaire firmware tronqué")
    remote_files = {entry.path for entry in listing.entries}
    managed = [*sorted((source / "osyn_controller").glob("*.py")), source / "main.py"]
    module_backup = backup_root / "osyn_controller"
    module_backup.mkdir()
    for file in managed:
        relative = file.relative_to(source)
        remote = "/" + relative.as_posix()
        if remote in remote_files:
            transfer(adapter, "download", device, remote, backup_root / relative)
    plan = {"backup": str(backup_root), "managed_files": [file.relative_to(source).as_posix() for file in managed],
            "untouched": sorted(paths - {"/main.py", "/osyn_controller"}) + sorted(remote_files - {"/" + file.relative_to(source).as_posix() for file in managed})}
    (backup_root / "manifest.json").write_text(json.dumps(plan, indent=2), encoding="utf-8")
    if not apply:
        return {**plan, "applied": False}
    verification = backup_root / "verified"
    verification.mkdir()
    for file in managed:
        relative = file.relative_to(source)
        remote = "/" + relative.as_posix()
        print(f"Copie et vérification : {relative.as_posix()}", flush=True)
        transfer(adapter, "upload", device, file, remote)
        reread = verification / relative
        reread.parent.mkdir(parents=True, exist_ok=True)
        transfer(adapter, "download", device, remote, reread)
        if file.read_bytes() != reread.read_bytes():
            raise RuntimeError(f"Vérification firmware échouée : {relative}; sauvegarde : {backup_root}")
        syntax_check = getattr(adapter, "verify_syntax", None)
        if syntax_check is not None:
            syntax_check(device, remote)
    return {**plan, "applied": True, "verified_files": len(managed)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    runtime = RuntimeService(OSYNConfig().runtime, store=MemoryStore())
    ownership = PicoTransportCoordinator()
    usb = USBService(runtime, transport_ownership=ownership)
    try:
        usb.refresh_now()
        candidates = [item for item in usb.devices.list() if item.endpoints.get("serial") and
                      ("pico" in item.name.casefold() or "micropython" in (item.manufacturer or "").casefold())]
        if len(candidates) != 1:
            raise RuntimeError("Un seul Pico connecté est requis pour cette maintenance")
        device = candidates[0]
        adapter = FirmwareFilesystem()
        backup = SOURCE.parents[1] / "data" / ("pico-backup-" + datetime.now().strftime("%Y%m%d-%H%M%S"))
        with ownership.reserve(device.identifier, "firmware-deploy", PicoTransportMode.MAINTENANCE):
            result = deploy(device, adapter, backup, apply=args.apply)
            adapter.reset_runtime(device)
        time.sleep(1)
        handshake = PicoControllerClient().handshake(device)
        print(json.dumps({**result, "firmware": handshake.info.get("firmware_version"),
                          "capabilities": handshake.capabilities}, ensure_ascii=False))
        return 0
    except Exception as error:
        print(f"Déploiement interrompu : {error}", file=sys.stderr)
        if isinstance(error, DeviceOperationError):
            print(json.dumps(error.to_dict(), ensure_ascii=True), file=sys.stderr)
        return 1
    finally:
        usb.close()
        runtime.close()


if __name__ == "__main__":
    raise SystemExit(main())
