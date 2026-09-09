import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

from app.hardware.matching import DeviceMatcher
from modules.placeholders import DEFAULT_MODULES


PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config" / "osyn.toml"
VALID_LOG_LEVELS = {"CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG"}


class ConfigError(ValueError):
    """Erreur de configuration lisible et controlee."""


@dataclass(frozen=True, slots=True)
class LoggingSettings:
    level: str = "INFO"
    console_enabled: bool = True
    file_enabled: bool = True
    directory: str = "logs"
    max_bytes: int = 1_048_576
    backup_count: int = 3

    def to_dict(self) -> dict[str, Any]:
        return {
            "level": self.level,
            "console_enabled": self.console_enabled,
            "file_enabled": self.file_enabled,
            "directory": self.directory,
            "max_bytes": self.max_bytes,
            "backup_count": self.backup_count,
        }


@dataclass(frozen=True, slots=True)
class RuntimeSettings:
    database_path: str = "data/osyn.db"
    max_workers: int = 2
    queue_capacity: int = 16
    event_capacity: int = 200
    job_retention: int = 500
    event_retention: int = 2_000
    simulation_enabled: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "database_path": self.database_path,
            "max_workers": self.max_workers,
            "queue_capacity": self.queue_capacity,
            "event_capacity": self.event_capacity,
            "job_retention": self.job_retention,
            "event_retention": self.event_retention,
            "simulation_enabled": self.simulation_enabled,
        }


@dataclass(frozen=True, slots=True)
class PythonRunnerSettings:
    """Conservative limits for local scripts launched from the appliance."""

    python_executable: str | None = None
    working_directory: str | None = None
    timeout_seconds: float = 60.0
    termination_grace_seconds: float = 1.5
    output_limit_bytes: int = 262_144
    event_capacity: int = 256
    history_capacity: int = 50
    cpu_time_seconds: int = 30
    memory_limit_mb: int = 192
    process_limit: int = 32
    file_descriptor_limit: int = 64

    def __post_init__(self) -> None:
        for name in ("python_executable", "working_directory"):
            value = getattr(self, name)
            if value is not None and (not isinstance(value, str) or not value.strip()):
                raise ValueError(f"{name} doit être une chaîne non vide")
        _validate_number(self.timeout_seconds, 0.5, 86_400, "timeout_seconds")
        _validate_number(
            self.termination_grace_seconds,
            0.1,
            10,
            "termination_grace_seconds",
        )
        bounds = {
            "output_limit_bytes": (8_192, 4_194_304),
            "event_capacity": (16, 2_048),
            "history_capacity": (1, 500),
            "cpu_time_seconds": (0, 86_400),
            "memory_limit_mb": (0, 4_096),
            "process_limit": (0, 256),
            "file_descriptor_limit": (0, 4_096),
        }
        for name, (minimum, maximum) in bounds.items():
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int):
                raise ValueError(f"{name} doit être un entier")
            if not minimum <= value <= maximum:
                raise ValueError(
                    f"{name} doit être compris entre {minimum} et {maximum}"
                )

    def to_dict(self) -> dict[str, Any]:
        return {
            "python_executable": self.python_executable,
            "working_directory": self.working_directory,
            "timeout_seconds": self.timeout_seconds,
            "termination_grace_seconds": self.termination_grace_seconds,
            "output_limit_bytes": self.output_limit_bytes,
            "event_capacity": self.event_capacity,
            "history_capacity": self.history_capacity,
            "cpu_time_seconds": self.cpu_time_seconds,
            "memory_limit_mb": self.memory_limit_mb,
            "process_limit": self.process_limit,
            "file_descriptor_limit": self.file_descriptor_limit,
        }


def _validate_number(value: object, minimum: float, maximum: float, name: str) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} doit être un nombre")
    if not minimum <= value <= maximum:
        raise ValueError(f"{name} doit être compris entre {minimum} et {maximum}")


def default_hardware_profiles() -> dict[str, DeviceMatcher]:
    return {"pico": DeviceMatcher(), "proxmark": DeviceMatcher()}


