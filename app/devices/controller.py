from __future__ import annotations

from pathlib import Path

from app.devices.models import DeviceCapability
from app.devices.service import DeviceFilesystemService
from app.runtime.models import JobRecord


class DeviceActionController:
    def __init__(self, filesystems: DeviceFilesystemService) -> None:
        self.filesystems = filesystems

    def open_route(self, device_id: str):
        return self.filesystems.open_route(device_id)

    def list_files(self, device_id: str, path: str = "/") -> JobRecord:
        return self.filesystems.submit_list(device_id, path)

    def send_file(
        self, device_id: str, local_path: str | Path, remote_path: str
    ) -> JobRecord:
        return self.filesystems.submit_upload(device_id, local_path, remote_path)

    def send_python(self, device_id: str, local_path: str | Path) -> JobRecord:
        if Path(local_path).suffix.casefold() != ".py":
            raise ValueError("un transfert Python exige un fichier .py")
        target = f"/{Path(local_path).name}"
        return self.filesystems.submit_upload(
            device_id,
            local_path,
            target,
            required_capability=DeviceCapability.PYTHON_TRANSFER,
        )

    def run_python(self, device_id: str, local_path: str | Path) -> JobRecord:
        return self.filesystems.submit_run_python(device_id, local_path)

    def download(
        self, device_id: str, remote_path: str, local_path: str | Path
    ) -> JobRecord:
        return self.filesystems.submit_download(device_id, remote_path, local_path)
