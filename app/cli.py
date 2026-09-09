import argparse
import json
from pathlib import Path
from typing import Any, Mapping, Sequence


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.main",
        description="Diagnostics et configuration du socle OSYN",
    )
    parser.add_argument(
        "--config",
        type=Path,
        help="chemin d'un fichier de configuration TOML",
    )
    subparsers = parser.add_subparsers(dest="command")
    for command, help_text in (
        ("status", "afficher l'etat du socle OSYN"),
        ("modules", "afficher les modules enregistres"),
        ("hardware", "afficher l'inventaire materiel passif"),
        ("config", "afficher la configuration effective"),
        ("doctor", "executer le diagnostic global"),
        ("network", "afficher l'etat du Centre reseau"),
    ):
        subparser = subparsers.add_parser(command, help=help_text)
        subparser.add_argument(
            "--json",
            action="store_true",
            help="emettre uniquement du JSON sur stdout",
        )

    jobs = subparsers.add_parser("jobs", help="afficher l'historique des jobs")
    _add_runtime_list_arguments(jobs)
    events = subparsers.add_parser(
        "events", help="afficher l'historique des evenements"
    )
    _add_runtime_list_arguments(events)
    runtime = subparsers.add_parser("runtime", help="afficher la sante du runtime")
    runtime.add_argument("--json", action="store_true", help="emettre du JSON")
    simulate = subparsers.add_parser(
        "simulate",
        help="executer explicitement un job logiciel sans materiel",
    )
    simulate.add_argument(
        "kind",
        choices=("success", "progress", "failure", "cancellation"),
        help="scenario de demonstration",
    )
    simulate.add_argument(
        "--timeout",
        type=_positive_float,
        default=5.0,
        help="attente maximale en secondes (defaut: 5)",
    )
    simulate.add_argument("--json", action="store_true", help="emettre du JSON")
    ui = subparsers.add_parser(
        "ui",
        help="ouvrir l'interface tactile OSYN",
    )
    ui.add_argument("--appliance", action="store_true",
                    help="session appliance dédiée : plein écran et curseur masqué")
    ui.add_argument(
        "--fullscreen",
        action="store_true",
        help="utiliser le plein ecran (mode embarque)",
    )
    ui.add_argument(
        "--simulation",
        action="store_true",
        help="activer explicitement la simulation sans materiel",
    )
    ui.add_argument(
        "--hide-cursor",
        action="store_true",
        help="masquer le curseur (mode appliance tactile)",
    )
    ui.add_argument(
        "--refresh-ms",
        type=_refresh_interval,
        default=2_000,
        help="intervalle de rafraichissement entre 500 et 60000 ms",
    )
    return parser


def _bounded_limit(value: str) -> int:
    parsed = int(value)
    if not 1 <= parsed <= 500:
        raise argparse.ArgumentTypeError("la limite doit etre comprise entre 1 et 500")
    return parsed


def _positive_float(value: str) -> float:
    parsed = float(value)
    if not 0 < parsed <= 60:
        raise argparse.ArgumentTypeError("le timeout doit etre compris entre 0 et 60")
    return parsed


def _refresh_interval(value: str) -> int:
    parsed = int(value)
    if not 500 <= parsed <= 60_000:
        raise argparse.ArgumentTypeError(
            "le rafraichissement doit etre compris entre 500 et 60000 ms"
        )
    return parsed


def _add_runtime_list_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--json", action="store_true", help="emettre du JSON")
    parser.add_argument("--limit", type=_bounded_limit, default=50)
    parser.add_argument(
        "--purge",
        action="store_true",
        help="supprimer explicitement l'historique de cette categorie",
    )


def format_json(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True)


def _display_value(value: Any, unit: str = "") -> str:
    if value is None:
        return "indisponible"
    return f"{value}{unit}"


def _format_system_and_health(payload: Mapping[str, Any]) -> list[str]:
    lines = ["[SYSTEM]"]
    system = payload["system"]
    if "error" in system:
        lines.append(f"Erreur        : {system['error']['message']}")
    else:
        for key, value in system.items():
            lines.append(f"{key:<14}: {value}")

    lines.extend(("", "[HEALTH]"))
    health = payload["health"]
    if "error" in health:
        lines.append(f"Erreur        : {health['error']['message']}")
    else:
        lines.extend(
            (
                f"{'Temperature':<14}: {_display_value(health.get('temperature'))}",
                f"{'Throttling':<14}: {_display_value(health.get('throttled'))}",
                f"{'Disque libre':<14}: {_display_value(health.get('disk_free_gb'), ' Go')}",
                f"{'RAM totale':<14}: {_display_value(health.get('ram_total_mb'), ' Mo')}",
                f"{'RAM disponible':<14}: {_display_value(health.get('ram_available_mb'), ' Mo')}",
            )
        )
    return lines


def format_default_status(payload: Mapping[str, Any]) -> str:
    lines = ["=== OSYN MODULE V1 ===", ""]
    lines.extend(_format_system_and_health(payload))
    core_status = payload["application"]["status"]
    status_message = "OSYN core OK" if core_status == "AVAILABLE" else "OSYN core ERROR"
    lines.extend(("", f"Status        : {status_message}"))
    return "\n".join(lines)