@dataclass(frozen=True, slots=True)
class HardwareSettings:
    discovery_enabled: bool = True
    serial_timeout: float = 1.0
    serial_baudrate: int = 115200
    profiles: Mapping[str, DeviceMatcher] = field(
        default_factory=default_hardware_profiles
    )

    def __post_init__(self) -> None:
        object.__setattr__(self, "profiles", dict(self.profiles))

    def to_dict(self) -> dict[str, Any]:
        return {
            "discovery_enabled": self.discovery_enabled,
            "serial_timeout": self.serial_timeout,
            "serial_baudrate": self.serial_baudrate,
            "profiles": {
                name: matcher.to_dict() for name, matcher in self.profiles.items()
            },
        }


def default_module_settings() -> dict[str, bool]:
    return {definition.identifier: False for definition in DEFAULT_MODULES}


@dataclass(frozen=True, slots=True)
class ToolsSettings:
    library_path: str | None = None
    proxmark_executable: str | None = None
    allow_subghz_transmit: bool = False

    def __post_init__(self):
        if type(self.allow_subghz_transmit) is not bool:
            raise ValueError("allow_subghz_transmit doit être booléen")
        for value in (self.library_path, self.proxmark_executable):
            if value is not None and (not isinstance(value, str) or not value.strip() or "\x00" in value):
                raise ValueError("chemin d’outil invalide")

    def to_dict(self):
        return {"library_path": self.library_path, "proxmark_executable": self.proxmark_executable,
                "allow_subghz_transmit": self.allow_subghz_transmit}


@dataclass(frozen=True, slots=True)
class OSYNConfig:
    device_name: str = "OSYN"
    language: str = "fr"
    logging: LoggingSettings = field(default_factory=LoggingSettings)
    runtime: RuntimeSettings = field(default_factory=RuntimeSettings)
    python_runner: PythonRunnerSettings = field(default_factory=PythonRunnerSettings)
    modules: Mapping[str, bool] = field(default_factory=default_module_settings)
    hardware: HardwareSettings = field(default_factory=HardwareSettings)
    tools: ToolsSettings = field(default_factory=ToolsSettings)
    source_path: Path | None = field(default=None, repr=False, compare=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "modules", dict(self.modules))

    def to_dict(self) -> dict[str, Any]:
        return {
            "device_name": self.device_name,
            "language": self.language,
            "logging": self.logging.to_dict(),
            "runtime": self.runtime.to_dict(),
            "python_runner": self.python_runner.to_dict(),
            "hardware": self.hardware.to_dict(),
            "modules": dict(self.modules),
            "tools": self.tools.to_dict(),
        }


def _reject_unknown_keys(
    values: Mapping[str, Any], allowed: set[str], section: str
) -> None:
    unknown = sorted(set(values) - allowed)
    if unknown:
        joined = ", ".join(unknown)
        raise ConfigError(f"Cle(s) inconnue(s) dans {section} : {joined}")


def _read_string(
    values: Mapping[str, Any], key: str, default: str, section: str
) -> str:
    value = values.get(key, default)
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"{section}.{key} doit etre une chaine non vide")
    return value.strip()


def _read_bool(
    values: Mapping[str, Any], key: str, default: bool, section: str
) -> bool:
    value = values.get(key, default)
    if not isinstance(value, bool):
        raise ConfigError(f"{section}.{key} doit etre un booleen")
    return value


def _read_int(
    values: Mapping[str, Any],
    key: str,
    default: int,
    minimum: int,
    maximum: int,
    section: str,
) -> int:
    value = values.get(key, default)
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or value < minimum
        or value > maximum
    ):
        raise ConfigError(
            f"{section}.{key} doit etre un entier entre {minimum} et {maximum}"
        )
    return value


def _read_float(
    values: Mapping[str, Any],
    key: str,
    default: float,
    minimum: float,
    maximum: float,
    section: str,
) -> float:
    value = values.get(key, default)
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or value < minimum
        or value > maximum
    ):
        raise ConfigError(
            f"{section}.{key} doit etre un nombre entre {minimum} et {maximum}"
        )
    return float(value)


def _read_optional_string(
    values: Mapping[str, Any], key: str, section: str
) -> str | None:
    value = values.get(key)
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"{section}.{key} doit etre une chaine non vide")
    return value.strip()


def _read_optional_usb_id(
    values: Mapping[str, Any], key: str, section: str
) -> int | None:
    value = values.get(key)
    if value is None:
        return None
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or not 0 <= value <= 0xFFFF
    ):
        raise ConfigError(f"{section}.{key} doit etre un entier entre 0 et 65535")
    return value


