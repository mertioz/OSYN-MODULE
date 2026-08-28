import sys
from collections.abc import Sequence

from app.application import OSYNApplication
from app.cli import (
    format_config,
    format_default_status,
    format_doctor,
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

    configure_logging(config.logging)
    application = OSYNApplication(config)

    if args.command is None:
        print(format_default_status(application.status()))
        return 0

    payloads = {
        "status": application.status,
        "modules": application.modules,
        "config": application.effective_config,
        "doctor": application.doctor,
    }
    formatters = {
        "status": format_status,
        "modules": format_modules,
        "config": format_config,
        "doctor": format_doctor,
    }
    payload = payloads[args.command]()
    print(format_json(payload) if json_mode else formatters[args.command](payload))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
