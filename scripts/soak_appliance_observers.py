"""Real passive-observer soak. Stop osyn-ui.service first. Never transmits.

Uses a disposable history, explicit handshake, Maintenance pause and optional
controller reset, then verifies automatic reconnection and IR RX restoration.
"""
import argparse
import json
import resource
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.configuration import load_config
from app.captures.store import CaptureStore
from app.microcontrol.service import MicrocontrolService
from app.microcontrol.ownership import PicoTransportCoordinator, PicoTransportMode
from app.microcontrol.reconnect import PicoReconnectManager, PicoPolicyStore
from app.runtime.service import RuntimeService
from app.runtime.storage import MemoryStore
from app.tools.pico import PicoToolAdapter
from app.tools.service import ToolsService
from app.tools.proxmark import ProxmarkAdapter
from app.tools.observers import ObserverService
from app.usb.service import USBService


def main(seconds, reset):
    active = subprocess.run(["systemctl", "--user", "is-active", "osyn-ui.service"], capture_output=True, text=True, timeout=4)
    if active.stdout.strip() == "active":
        raise RuntimeError("Stop osyn-ui.service to release the real ports")
    config = load_config()
    runtime = RuntimeService(config.runtime, store=MemoryStore())
    ownership = PicoTransportCoordinator()
    usb = USBService(runtime, transport_ownership=ownership)
    samples, errors = [], []
    paused = [False]
    with tempfile.TemporaryDirectory() as directory:
        usb.refresh_now()
        usb.start()
        micro = MicrocontrolService(runtime, usb.devices, transport_ownership=ownership)
        reconnect = PicoReconnectManager(micro, enabled=True, store=PicoPolicyStore(Path(directory) / "policy.json"))
        pico = PicoToolAdapter(micro)
        store = CaptureStore(Path(directory) / "observations.sqlite")
        service = ToolsService(runtime, pico, ProxmarkAdapter(usb.devices, ownership), store=store)
        observers = ObserverService(runtime, pico, service.record_passive, enabled=True, paused=lambda: paused[0])
        start = time.monotonic()
        cpu = time.process_time()
        next_sample = 10
        pause_done = resume_done = reset_done = False
        def request(command):
            device = pico._require("infrared")
            with runtime.jobs_manager.background_resources("soak-diagnostic", ("pico", "usb")) as acquired:
                if not acquired:
                    return None
                with ownership.reserve(device.identifier, "soak-diagnostic", PicoTransportMode.CONTROLLER):
                    return micro.controller_client.request(device, command)
        observers.start()
        try:
            while time.monotonic() - start < seconds:
                elapsed = time.monotonic() - start
                reconnect.tick()
                if elapsed >= 40 and not pause_done:
                    paused[0] = True
                    pause_done = True
                if elapsed >= 45 and not resume_done:
                    state = observers.snapshot()["infrared"]["state"]
                    if state != "PAUSED":
                        errors.append("Maintenance pause not confirmed")
                    paused[0] = False
                    resume_done = True
                if reset and elapsed >= 80 and not reset_done:
                    try:
                        result = request("system.reboot")
                        if result is not None:
                            reset_done = True
                            micro.invalidate_controller(pico._device("infrared").identifier)
                            reconnect.resume()
                    except Exception:
                        reset_done = True  # Reset may remove USB before the ACK.
                        reconnect.resume()
                if elapsed >= next_sample:
                    next_sample += 10
                    try:
                        health = request("system.get_health")
                        if health:
                            ir = health.get("modules", {}).get("infrared", {})
                            samples.append({"seconds": round(elapsed), "pico_free": health.get("memory_free"),
                                            "rx": ir.get("receiving"), "tx_level": ir.get("tx_level"),
                                            "dropped": ir.get("observer_dropped"), "queued": ir.get("observer_queued"),
                                            "host_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss})
                            if ir.get("pwm_active") or ir.get("tx_level") != 0:
                                errors.append("Unexpected transmitter state")
                    except Exception:
                        pass  # Expected across a reset; final state is mandatory.
                time.sleep(0.5)
            state = observers.snapshot()
            if state["infrared"]["state"] != "RUNNING":
                errors.append("IR did not resume")
            if reset and not reset_done:
                errors.append("Reset test did not execute")
            final = None
            for _ in range(10):
                final = request("system.get_health")
                if final is not None:
                    break
                time.sleep(0.2)
            if not final or final.get("modules", {}).get("infrared", {}).get("receiving") is not True:
                errors.append("Final hardware RX state not confirmed")
            return {"status": "PASS" if not errors else "FAIL", "seconds": seconds, "errors": errors, "states": state,
                    "cpu_percent_one_core": round(100 * (time.process_time() - cpu) / (time.monotonic() - start), 2),
                    "samples": samples, "writes": observers.buffer.writes, "history_entries": len(store.recent(limit=100)),
                    "database_bytes": store.path.stat().st_size, "reset_exercised": reset_done}
        finally:
            observers.close()
            reconnect.close()
            usb.close()
            runtime.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=int, default=180)
    parser.add_argument("--reset", action="store_true")
    args = parser.parse_args()
    if not 120 <= args.seconds <= 3600:
        parser.error("seconds must be between 120 and 3600")
    print(json.dumps(main(args.seconds, args.reset), indent=2))