def format_status(payload: Mapping[str, Any]) -> str:
    lines = ["=== OSYN STATUS ===", ""]
    lines.extend(_format_system_and_health(payload))
    summary = payload["modules"]
    core_status = payload["application"]["status"]
    status_message = "OSYN core OK" if core_status == "AVAILABLE" else "OSYN core ERROR"
    lines.extend(
        (
            "",
            "[MODULES]",
            f"Total         : {summary['total']}",
            f"Disponibles   : {summary['by_status']['AVAILABLE']}",
            f"Indisponibles : {summary['by_status']['UNAVAILABLE']}",
            f"Desactives    : {summary['by_status']['DISABLED']}",
            f"Erreurs       : {summary['by_status']['ERROR']}",
            "",
            f"Status        : {status_message}",
        )
    )
    return "\n".join(lines)


def format_modules(payload: Mapping[str, Any]) -> str:
    lines = ["=== MODULES OSYN ==="]
    for module in payload["modules"]:
        lines.append("")
        lines.append(
            f"[{module['status']}] {module['identifier']} - {module['display_name']}"
        )
        lines.append(f"  {module['description']}")
        if module["message"]:
            lines.append(f"  {module['message']}")
    return "\n".join(lines)


def format_config(payload: Mapping[str, Any]) -> str:
    logging_config = payload["logging"]
    runtime_config = payload["runtime"]
    hardware_config = payload["hardware"]
    lines = [
        "=== CONFIGURATION OSYN ===",
        "",
        "[GENERAL]",
        f"Nom appareil  : {payload['device_name']}",
        f"Langue        : {payload['language']}",
        "",
        "[LOGGING]",
        f"Niveau        : {logging_config['level']}",
        f"Console       : {logging_config['console_enabled']}",
        f"Fichier       : {logging_config['file_enabled']}",
        f"Dossier       : {logging_config['directory']}",
        f"Taille max    : {logging_config['max_bytes']} octets",
        f"Archives      : {logging_config['backup_count']}",
        "",
        "[RUNTIME]",
        f"Base          : {runtime_config['database_path']}",
        f"Workers       : {runtime_config['max_workers']}",
        f"File jobs     : {runtime_config['queue_capacity']}",
        f"Bus events    : {runtime_config['event_capacity']}",
        f"Simulation    : {runtime_config['simulation_enabled']}",
        "",
        "[HARDWARE]",
        f"Decouverte    : {hardware_config['discovery_enabled']}",
        f"Timeout serie : {hardware_config['serial_timeout']} s",
        f"Baudrate      : {hardware_config['serial_baudrate']}",
        "",
        "[HARDWARE PROFILES]",
    ]
    for profile_name, matcher in hardware_config["profiles"].items():
        criteria = ", ".join(
            f"{key}={value}" for key, value in matcher.items() if value is not None
        )
        lines.append(f"{profile_name:<14}: {criteria or 'aucun critere'}")
    lines.extend(
        (
            "",
            "[MODULES]",
        )
    )
    lines.extend(
        f"{identifier:<14}: {enabled}"
        for identifier, enabled in payload["modules"].items()
    )
    return "\n".join(lines)


def format_hardware(payload: Mapping[str, Any]) -> str:
    inventory = payload["inventory"]
    summary = payload["summary"]
    lines = [
        "=== INVENTAIRE MATERIEL OSYN ===",
        "",
        f"Etat          : {inventory['status']}",
        f"Plateforme    : {inventory['platform']}",
        f"Decouverte    : {inventory['discovery_enabled']}",
        f"Horodatage    : {inventory['discovered_at']}",
        f"Ports serie   : {summary['serial_ports']}",
    ]
    for device in inventory["serial_devices"]:
        label = device["device"] or device["name"] or "port inconnu"
        lines.extend(("", f"[PORT] {label}"))
        for field, title in (
            ("description", "Description"),
            ("manufacturer", "Fabricant"),
            ("product", "Produit"),
            ("serial_number", "Numero serie"),
            ("location", "Emplacement"),
            ("interface", "Interface"),
            ("hwid", "HWID"),
        ):
            if device[field] is not None:
                lines.append(f"  {title:<12}: {device[field]}")
        if device["vid"] is not None or device["pid"] is not None:
            vid = f"{device['vid']:04X}" if device["vid"] is not None else "????"
            pid = f"{device['pid']:04X}" if device["pid"] is not None else "????"
            lines.append(f"  VID:PID     : {vid}:{pid}")

    lines.extend(("", "[CANDIDATS]"))
    for profile_name, count in summary["profile_candidate_counts"].items():
        lines.append(f"{profile_name:<14}: {count}")
    lines.append(f"Valides       : {summary['validated_devices']}")
    if inventory["errors"]:
        lines.extend(("", "[ERREURS NON FATALES]"))
        for error in inventory["errors"]:
            lines.append(
                f"{error['backend']} ({error['error_type']}) : {error['message']}"
            )
    return "\n".join(lines)


