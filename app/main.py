from app.core.system_health import get_system_health
from app.core.system_info import get_system_info


def main():
    print("=== OSYN MODULE V1 ===")
    print()

    print("[SYSTEM]")
    for key, value in get_system_info().items():
        print(f"{key:<14}: {value}")

    print()
    print("[HEALTH]")

    health = get_system_health()

    print(f"{'Temperature':<14}: {health['temperature']}")
    print(f"{'Throttling':<14}: {health['throttled']}")
    print(f"{'Disque libre':<14}: {health['disk_free_gb']} Go")
    print(f"{'RAM totale':<14}: {health['ram_total_mb']} Mo")
    print(f"{'RAM disponible':<14}: {health['ram_available_mb']} Mo")

    print()
    print("Status        : OSYN core OK")


if __name__ == "__main__":
    main()
