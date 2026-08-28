import platform
import socket


def get_system_info():
    return {
        "Hostname": socket.gethostname(),
        "Python": platform.python_version(),
        "Systeme": f"{platform.system()} {platform.release()}",
        "Machine": platform.machine(),
    }
