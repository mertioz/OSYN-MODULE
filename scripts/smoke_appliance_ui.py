"""1024x600 navigation smoke; optional screenshots require Pillow only for QA.

No hardware is opened. Run with the desktop Python or DISPLAY=:0 on the Pi.
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
import tkinter as tk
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
from app.ui.file_dialogs import askopenfilename
from app.ui.tools_dialogs import confirm_restore
from app.captures.store import CaptureStore


def main():
    if sys.platform == 'win32':
        import ctypes
        ctypes.windll.user32.SetProcessDPIAware()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--screenshots', type=Path)
    parser.add_argument('--appliance', action='store_true')
    parser.add_argument('--details', action='store_true', help='also open and close module/tool Details surfaces')
    args = parser.parse_args()
    capture = None
    if args.screenshots:
        from scripts.ui_screenshot import save_widget
        capture = save_widget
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
                                 tools_provider=tools.snapshot,
                                 activity_provider=runtime.ui_activity)
    provider.start_cached()
    controller = RefreshController(provider.load_cached, revision=provider.revision,
                                   event_handler=provider.on_event)
    results, errors = [], []
    with tempfile.TemporaryDirectory() as directory:
        def unexpected_power_off():
            errors.append('Shutdown invoked during a preview')
        window = OSYNWindow(controller, appliance=args.appliance, tools_actions=tools, event_bus=runtime.events_bus,
                            power_off=unexpected_power_off,
                            settings_store=UISettingsStore(Path(directory) / 'settings.json'))
        if capture:
            window.root.attributes('-topmost', True)
        window.root.report_callback_exception = lambda *exc: errors.append(str(exc[1]))
        destinations = [(screen, section) for screen in ScreenId
                        for section in (('wifi', 'bluetooth', 'lan') if screen is ScreenId.NETWORK else ('home', 'rfid', 'ibutton', 'infrared', 'subghz', 'library', 'dictionaries') if screen is ScreenId.TOOLS else (None,))]
        if args.details:
            destinations.append((ScreenId.HOME, 'power'))
            destinations += [(ScreenId.MICROCONTROL, 'module:' + identifier) for identifier in ('status_led', 'buzzer', 'ir_rx', 'ir_tx', 'ibutton', 'cc1101_433')]
            destinations += [(ScreenId.TOOLS, 'details:' + kind) for kind in ('rfid', 'lf', 'ibutton', 'infrared', 'subghz')]
            destinations += [(ScreenId.TOOLS, 'dialog:' + kind) for kind in ('filepicker', 'restore', 'rfid-detected', 'rfid-complete', 'lf', 'infrared', 'rf-activity')]
        screens = iter(destinations)
        def audit_widgets(root):
            stack = [root]
            while stack:
                widget = stack.pop()
                if 'scrollbar' in widget.winfo_class().casefold():
                    errors.append('Scrollbar widget remains: ' + str(widget))
                stack.extend(widget.winfo_children())
        def close_details():
            stack = list(window.root.winfo_children())
            found = False
            while stack:
                widget = stack.pop()
                if isinstance(widget, tk.Toplevel) and widget.winfo_viewable():
                    audit_widgets(widget)
                    x, y = widget.winfo_rootx(), widget.winfo_rooty()
                    if x < 0 or y < 0 or x + widget.winfo_width() > widget.winfo_screenwidth() or y + widget.winfo_height() > widget.winfo_screenheight():
                        errors.append('Dialog extends beyond the screen: ' + widget.title())
                    if capture:
                        capture(widget, args.screenshots / ('dialog-' + str(len(results)) + '.png'))
                    found = True
                    results.append({'surface': 'details', 'title': widget.title(),
                                    'size': [widget.winfo_width(), widget.winfo_height()]})
                    getattr(widget, '_osyn_on_close', widget.destroy)()
                else:
                    stack.extend(widget.winfo_children())
            if not found:
                errors.append('Details surface did not open')
        def check():
            screen = window.navigation.current
            window.root.update_idletasks()
            audit_widgets(window.root)
            panel = window._screens[screen]
            width, height = window.root.winfo_width(), window.root.winfo_height()
            if not panel.winfo_viewable() or panel.winfo_height() < 1:
                errors.append(f'{screen.value}: panel is not visible')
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
                capture(window.root, args.screenshots / f'{screen.value}-{getattr(panel, "_view", "main")}.png')
            window.root.after(50, advance)
        def advance():
            try:
                screen, section = next(screens)
            except StopIteration:
                window._close_window()
                return
            window._select_screen(screen)
            if section == 'power':
                window._request_power_off()
                window.root.after(260, close_details)
            elif section and section.startswith('module:'):
                panel = window._screens[screen]
                module = next(value for value in panel._current['modules'] if value['id'] == section.split(':', 1)[1])
                window.root.after(180, close_details)
                panel._show_module(module)
                window._select_screen(ScreenId.HOME)
            elif section and section.startswith('dialog:'):
                window.root.after(900, close_details)
                if section == 'dialog:filepicker':
                    askopenfilename(parent=window.root, initialdir=directory, title='Fichiers OSYN')
                elif section != 'dialog:restore':
                    from dataclasses import replace
                    from types import SimpleNamespace
                    from tests.test_passive_workflow import card
                    from tests.test_captures import synthetic_captures
                    from app.captures.models import Capture, ToolKind
                    samples = {'rfid-detected': card(), 'rfid-complete': card(blocks=['11' * 16] * 20),
                        'lf': Capture(ToolKind.LF, 'EM410x', {'uid': '0102030405'}), 'infrared': synthetic_captures()[2],
                        'rf-activity': Capture(ToolKind.SUBGHZ, 'RF activity', {'activity': True, 'rssi_peak_dbm': -65, 'rssi_average_dbm': -70, 'duration_ms': 200, 'frequency_hz': 433920000, 'truncated': True})}
                    sample = samples[section.split(':', 1)[1]]
                    panel = window._screens[ScreenId.TOOLS]
                    tools._publish(sample, opened=True)
                    panel.render(SimpleNamespace(tools=tools.snapshot()))
                    panel._popup.wait_window()
                    panel._popup = None
                else:
                    confirm_restore(window.root, {'source':'Fixture UI', 'target':{'protocol':'MIFARE Classic','uid':'Fixture'},
                        'compatibility':'Fixture sans matériel', 'verification':'Aucune écriture pendant ce test',
                        'preserved':['UID et trailers'], 'changes':[{'address':1,'before':'00'*16,'after':'11'*16}],
                        'unchanged':0,'skipped':[]})
                window._select_screen(ScreenId.HOME)
            elif section and section.startswith('details:'):
                panel = window._screens[screen]
                panel.select(section.split(':', 1)[1])
                window.root.after(180, close_details)
                panel._hardware_details()
                window._select_screen(ScreenId.HOME)
            elif section:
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
            provider.close()
            window.python_runner.close()
            runtime.close()
            temporary.cleanup()
        print(json.dumps({'screens': results, 'errors': errors,
                          'elapsed_seconds': round(time.monotonic() - start, 2)}, ensure_ascii=False))
    return 1 if errors else 0


if __name__ == '__main__':
    raise SystemExit(main())
