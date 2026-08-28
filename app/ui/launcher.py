from __future__ import annotations

import logging

from app.application import OSYNApplication
from app.configuration import OSYNConfig
from app.runtime.service import RuntimeService
from app.ui.controller import RefreshController
from app.ui.data import OSYNUIDataProvider


class UIUnavailableError(RuntimeError):
    """Tk or a graphical display is unavailable."""


def launch_ui(
    config: OSYNConfig,
    *,
    fullscreen: bool = False,
    simulation: bool = False,
    hide_cursor: bool = False,
    refresh_ms: int = 2_000,
    auto_close_ms: int | None = None,
) -> int:
    try:
        import tkinter as tk
        from app.ui.window import OSYNWindow
    except (ImportError, ModuleNotFoundError) as exc:
        raise UIUnavailableError(
            "Tkinter n'est pas disponible ; installez le support Tk du systeme"
        ) from exc

    runtime = RuntimeService(
        config.runtime,
        simulation_enabled=simulation or config.runtime.simulation_enabled,
    )
    application = OSYNApplication(
        config,
        runtime_health_provider=runtime.health,
    )
    provider = OSYNUIDataProvider(application, runtime)
    controller = RefreshController(provider.load)
    logger = logging.getLogger("osyn.ui")
    try:
        try:
            window = OSYNWindow(
                controller,
                refresh_ms=refresh_ms,
                fullscreen=fullscreen,
                hide_cursor=hide_cursor,
                auto_close_ms=auto_close_ms,
            )
        except tk.TclError as exc:
            raise UIUnavailableError(
                f"Environnement graphique indisponible : {exc}"
            ) from exc
        logger.info(
            "Interface OSYN demarree : 1024x600, fullscreen=%s, simulation=%s, curseur_masque=%s",
            fullscreen,
            simulation or config.runtime.simulation_enabled,
            hide_cursor,
        )
        try:
            window.run()
        except tk.TclError as exc:
            raise UIUnavailableError(
                f"Session graphique interrompue : {exc}"
            ) from exc
        return 0
    finally:
        controller.close(wait=True)
        runtime.close()
        logger.info("Interface OSYN arretee")
