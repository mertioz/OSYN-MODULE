from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping
import tomllib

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


def default_module_settings() -> dict[str, bool]:
    return {definition.identifier: False for definition in DEFAULT_MODULES}


@dataclass(frozen=True, slots=True)
class OSYNConfig:
    device_name: str = "OSYN"
    language: str = "fr"
    logging: LoggingSettings = field(default_factory=LoggingSettings)
    modules: Mapping[str, bool] = field(default_factory=default_module_settings)
    source_path: Path | None = field(default=None, repr=False, compare=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "modules", dict(self.modules))

    def to_dict(self) -> dict[str, Any]:
        return {
            "device_name": self.device_name,
            "language": self.language,
            "logging": self.logging.to_dict(),
            "modules": dict(self.modules),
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


def _read_table(values: Mapping[str, Any], key: str) -> Mapping[str, Any]:
    table = values.get(key, {})
    if not isinstance(table, dict):
        raise ConfigError(f"La section [{key}] doit etre une table TOML")
    return table


def _parse_config(values: Mapping[str, Any], source_path: Path | None) -> OSYNConfig:
    _reject_unknown_keys(
        values,
        {"device_name", "language", "logging", "modules"},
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

    module_values = _read_table(values, "modules")
    module_defaults = default_module_settings()
    _reject_unknown_keys(module_values, set(module_defaults), "[modules]")
    module_settings = {
        identifier: _read_bool(
            module_values, identifier, default, "modules"
        )
        for identifier, default in module_defaults.items()
    }

    return OSYNConfig(
        device_name=_read_string(values, "device_name", "OSYN", "configuration"),
        language=_read_string(values, "language", "fr", "configuration"),
        logging=logging_settings,
        modules=module_settings,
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
