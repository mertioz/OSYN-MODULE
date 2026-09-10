"""Configured V1 wiring is user-validated; firmware support comes from handshake."""
from dataclasses import dataclass
from typing import Mapping


@dataclass(frozen=True, slots=True)
class PicoModule:
    identifier: str
    name: str
    purpose: str
    interface: str
    wiring: str
    capability: str
    configured: bool = True
    measurable: bool = False


V1_MODULES = (
    PicoModule("system", "Système", "Dialogue entre le Pi et le Pico.", "USB · osyn-pico v1", "USB", "system", measurable=True),
    PicoModule("status_led", "LED de statut", "Tester le contrôleur avec un clignotement.", "LED intégrée", "LED (Pico 2 W)", "status_led"),
    PicoModule("buzzer", "Buzzer", "Retour sonore des boutons tactiles.", "PWM · 3,3 V", "GP22 (29) → 1 kΩ → base 2N2222 ; émetteur GND ; collecteur buzzer − ; 3,3 V → 100 Ω → buzzer +", "buzzer"),
    PicoModule("ir_rx", "Récepteur infrarouge", "Écouter le bouton d’une télécommande.", "Récepteur 38 kHz · alimentation 5 V", "OUT → 1 kΩ → GP13 (17), sans diviseur ; GND commun", "ir_rx"),
    PicoModule("ir_tx", "Émetteur infrarouge", "Renvoyer une capture vers votre équipement.", "PWM 38 kHz · module 5 V", "DAT → GP14 (19), sans diviseur ; GND commun", "ir_tx"),
    PicoModule("ibutton", "iButton / 1-Wire", "Lire le ROM et le CRC ; mémoire selon la famille du token.", "1-Wire · un token à la fois", "DATA → GP15 (20) ; pull-up 4,7 kΩ vers 3,3 V ; GND commun", "ibutton"),
    PicoModule("cc1101_433", "CC1101 · 433 MHz", "Écouter les impulsions radio à 433,92 MHz.", "SPI0 · 3,3 V uniquement · cristal 26 MHz", "MISO GP16 (21) · CS GP17 (22) · SCK GP18 (24) · MOSI GP19 (25) · GDO0 GP20 (26) · GDO2 GP21 (27)", "cc1101_433", measurable=True),
)


def module_views(mode: str, capabilities=(), health: Mapping | None = None) -> tuple[dict, ...]:
    ready = mode == "OSYN_CONTROLLER_READY"
    offline = mode == "OFFLINE"
    health = health or {}
    rows = []
    for module in V1_MODULES:
        supported = ready and module.capability in capabilities
        measured = dict(health.get(module.identifier, {}))
        if module.identifier == "ibutton":
            measured.update(memory_firmware_supported=ready and "ibutton_memory" in capabilities,
                            memory_families="DS1992 / DS1993 · cible réelle requise", rom_writable=False)
        state = "OFFLINE" if offline else "AVAILABLE" if supported else "UNAVAILABLE"
        label = "Pico débranché" if offline else "Firmware prêt" if supported else "Firmware à mettre à jour"
        if supported and measured.get("status") == "unavailable":
            state, label = "ERROR", "À vérifier"
        elif supported and measured.get("verified") is True:
            label = "SPI vérifié"
        rows.append({"id": module.identifier, "name": module.name, "purpose": module.purpose,
                     "interface": module.interface, "wiring": module.wiring,
                     "capability": module.capability, "configured": module.configured,
                     "firmware_supported": supported, "state": state, "detail": label,
                     "physical_state": ("SPI vérifié" if measured.get("verified") is True else
                                        "Non vérifié" if module.measurable else "Présence physique non mesurable"),
                     "diagnostics": dict(measured),
                     "frequency": "433,92 MHz · OOK · profil fixe" if module.identifier == "cc1101_433" else "38 kHz" if module.identifier.startswith("ir_") else ""})
    known = {module.capability for module in V1_MODULES}
    known.add("ibutton_memory")  # Additional operations of the same GP15 probe.
    known.add("passive_observers")  # Service capability, not an extra GPIO module.
    # Preserve additional real firmware declarations without inventing wiring.
    for capability in capabilities:
        if capability not in known:
            rows.append({"id": capability, "name": capability, "purpose": "Capacité déclarée par le firmware.",
                         "capability": capability, "configured": False, "firmware_supported": ready,
                         "state": "AVAILABLE" if ready else "OFFLINE", "detail": "Firmware déclaré",
                         "physical_state": "Non vérifié", "wiring": "Non documenté"})
    return tuple(rows)