def format_doctor(payload: Mapping[str, Any]) -> str:
    diagnostic_payload = {
        "system": payload["system"],
        "health": payload["health"],
    }
    lines = ["=== OSYN DOCTOR ===", ""]
    lines.extend(_format_system_and_health(diagnostic_payload))
    lines.extend(("", format_hardware(payload["hardware"]), ""))
    lines.extend(("", format_config(payload["configuration"]), ""))
    lines.extend(("", format_runtime(payload["runtime"]), ""))
    lines.append(format_modules({"modules": payload["modules"]}))
    lines.extend(("", f"Diagnostic global : {payload['overall_status']}"))
    return "\n".join(lines)


def format_jobs(payload: Mapping[str, Any]) -> str:
    if "purged" in payload:
        error = payload.get("error")
        return (
            f"Purge jobs impossible : {error['message']}"
            if error
            else f"Historique jobs purge : {payload['purged']} entree(s)"
        )
    lines = ["=== JOBS OSYN ===", f"Total         : {payload['summary']['total']}"]
    for job in payload["jobs"]:
        label = "SIMULATION" if job["simulation"] else "RUNTIME"
        lines.append(
            f"[{job['state']}] {job['id']} - {job['name']} ({label})"
        )
        if job["progress"] is not None:
            lines.append(
                f"  Progression : {job['progress']['percent']}% - "
                f"{job['progress']['message']}"
            )
        if job["error"] is not None:
            lines.append(
                f"  Erreur      : {job['error']['code']} - {job['error']['message']}"
            )
    if payload.get("storage_error"):
        lines.append(f"Stockage      : ERROR - {payload['storage_error']['message']}")
    return "\n".join(lines)


def format_events(payload: Mapping[str, Any]) -> str:
    if "purged" in payload:
        error = payload.get("error")
        return (
            f"Purge evenements impossible : {error['message']}"
            if error
            else f"Historique evenements purge : {payload['purged']} entree(s)"
        )
    lines = [
        "=== EVENEMENTS OSYN ===",
        f"Total         : {payload['summary']['total']}",
    ]
    for event in payload["events"]:
        label = "SIMULATION" if event["simulation"] else "RUNTIME"
        lines.append(
            f"[{event['type']}] {event['occurred_at']} - {event['source']} ({label})"
        )
    if payload.get("storage_error"):
        lines.append(f"Stockage      : ERROR - {payload['storage_error']['message']}")
    return "\n".join(lines)


def format_runtime(payload: Mapping[str, Any]) -> str:
    storage = payload.get("storage")
    simulation = payload.get("simulation")
    if storage is None or simulation is None:
        return "=== RUNTIME OSYN ===\nEtat          : UNAVAILABLE"
    lines = [
        "=== RUNTIME OSYN ===",
        f"Etat          : {payload['status']}",
        f"Stockage      : {storage['status']} ({storage['backend']})",
        f"Schema        : {storage['schema_version']}",
        f"Jobs actifs   : {payload['jobs']['running']}",
        f"Jobs en file  : {payload['jobs']['queued']}",
        f"Evenements RAM: {payload['events']['in_memory']}/{payload['events']['capacity']}",
        f"Simulation    : {simulation['label']}",
        "Acces materiel: False",
    ]
    if storage.get("error"):
        lines.append(f"Erreur        : {storage['error']}")
    return "\n".join(lines)


def format_simulation(payload: Mapping[str, Any]) -> str:
    job = payload["job"]
    lines = [
        "=== SIMULATION OSYN - AUCUN MATERIEL ===",
        f"Scenario      : {payload['scenario']}",
        f"Job           : {job['id']}",
        f"Etat          : {job['state']}",
    ]
    if job["progress"] is not None:
        lines.append(f"Progression   : {job['progress']['percent']}%")
    if job["error"] is not None:
        lines.append(f"Erreur        : {job['error']['message']}")
    return "\n".join(lines)


def format_network(payload: Mapping[str, Any]) -> str:
    wifi = payload.get("wifi", {})
    bluetooth = payload.get("bluetooth", {})
    lan = payload.get("lan", {})
    lines = [
        "=== CENTRE RESEAU OSYN ===",
        f"Etat          : {payload.get('status', 'UNAVAILABLE')}",
        f"Wi-Fi        : {'AVAILABLE' if wifi.get('available') else 'UNAVAILABLE'}",
        f"Interfaces   : {len(wifi.get('interfaces', []))}",
        f"Reseaux      : {len(wifi.get('access_points', []))}",
        f"Enregistres  : {len(wifi.get('saved', []))}",
        "Bluetooth    : "
        f"{bluetooth.get('controller', {}).get('state', bluetooth.get('status', 'UNAVAILABLE'))}",
        f"Peripheriques: {len(bluetooth.get('devices', []))}",
        f"LAN          : {'AVAILABLE' if lan.get('available') else 'UNAVAILABLE'}",
        f"Interfaces   : {len(lan.get('interfaces', []))}",
    ]
    return "\n".join(lines)


def parse_arguments(argv: Sequence[str] | None = None) -> argparse.Namespace:
    return build_parser().parse_args(argv)
