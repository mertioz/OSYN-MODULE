import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from scripts.deploy_pico_controller import deploy, transfer, FirmwareFilesystem
from app.devices.filesystems import DeviceOperationError, CommandResult
import zlib
from unittest.mock import Mock, patch


class Filesystem:
    def __init__(self):
        self.files = {"/main.py": b"# OSYN PICO CONTROLLER\n", "/boot.py": b"foreign boot",
                      "/osyn_controller/hardware.py": b"previous", "/osyn_controller/unknown.txt": b"preserve"}
        self.uploads = []

    def list(self, device, path):
        values = ("/main.py", "/boot.py", "/osyn_controller") if path == "/" else ("/osyn_controller/hardware.py", "/osyn_controller/unknown.txt")
        return SimpleNamespace(truncated=False, entries=[SimpleNamespace(path=value) for value in values])

    def download(self, device, remote, local):
        local.write_bytes(self.files[remote])

    def upload(self, device, local, remote):
        self.uploads.append(remote)
        self.files[remote] = local.read_bytes()


class DeploymentTests(unittest.TestCase):
    def test_hex_firmware_backup_requires_size_crc_and_complete_markers(self):
        marker = "OSYN_MPREMOTE_READ_fixed"
        data = b'"""OSYN firmware"""\nvalue = 1\n'
        output = f"{marker}\n{data.hex()}\n{marker}_END:{len(data)}:{zlib.crc32(data)}\n"
        runner = Mock()
        runner.run.return_value = CommandResult((), 0, output, "")
        adapter = FirmwareFilesystem(runner, marker_factory=lambda: "fixed")
        device = SimpleNamespace(endpoints={"serial": ("COM10",)})
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "backup.py"
            adapter.download(device, "/main.py", target)
            self.assertEqual(target.read_bytes(), data)
            for bad in (output.replace(f":{zlib.crc32(data)}", ":0"), output.replace("_END", "_MISSING")):
                runner.run.return_value = CommandResult((), 0, bad, "")
                with self.assertRaises(DeviceOperationError):
                    adapter.download(device, "/main.py", Path(directory) / "invalid.py")
                self.assertFalse((Path(directory) / "invalid.py").exists())

    def test_transient_transfer_retry_does_not_accept_a_partial_download(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "download"
            adapter = Mock()
            attempts = []
            def download(device, remote, local):
                attempts.append(local.exists())
                if len(attempts) == 1:
                    local.write_bytes(b"partial")
                    raise DeviceOperationError("COMMAND_FAILED", "fixture")
                local.write_bytes(b"complete")
            adapter.download.side_effect = download
            with patch("scripts.deploy_pico_controller.time.sleep"):
                transfer(adapter, "download", None, "/main.py", target)
            self.assertEqual(attempts, [False, False])
            self.assertEqual(target.read_bytes(), b"complete")

    def test_backup_marker_guard_and_readback_preserve_foreign_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source"
            (source / "osyn_controller").mkdir(parents=True)
            (source / "main.py").write_text("# OSYN PICO CONTROLLER\n")
            (source / "osyn_controller/hardware.py").write_text("new hardware")
            adapter = Filesystem()
            result = deploy(None, adapter, root / "backup", source=source, apply=True)
            self.assertEqual(result["verified_files"], 2)
            self.assertEqual((root / "backup/osyn_controller/hardware.py").read_bytes(), b"previous")
            self.assertEqual(adapter.files["/boot.py"], b"foreign boot")
            self.assertEqual(adapter.files["/osyn_controller/unknown.txt"], b"preserve")
            self.assertEqual(adapter.uploads[-1], "/main.py")

    def test_foreign_main_refuses_before_any_upload(self):
        with tempfile.TemporaryDirectory() as directory:
            adapter = Filesystem()
            adapter.files["/main.py"] = b"unrelated application"
            with self.assertRaises(RuntimeError):
                deploy(None, adapter, Path(directory) / "backup", apply=True)
            self.assertEqual(adapter.uploads, [])

    def test_inspection_mode_never_uploads(self):
        with tempfile.TemporaryDirectory() as directory:
            adapter = Filesystem()
            result = deploy(None, adapter, Path(directory) / "backup")
            self.assertFalse(result["applied"])
            self.assertEqual(adapter.uploads, [])
