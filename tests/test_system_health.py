import subprocess
import unittest
from types import SimpleNamespace
from unittest.mock import mock_open, patch

from app.core.system_health import _get_memory, _run_vcgencmd, get_system_health


class RunVcgencmdTests(unittest.TestCase):
    @patch("app.core.system_health.subprocess.run")
    def test_runs_vcgencmd_normally(self, mock_run):
        mock_run.return_value.stdout = "throttled=0x0"

        self.assertEqual(_run_vcgencmd("get_throttled"), "throttled=0x0")
        mock_run.assert_called_once_with(
            ["vcgencmd", "get_throttled"],
            capture_output=True,
            text=True,
            check=True,
            timeout=2.0,
            shell=False,
        )

    @patch("app.core.system_health.subprocess.run")
    def test_timeout_is_a_clean_unavailable_value(self, mock_run):
        mock_run.side_effect = subprocess.TimeoutExpired("vcgencmd", 2.0)

        self.assertEqual(_run_vcgencmd("measure_temp"), "indisponible")

    @patch("app.core.system_health.subprocess.run")
    def test_strips_command_output(self, mock_run):
        mock_run.return_value.stdout = "  temp=44.0'C  \n"

        self.assertEqual(_run_vcgencmd("measure_temp"), "temp=44.0'C")

    @patch("app.core.system_health.subprocess.run", side_effect=FileNotFoundError)
    def test_returns_unavailable_when_vcgencmd_is_missing(self, _mock_run):
        self.assertEqual(_run_vcgencmd("measure_temp"), "indisponible")

    @patch("app.core.system_health.subprocess.run")
    def test_returns_unavailable_when_vcgencmd_fails(self, mock_run):
        mock_run.side_effect = subprocess.CalledProcessError(
            returncode=1,
            cmd=["vcgencmd", "measure_temp"],
        )

        self.assertEqual(_run_vcgencmd("measure_temp"), "indisponible")


class GetMemoryTests(unittest.TestCase):
    def test_reads_memory_and_converts_kilobytes_to_rounded_megabytes(self):
        meminfo = """MemTotal:         948705 kB
MemFree:          100000 kB
MemAvailable:     314572 kB
Buffers:           12000 kB
"""

        with patch("builtins.open", mock_open(read_data=meminfo)) as mocked_open:
            result = _get_memory()

        self.assertEqual(result, {"total_mb": 926.5, "available_mb": 307.2})
        mocked_open.assert_called_once_with("/proc/meminfo", "r", encoding="utf-8")

    @patch("builtins.open", side_effect=OSError("lecture impossible"))
    def test_returns_none_values_when_meminfo_cannot_be_read(self, _mock_open):
        self.assertEqual(
            _get_memory(),
            {"total_mb": None, "available_mb": None},
        )

    def test_returns_none_values_when_required_data_is_missing(self):
        meminfo = "MemTotal:         948705 kB\n"

        with patch("builtins.open", mock_open(read_data=meminfo)):
            result = _get_memory()

        self.assertEqual(result, {"total_mb": None, "available_mb": None})


class GetSystemHealthTests(unittest.TestCase):
    @patch("app.core.system_health.shutil.disk_usage")
    @patch("app.core.system_health._get_memory")
    @patch("app.core.system_health._run_vcgencmd")
    def test_returns_combined_health_information(
        self,
        mock_run_vcgencmd,
        mock_get_memory,
        mock_disk_usage,
    ):
        mock_run_vcgencmd.side_effect = ["temp=44.0'C", "throttled=0x0"]
        mock_get_memory.return_value = {
            "total_mb": 926.5,
            "available_mb": 307.2,
        }
        mock_disk_usage.return_value = SimpleNamespace(
            total=64 * 1024**3,
            used=10.74 * 1024**3,
            free=53.26 * 1024**3,
        )

        self.assertEqual(
            get_system_health(),
            {
                "temperature": "temp=44.0'C",
                "throttled": "throttled=0x0",
                "disk_free_gb": 53.3,
                "ram_total_mb": 926.5,
                "ram_available_mb": 307.2,
            },
        )
        mock_disk_usage.assert_called_once_with("/")
        mock_get_memory.assert_called_once_with()
        self.assertEqual(
            mock_run_vcgencmd.call_args_list,
            [
                unittest.mock.call("measure_temp"),
                unittest.mock.call("get_throttled"),
            ],
        )


if __name__ == "__main__":
    unittest.main()
