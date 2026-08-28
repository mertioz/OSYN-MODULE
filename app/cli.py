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
        ("config", "afficher la configuration effective"),
        ("doctor", "executer le diagnostic global"),
    ):
        subparser = subparsers.add_parser(command, help=help_text)
        subparser.add_argument(
            "--json",
            action="store_true",
            help="emettre uniquement du JSON sur stdout",
        )
    return parser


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
        "[MODULES]",
    ]
    lines.extend(
        f"{identifier:<14}: {enabled}"
        for identifier, enabled in payload["modules"].items()
    )
    return "\n".join(lines)


def format_doctor(payload: Mapping[str, Any]) -> str:
    diagnostic_payload = {
        "system": payload["system"],
        "health": payload["health"],
    }
    lines = ["=== OSYN DOCTOR ===", ""]
    lines.extend(_format_system_and_health(diagnostic_payload))
    lines.extend(("", format_config(payload["configuration"]), ""))
    lines.append(format_modules({"modules": payload["modules"]}))
    lines.extend(("", f"Diagnostic global : {payload['overall_status']}"))
    return "\n".join(lines)


def parse_arguments(argv: Sequence[str] | None = None) -> argparse.Namespace:
    return build_parser().parse_args(argv)
