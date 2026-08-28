import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from app.configuration import LoggingSettings, PROJECT_ROOT


LOGGER_NAME = "osyn"
LOG_FORMAT = "%(asctime)s | %(levelname)s | %(name)s | %(message)s"
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"


def _close_handlers(logger: logging.Logger) -> None:
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()


def _add_null_handler(logger: logging.Logger) -> None:
    logger.addHandler(logging.NullHandler())


def configure_logging(
    settings: LoggingSettings,
    base_directory: str | Path = PROJECT_ROOT,
) -> logging.Logger:
    """Configure le logger OSYN sans modifier le logger racine du processus."""

    logger = logging.getLogger(LOGGER_NAME)
    _close_handlers(logger)
    logger.setLevel(getattr(logging, settings.level))
    logger.propagate = False
    formatter = logging.Formatter(LOG_FORMAT, datefmt=DATE_FORMAT)

    if settings.console_enabled:
        console_handler = logging.StreamHandler()
        console_handler.setFormatter(formatter)
        logger.addHandler(console_handler)

    file_error: OSError | None = None
    if settings.file_enabled:
        configured_directory = Path(settings.directory)
        log_directory = (
            configured_directory
            if configured_directory.is_absolute()
            else Path(base_directory) / configured_directory
        )
        try:
            log_directory.mkdir(parents=True, exist_ok=True)
            file_handler = RotatingFileHandler(
                log_directory / "osyn.log",
                maxBytes=settings.max_bytes,
                backupCount=settings.backup_count,
                encoding="utf-8",
            )
            file_handler.setFormatter(formatter)
            logger.addHandler(file_handler)
        except OSError as exc:
            file_error = exc

    if file_error is not None:
        if not logger.handlers:
            fallback_handler = logging.StreamHandler()
            fallback_handler.setFormatter(formatter)
            logger.addHandler(fallback_handler)
        logger.warning("Journal fichier indisponible : %s", file_error)

    if not logger.handlers:
        _add_null_handler(logger)

    return logger


def shutdown_logging() -> None:
    logger = logging.getLogger(LOGGER_NAME)
    _close_handlers(logger)
    _add_null_handler(logger)
