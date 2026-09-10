"""Explicit appliance checks, with physical stimulus reported separately."""
from __future__ import annotations

import getpass
import sys
import tempfile
import threading
from pathlib import Path

from app.captures.models import Capture, ToolKind
from app.captures.store import CaptureStore
from app.microcontrol.ownership import PicoTransportMode
from app.runtime.jobs import JobContext
from app.ui.sound import NORMAL_TOUCH, TOOLS_TOUCH, KEYBOARD_TOUCH


class PreflightReport:
    def __init__(self):
        self.checks = []

    def check(self, name, function):
        try:
            detail = function()
            self.checks.append({"check": name, "status": "PASS", "details": detail})
            return detail
        except Exception as error:
            serializer = getattr(error, "to_dict", None)
            self.checks.append({"check": name, "status": "FAIL",
                                "details": serializer() if serializer else {"message": str(error), "type": type(error).__name__}})
            return None

    def stimulus(self, name, message):
        self.checks.append({"check": name, "status": "NEEDS PHYSICAL STIMULUS", "details": {"message": message}})

    def to_dict(self):
        return {"status": "FAIL" if any(row["status"] == "FAIL" for row in self.checks) else "PASS",
                "user": getpass.getuser(), "python": sys.executable, "checks": self.checks}


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def run_preflight(micro, pico, proxmark, library_path, *, test_sound=True, test_ir_tx=True):
    report = PreflightReport()
    context = JobContext("appliance-preflight", threading.Event(), lambda *args: None)
    current = micro.snapshot()["current"]
    def connect():
        require(bool(current.get("device_id")), "Pico absent de l’inventaire USB")
        job = micro.connect_controller(current["device_id"])
        done = micro.runtime.jobs_manager.wait(job.id, timeout=40)
        require(done.state.value == "SUCCEEDED", done.error.message if done.error else "handshake non terminé")
        now = micro.snapshot()["current"]
        require(now["controller_ready"], "Pico non prêt")
        device = micro.devices.get(current["device_id"], require_connected=True)
        capabilities = getattr(device, "metadata", {}).get("controller", {}).get("capabilities", ())
        return {"firmware": now["firmware"], "capabilities": list(capabilities)}
    connected = report.check("pico.connection", connect)

    def request(command, payload=None):
        device = micro.devices.get(current["device_id"], require_connected=True)
        require(device is not None, "Pico déconnecté")
        with micro.transport_ownership.reserve(device.identifier, context.job_id, PicoTransportMode.CONTROLLER):
            return micro.controller_client.request(device, command, payload or {})

    if connected:
        def memory_capability():
            require("ibutton_memory" in connected["capabilities"], "Capacité mémoire iButton absente du firmware")
            return {"firmware_capability_available": True, "families": ["DS1992", "DS1993"], "physical_target_required": True}
        report.check("pico.ibutton_memory_capability", memory_capability)
        def led():
            require(request("led.get").get("state") is True, "LED non allumée après démarrage du firmware")
            request("led.blink", {"count": 1, "interval_ms": 20})
            require(request("led.get").get("state") is True, "LED non rétablie après le diagnostic")
            return {"solid_on": True, "restored_after_blink": True}
        report.check("pico.led", led)
        if test_sound:
            for name, profile in (("normal", NORMAL_TOUCH), ("tools", TOOLS_TOUCH), ("keyboard", KEYBOARD_TOUCH)):
                def tone(selected=profile):
                    result = request("buzzer.tone", {"frequency_hz": selected.frequency_hz, "duration_ms": selected.duration_ms})
                    require(result.get("active") is False, "Buzzer non arrêté")
                    return {"acknowledged": True, "frequency_hz": selected.frequency_hz, "duration_ms": selected.duration_ms}
                report.check("pico.sound." + name, tone)

        def ir_rx():
            require(pico.status(ToolKind.INFRARED)["available"], "Capacité IR RX absente")
            if "passive_observers" in connected["capabilities"]:
                result = request("ir.observe")
                require(result.get("receiving") is True, "Observateur IR non démarré")
                state = request("system.get_health").get("modules", {}).get("infrared", {})
                require(state.get("receiving") is True and state.get("pwm_active") is False and state.get("tx_level") == 0,
                        "RX continu / repos TX non confirmé")
                return {"receiving": True, "tx_off": True, "rx_gpio": 13, "queue": result.get("queued"), "dropped": result.get("dropped")}
            result = request("ir.capture", {"duration_ms": 50})
            require(result.get("status") in {"timeout", "partial", "captured"}, "Réponse IR invalide")
            state = request("system.get_health").get("modules", {}).get("infrared", {})
            require(state.get("initialized") and state.get("rx_gpio") == 13 and state.get("receiving") is False,
                    "Initialisation ou arrêt de l’IR RX non confirmé")
            return {"initialized": True, "rx_gpio": 13, "bounded_window_ms": 50, "stopped": True}
        report.check("infrared.rx_driver", ir_rx)
        if test_ir_tx:
            def ir_tx():
                # A diagnostic output sequence, never represented as received
                # data and never saved to the user's capture library.
                capture = Capture(ToolKind.INFRARED, "OSYN TX self-test", {"pulses_us": [200, 200, 200], "carrier_hz": 38000, "truncated": False})
                pico.transmit(capture, context, confirmed=True)
                state = request("system.get_health").get("modules", {}).get("infrared", {})
                require(state.get("pwm_active") is False and state.get("tx_level") == 0 and state.get("tx_gpio") == 14,
                        "Arrêt IR TX / GP14 non confirmé")
                return {"acknowledged": True, "tx_gpio": 14, "pwm_off": True, "duration_us": 600}
            report.check("infrared.tx_cleanup", ir_tx)

        def ibutton():
            result = request("ibutton.read")
            require(result.get("status") in {"idle", "read"}, "État de la sonde invalide")
            state = request("system.get_health").get("modules", {}).get("ibutton", {})
            require(state.get("initialized") and state.get("data_gpio") == 15, "Pilote 1-Wire non initialisé")
            return {"initialized": True, "data_gpio": 15, "state": result["status"]}
        report.check("ibutton.driver", ibutton)
        report.check("subghz.identity", lambda: pico.check_radio(context))
        def radio_rx():
            result = request("subghz.capture", {"duration_ms": 50})
            require(result.get("frequency_hz") == 433920000, "Profil radio inattendu")
            state = request("system.get_health").get("modules", {}).get("cc1101_433", {})
            require(state.get("receiving") is False and state.get("transmitting") is False and state.get("cs_high") is True and state.get("current_marcstate") == 1,
                    "Arrêt de la radio non confirmé")
            return {"frequency_hz": 433920000, "bounded_window_ms": 50, "stopped": True}
        report.check("subghz.rx_cleanup", radio_rx)

    report.check("proxmark.communication", lambda: proxmark.probe(context))
    def detection_boundary():
        try:
            capture = proxmark.capture(ToolKind.RFID, context, band="hf_search")
            return {"command_completed": True, "technology": capture.protocol, "card_identifier_omitted": True}
        except Exception as error:
            if getattr(error, "code", None) == "NO_CARD":
                return {"command_completed": True, "state": "no_card"}
            raise
    report.check("proxmark.hf_command", detection_boundary)
    report.check("proxmark.lf_command", lambda: proxmark.probe_lf(context))

    def library():
        # Exercise a disposable database in the real library directory. Do not
        # insert diagnostic/fake captures into the user's actual collection.
        parent = Path(library_path).expanduser().parent
        parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".osyn-preflight-", dir=parent) as folder:
            store = CaptureStore(Path(folder) / "captures.sqlite")
            sample = Capture(ToolKind.RFID, "self-test", {"data": "synthetic"})
            store.save(sample)
            require(store.load(sample.identifier) == sample, "Capture altérée après relecture")
            require(len(store.list()) == 1, "Index de bibliothèque invalide")
        return {"directory_writable": True, "roundtrip": True, "temporary_data_removed": True}
    report.check("captures.storage", library)
    def ownership():
        require(micro.transport_ownership.snapshot() == {}, "Un propriétaire de transport n’a pas libéré son port")
        return {"released": True}
    report.check("transports.ownership", ownership)
    report.checks.append({"check": "subghz.e07", "status": "NOT INSTALLED", "details": {"message": "Aucun pilote ni module E07 installé"}})
    for name, message in (("infrared.remote_capture", "Télécommande réelle, décodage, sauvegarde et effet du renvoi."),
                          ("ibutton.token", "Token réel pour confirmer le contact et le ROM."),
                          ("rfid.card", "Carte autorisée pour confirmer lecture et secteurs."),
                          ("lf.tag", "Badge LF pour confirmer protocole et identifiant."),
                          ("restore.target", "Cible compatible et confirmation explicite pour écriture puis relecture ; aucune écriture durant le preflight."),
                          ("subghz.signal", "Signal radio réel compatible avec le profil 433,92 MHz OOK.")):
        report.stimulus(name, message)
    return report.to_dict()
