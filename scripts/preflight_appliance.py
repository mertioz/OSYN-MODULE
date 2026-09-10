"""Explicit real-hardware preflight. Stop osyn-ui.service before running.

Emits three short buzzer tones and a 0.6 ms IR diagnostic unless disabled.
Never writes a card/token or transmits Sub-GHz. Prints PASS/FAIL/STIMULUS.
"""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.configuration import load_config
from app.captures.store import CaptureStore
from app.microcontrol.ownership import PicoTransportCoordinator
from app.microcontrol.service import MicrocontrolService
from app.microcontrol.reconnect import PicoReconnectManager
from app.runtime.service import RuntimeService
from app.runtime.storage import MemoryStore
from app.tools.pico import PicoToolAdapter
from app.tools.proxmark import ProxmarkAdapter
from app.tools.preflight import run_preflight
from app.usb.service import USBService
from app.usb.handlers import USBHandlerRegistry, ProfileUSBHandler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-sound", action="store_true")
    parser.add_argument("--no-ir-tx", action="store_true")
    args = parser.parse_args()
    if os.name == "posix" and os.geteuid() == 0:
        print(json.dumps({"status": "FAIL", "message": "Exécutez le preflight avec le compte appliance, sans root."}))
        return 1
    if os.name == "posix":
        try:
            service = subprocess.run(("systemctl", "--user", "is-active", "osyn-ui.service"), capture_output=True, text=True, timeout=4)
            if service.stdout.strip() == "active":
                print(json.dumps({"status": "FAIL", "message": "Arrêtez osyn-ui.service avant le preflight pour éviter deux propriétaires des ports."}))
                return 1
        except (OSError, subprocess.TimeoutExpired):
            pass
    config = load_config()
    runtime = RuntimeService(config.runtime, store=MemoryStore())
    ownership = PicoTransportCoordinator()
    handlers = USBHandlerRegistry()
    handlers.register(ProfileUSBHandler(config.hardware.profiles))
    usb = USBService(runtime, handlers=handlers, transport_ownership=ownership)
    policy = None
    try:
        usb.refresh_now()
        micro = MicrocontrolService(runtime, usb.devices, transport_ownership=ownership)
        policy = PicoReconnectManager(micro, enabled=False)
        report = run_preflight(micro,
            PicoToolAdapter(micro, allow_radio_transmit=config.tools.allow_subghz_transmit),
            ProxmarkAdapter(usb.devices, ownership, executable=config.tools.proxmark_executable),
            CaptureStore(config.tools.library_path).path, test_sound=not args.no_sound, test_ir_tx=not args.no_ir_tx)
        print(json.dumps(report, ensure_ascii=True, indent=2))
        return 0 if report["status"] == "PASS" else 1
    finally:
        if policy:
            policy.close()
        usb.close()
        runtime.close()


if __name__ == "__main__":
    raise SystemExit(main())
