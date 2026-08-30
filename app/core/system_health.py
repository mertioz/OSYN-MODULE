import shutil
import subprocess


def _run_vcgencmd(command):
    try:
        result = subprocess.run(
            ["vcgencmd", command],
            capture_output=True,
            text=True,
            check=True,
            timeout=2.0,
            shell=False,
        )
        return result.stdout.strip()
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError):
        return "indisponible"


def _get_memory():
    values = {}

    try:
        with open("/proc/meminfo", "r", encoding="utf-8") as file:
            for line in file:
                key, value = line.split(":", 1)
                values[key] = int(value.strip().split()[0])

        total_mb = values["MemTotal"] / 1024
        available_mb = values["MemAvailable"] / 1024

        return {
            "total_mb": round(total_mb, 1),
            "available_mb": round(available_mb, 1),
        }
    except (OSError, KeyError, ValueError):
        return {
            "total_mb": None,
            "available_mb": None,
        }


def get_system_health():
    disk = shutil.disk_usage("/")
    memory = _get_memory()

    return {
        "temperature": _run_vcgencmd("measure_temp"),
        "throttled": _run_vcgencmd("get_throttled"),
        "disk_free_gb": round(disk.free / (1024 ** 3), 1),
        "ram_total_mb": memory["total_mb"],
        "ram_available_mb": memory["available_mb"],
    }
