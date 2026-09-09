import sys
from collections.abc import Sequence

from app.application import OSYNApplication
from app.cli import (
    format_config,
    format_default_status,
    format_doctor,
    format_hardware,
    format_events,
    format_jobs,
    format_json,
    format_modules,
    format_network,
    format_status,
    format_runtime,
    format_simulation,
    parse_arguments,
)
from app.configuration import ConfigError, load_config
from app.core.logging_setup import configure_logging
from app.runtime.models import JobState
from app.runtime.service import RuntimeService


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
    if args.command == "ui":
        from app.ui.launcher import UIUnavailableError, launch_ui

        try:
            return launch_ui(
                config,
                fullscreen=args.fullscreen,
                appliance=args.appliance,
                simulation=args.simulation,
                hide_cursor=args.hide_cursor,
                refresh_ms=args.refresh_ms,
            )
        except UIUnavailableError as exc:
            print(f"Interface indisponible : {exc}", file=sys.stderr)
            return 2

    runtime = None
    runtime_commands = {"jobs", "events", "runtime", "simulate", "doctor", "network"}
    if args.command in runtime_commands:
        runtime = RuntimeService(
            config.runtime,
            simulation_enabled=(
                True if args.command == "simulate" else config.runtime.simulation_enabled
            ),
        )
    application = OSYNApplication(
        config,
        runtime_health_provider=runtime.health if runtime is not None else None,
    )
    network_service = None
    if args.command == "network":
        from app.network.service import NetworkService

        assert runtime is not None
        network_service = NetworkService(runtime)

    try:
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
        if args.command == "network":
            assert network_service is not None
            payload = network_service.snapshot()
            formatter = format_network
        elif args.command in payloads:
            payload = payloads[args.command]()
            formatter = formatters[args.command]
        elif args.command == "jobs":
            assert runtime is not None
            payload = runtime.purge_jobs() if args.purge else runtime.list_jobs(args.limit)
            formatter = format_jobs
        elif args.command == "events":
            assert runtime is not None
            payload = (
                runtime.purge_events() if args.purge else runtime.list_events(args.limit)
            )
            formatter = format_events
        elif args.command == "runtime":
            assert runtime is not None
            payload = runtime.health()
            formatter = format_runtime
        else:
            assert runtime is not None
            job = runtime.run_demo(args.kind, timeout=args.timeout)
            payload = {
                "simulation": True,
                "label": "SIMULATION - AUCUN MATERIEL",
                "scenario": args.kind,
                "job": job.to_dict(),
            }
            formatter = format_simulation

        print(format_json(payload) if json_mode else formatter(payload))
        if args.command == "simulate" and payload["job"]["state"] == JobState.FAILED.value:
            return 1
        return 0
    except (TimeoutError, ValueError, RuntimeError) as exc:
        error_payload = {
            "error": {"type": type(exc).__name__, "message": str(exc)}
        }
        if json_mode:
            print(format_json(error_payload))
        else:
            print(f"Erreur runtime : {exc}", file=sys.stderr)
        return 2
    finally:
        if runtime is not None:
            runtime.close()


if __name__ == "__main__":
    raise SystemExit(main())
