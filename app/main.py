import sys
from collections.abc import Sequence

from app.application import OSYNApplication
from app.cli import (
    format_config,
    format_default_status,
    format_doctor,
    format_hardware,
    format_json,
    format_modules,
    format_status,
    parse_arguments,
)
from app.configuration import ConfigError, load_config
from app.core.logging_setup import configure_logging


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_arguments(argv)
    json_mode = getattr(args, "json", False)

    try:
        config = load_config(args.config)
    except ConfigError as exc:
        if json_mode:
            print(
                format_json(
                    {"error": {"type": "configuration", "message": str(exc)}}
                )
            )
        else:
            print(f"Erreur de configuration : {exc}", file=sys.stderr)
        return 2

    logger = configure_logging(config.logging)
    logger.info("Demarrage OSYN pour l'appareil %s", config.device_name)
    logger.info(
        "Configuration chargee : %s",
        config.source_path if config.source_path is not None else "valeurs par defaut",
    )
    application = OSYNApplication(config)

    if args.command is None:
        print(format_default_status(application.status()))
        return 0

    payloads = {
        "status": application.status,
        "modules": application.modules,
        "hardware": application.hardware,
        "config": application.effective_config,
        "doctor": application.doctor,
    }
    formatters = {
        "status": format_status,
        "modules": format_modules,
        "hardware": format_hardware,
        "config": format_config,
        "doctor": format_doctor,
    }
    payload = payloads[args.command]()
    print(format_json(payload) if json_mode else formatters[args.command](payload))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
