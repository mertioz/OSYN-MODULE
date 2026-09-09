"""1024x600 navigation smoke; optional screenshots require Pillow only for QA.

No hardware is opened. Run with the desktop Python or DISPLAY=:0 on the Pi.
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.application import OSYNApplication
from app.configuration import OSYNConfig
from app.microcontrol.service import MicrocontrolService
from app.devices.registry import SharedDeviceRegistry
from app.runtime.service import RuntimeService
from app.runtime.storage import MemoryStore
from app.ui.controller import RefreshController
from app.ui.data import OSYNUIDataProvider
from app.ui.navigation import ScreenId
from app.ui.preferences import UISettingsStore
from app.ui.window import OSYNWindow
from app.tools.service import ToolsService
from app.tools.pico import PicoToolAdapter
from app.tools.proxmark import ProxmarkAdapter
from app.captures.store import CaptureStore


def main():
    if sys.platform == 'win32':
        import ctypes
        ctypes.windll.user32.SetProcessDPIAware()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--screenshots', type=Path)
    parser.add_argument('--appliance', action='store_true')
    args = parser.parse_args()
    capture = None
    if args.screenshots:
        from PIL import ImageGrab
        capture = ImageGrab.grab
        args.screenshots.mkdir(parents=True, exist_ok=True)
    config = OSYNConfig()
    runtime = RuntimeService(config.runtime, store=MemoryStore())
    devices = SharedDeviceRegistry()
    micro = MicrocontrolService(runtime, devices)
    temporary = tempfile.TemporaryDirectory()
    tools = ToolsService(runtime, PicoToolAdapter(micro), ProxmarkAdapter(devices, micro.transport_ownership),
                         store=CaptureStore(Path(temporary.name) / "captures.sqlite"))
    provider = OSYNUIDataProvider(OSYNApplication(config), runtime,
                                 microcontrol_provider=micro.snapshot,
                                 tools_provider=tools.snapshot)
    controller = RefreshController(provider.load)
    results, errors = [], []
    with tempfile.TemporaryDirectory() as directory:
        window = OSYNWindow(controller, appliance=args.appliance, tools_actions=tools,
                            settings_store=UISettingsStore(Path(directory) / 'settings.json'))
        if capture:
            window.root.attributes('-topmost', True)
        window.root.report_callback_exception = lambda *exc: errors.append(str(exc[1]))
        screens = iter((screen, section) for screen in ScreenId
                       for section in (('wifi', 'bluetooth', 'lan') if screen is ScreenId.NETWORK else ('home', 'rfid', 'ibutton', 'infrared', 'subghz', 'library') if screen is ScreenId.TOOLS else (None,)))
        def check():
            screen = window.navigation.current
            window.root.update_idletasks()
            panel = window._screens[screen]
            width, height = window.root.winfo_width(), window.root.winfo_height()
            if (width, height) != (1024, 600):
                errors.append(f'{screen.value}: wrong geometry {width}x{height}')
            if screen is ScreenId.SETTINGS:
                button = panel._sound_button
                if button.winfo_rooty() + button.winfo_height() > panel.winfo_rooty() + panel.winfo_height():
                    errors.append('settings: sound toggle clipped')
            # Primary controls must remain inside the content area (scrollable
            # panels may deliberately contain offscreen rows).
            results.append({'screen': screen.value, 'size': [width, height],
                            'panel': [panel.winfo_width(), panel.winfo_height()],
                            'fullscreen': bool(window.root.attributes('-fullscreen'))})
            if capture:
                x, y = window.root.winfo_rootx(), window.root.winfo_rooty()
                capture(bbox=(x, y, x + width, y + height)).save(args.screenshots / f'{screen.value}-{getattr(panel, "_view", "main")}.png')
            window.root.after(50, advance)
        def advance():
            try:
                screen, section = next(screens)
            except StopIteration:
                window._close_window()
                return
            window._select_screen(screen)
            if section:
                if screen is ScreenId.TOOLS:
                    window._screens[screen].select(section)
                else:
                    window._screens[screen].select_section(section)
            window.root.after(350, check)
        window.root.after(700, advance)
        start = time.monotonic()
        try:
            window.run()
        finally:
            controller.close()
            window.python_runner.close()
            runtime.close()
            temporary.cleanup()
        print(json.dumps({'screens': results, 'errors': errors,
                          'elapsed_seconds': round(time.monotonic() - start, 2)}, ensure_ascii=False))
    return 1 if errors else 0


if __name__ == '__main__':
    raise SystemExit(main())
