"""Explicit bounded hardware checks. No card writes or RF/IR transmissions.

Stop the appliance UI before running. Buzzer testing is explicit; passive
modules still need a human with a remote/token for a positive reception test.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.configuration import OSYNConfig
from app.runtime.service import RuntimeService
from app.runtime.storage import MemoryStore
from app.usb.service import USBService
from app.microcontrol.service import MicrocontrolService
from app.microcontrol.ownership import PicoTransportCoordinator
from app.tools.pico import PicoToolAdapter
from app.tools.proxmark import ProxmarkAdapter
from app.tools.service import ToolsService
from app.captures.models import ToolKind


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", choices=[kind.value for kind in ToolKind])
    parser.add_argument("--buzzer", action="store_true")
    args = parser.parse_args()
    config = OSYNConfig()
    runtime = RuntimeService(config.runtime, store=MemoryStore())
    ownership = PicoTransportCoordinator()
    usb = USBService(runtime, transport_ownership=ownership)
    results = []
    def wait(label, job, timeout=35):
        result = runtime.jobs_manager.wait(job.id, timeout)
        # Do not print tag identifiers, secret keys, or captured data.
        results.append({"check": label, "state": result.state.value,
                        "error": result.error.code if result.error else None})
        return result
    try:
        usb.refresh_now()
        micro = MicrocontrolService(runtime, usb.devices, transport_ownership=ownership)
        current = micro.snapshot()["current"]
        if current.get("device_id"):
            wait("pico_handshake", micro.connect_controller(current["device_id"]))
            if args.buzzer:
                wait("buzzer_4000Hz_25ms", micro.buzzer_test(current["device_id"], 4000, 25))
                results.append({"check": "feedback", "success": micro.play_feedback(4000, 25)})
        pico = PicoToolAdapter(micro)
        tools = ToolsService(runtime, pico, ProxmarkAdapter(usb.devices, ownership))
        if pico.status(ToolKind.SUBGHZ)["available"]:
            wait("cc1101_identity", tools.check_radio())
        if args.capture:
            wait(args.capture, tools.capture(args.capture), 45)
            capture = tools.snapshot()["captures"].get(args.capture)
            if capture:
                results.append({"check": "capture_summary", "kind": capture["kind"], "protocol": capture["protocol"],
                                "pulse_count": len(capture["raw"].get("pulses_us", []))})
        print(json.dumps({"results": results, "firmware": micro.snapshot()["current"]["firmware"],
                          "modules": micro.snapshot()["current"]["modules"],
                          "ownership_released": ownership.snapshot() == {}}, ensure_ascii=True))
        return 0 if all(item.get("state", "SUCCEEDED") == "SUCCEEDED" for item in results) else 1
    finally:
        usb.close()
        runtime.close()


if __name__ == "__main__":
    raise SystemExit(main())