def _read_table(values: Mapping[str, Any], key: str) -> Mapping[str, Any]:
    table = values.get(key, {})
    if not isinstance(table, dict):
        raise ConfigError(f"La section [{key}] doit etre une table TOML")
    return table


def _parse_config(values: Mapping[str, Any], source_path: Path | None) -> OSYNConfig:
    _reject_unknown_keys(
        values,
        {
            "device_name",
            "language",
            "logging",
            "runtime",
            "python_runner",
            "hardware",
            "modules",
            "tools",
        },
        "la racine",
    )

    logging_values = _read_table(values, "logging")
    _reject_unknown_keys(
        logging_values,
        {
            "level",
            "console_enabled",
            "file_enabled",
            "directory",
            "max_bytes",
            "backup_count",
        },
        "[logging]",
    )
    level = _read_string(logging_values, "level", "INFO", "logging").upper()
    if level not in VALID_LOG_LEVELS:
        allowed = ", ".join(sorted(VALID_LOG_LEVELS))
        raise ConfigError(f"logging.level invalide (valeurs acceptees : {allowed})")
    logging_settings = LoggingSettings(
        level=level,
        console_enabled=_read_bool(
            logging_values, "console_enabled", True, "logging"
        ),
        file_enabled=_read_bool(logging_values, "file_enabled", True, "logging"),
        directory=_read_string(logging_values, "directory", "logs", "logging"),
        max_bytes=_read_int(
            logging_values,
            "max_bytes",
            1_048_576,
            1_024,
            2_097_152,
            "logging",
        ),
        backup_count=_read_int(
            logging_values, "backup_count", 3, 1, 5, "logging"
        ),
    )

    runtime_values = _read_table(values, "runtime")
    _reject_unknown_keys(
        runtime_values,
        {
            "database_path",
            "max_workers",
            "queue_capacity",
            "event_capacity",
            "job_retention",
            "event_retention",
            "simulation_enabled",
        },
        "[runtime]",
    )
    runtime_settings = RuntimeSettings(
        database_path=_read_string(
            runtime_values, "database_path", "data/osyn.db", "runtime"
        ),
        max_workers=_read_int(
            runtime_values, "max_workers", 2, 1, 4, "runtime"
        ),
        queue_capacity=_read_int(
            runtime_values, "queue_capacity", 16, 1, 128, "runtime"
        ),
        event_capacity=_read_int(
            runtime_values, "event_capacity", 200, 10, 2_000, "runtime"
        ),
        job_retention=_read_int(
            runtime_values, "job_retention", 500, 10, 5_000, "runtime"
        ),
        event_retention=_read_int(
            runtime_values, "event_retention", 2_000, 10, 20_000, "runtime"
        ),
        simulation_enabled=_read_bool(
            runtime_values, "simulation_enabled", False, "runtime"
        ),
    )

    python_values = _read_table(values, "python_runner")
    _reject_unknown_keys(
        python_values,
        {
            "python_executable",
            "working_directory",
            "timeout_seconds",
            "termination_grace_seconds",
            "output_limit_bytes",
            "event_capacity",
            "history_capacity",
            "cpu_time_seconds",
            "memory_limit_mb",
            "process_limit",
            "file_descriptor_limit",
        },
        "[python_runner]",
    )
    python_runner_settings = PythonRunnerSettings(
        python_executable=_read_optional_string(
            python_values, "python_executable", "python_runner"
        ),
        working_directory=_read_optional_string(
            python_values, "working_directory", "python_runner"
        ),
        timeout_seconds=_read_float(
            python_values, "timeout_seconds", 60.0, 0.5, 86_400.0, "python_runner"
        ),
        termination_grace_seconds=_read_float(
            python_values,
            "termination_grace_seconds",
            1.5,
            0.1,
            10.0,
            "python_runner",
        ),
        output_limit_bytes=_read_int(
            python_values,
            "output_limit_bytes",
            262_144,
            8_192,
            4_194_304,
            "python_runner",
        ),
        event_capacity=_read_int(
            python_values, "event_capacity", 256, 16, 2_048, "python_runner"
        ),
        history_capacity=_read_int(
            python_values, "history_capacity", 50, 1, 500, "python_runner"
        ),
        cpu_time_seconds=_read_int(
            python_values, "cpu_time_seconds", 30, 0, 86_400, "python_runner"
        ),
        memory_limit_mb=_read_int(
            python_values, "memory_limit_mb", 192, 0, 4_096, "python_runner"
        ),
        process_limit=_read_int(
            python_values, "process_limit", 32, 0, 256, "python_runner"
        ),
        file_descriptor_limit=_read_int(
            python_values,
            "file_descriptor_limit",
            64,
            0,
            4_096,
            "python_runner",
        ),
    )

    hardware_values = _read_table(values, "hardware")
    _reject_unknown_keys(
        hardware_values,
        {"discovery_enabled", "serial_timeout", "serial_baudrate", "profiles"},
        "[hardware]",
    )
    profile_values = _read_table(hardware_values, "profiles")
    profile_defaults = default_hardware_profiles()
    _reject_unknown_keys(
        profile_values,
        set(profile_defaults),
        "[hardware.profiles]",
    )
    parsed_profiles: dict[str, DeviceMatcher] = {}
    matcher_keys = {
        "vid",
        "pid",
        "serial_number",
        "manufacturer",
        "product",
        "description",
        "pattern",
    }
    for profile_name in profile_defaults:
        profile = _read_table(profile_values, profile_name)
        section = f"hardware.profiles.{profile_name}"
        _reject_unknown_keys(profile, matcher_keys, f"[{section}]")
        try:
            parsed_profiles[profile_name] = DeviceMatcher(
                vid=_read_optional_usb_id(profile, "vid", section),
                pid=_read_optional_usb_id(profile, "pid", section),
                serial_number=_read_optional_string(
                    profile, "serial_number", section
                ),
                manufacturer=_read_optional_string(
                    profile, "manufacturer", section
                ),
                product=_read_optional_string(profile, "product", section),
                description=_read_optional_string(
                    profile, "description", section
                ),
                pattern=_read_optional_string(profile, "pattern", section),
            )
        except ValueError as exc:
            raise ConfigError(f"Profil {profile_name} invalide : {exc}") from exc
    hardware_settings = HardwareSettings(
        discovery_enabled=_read_bool(
            hardware_values, "discovery_enabled", True, "hardware"
        ),
        serial_timeout=_read_float(
            hardware_values, "serial_timeout", 1.0, 0.05, 60.0, "hardware"
        ),
        serial_baudrate=_read_int(
            hardware_values,
            "serial_baudrate",
            115200,
            300,
            4_000_000,
            "hardware",
        ),
        profiles=parsed_profiles,
    )

    module_values = _read_table(values, "modules")
    module_defaults = default_module_settings()
    _reject_unknown_keys(module_values, set(module_defaults), "[modules]")
    module_settings = {
        identifier: _read_bool(
            module_values, identifier, default, "modules"
        )
        for identifier, default in module_defaults.items()
    }

    tool_values = _read_table(values, "tools")
    _reject_unknown_keys(tool_values, {"library_path", "proxmark_executable", "allow_subghz_transmit"}, "[tools]")
    tool_settings = ToolsSettings(
        library_path=_read_optional_string(tool_values, "library_path", "tools"),
        proxmark_executable=_read_optional_string(tool_values, "proxmark_executable", "tools"),
        allow_subghz_transmit=_read_bool(tool_values, "allow_subghz_transmit", False, "tools"),
    )

    return OSYNConfig(
        device_name=_read_string(values, "device_name", "OSYN", "configuration"),
        language=_read_string(values, "language", "fr", "configuration"),
        logging=logging_settings,
        runtime=runtime_settings,
        python_runner=python_runner_settings,
        modules=module_settings,
        hardware=hardware_settings,
        tools=tool_settings,
        source_path=source_path,
    )


def load_config(path: str | Path | None = None) -> OSYNConfig:
    config_path = Path(path) if path is not None else DEFAULT_CONFIG_PATH
    if not config_path.exists():
        return _parse_config({}, source_path=None)
    if not config_path.is_file():
        raise ConfigError(f"Le chemin de configuration n'est pas un fichier : {config_path}")

    try:
        with config_path.open("rb") as config_file:
            values = tomllib.load(config_file)
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
        raise ConfigError(f"TOML invalide dans {config_path} : {exc}") from exc
    except OSError as exc:
        raise ConfigError(f"Impossible de lire {config_path} : {exc}") from exc

    return _parse_config(values, source_path=config_path)
