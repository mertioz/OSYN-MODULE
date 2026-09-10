from enum import Enum


class PicoCommand(str, Enum):
    SYSTEM_PING = "system.ping"
    SYSTEM_GET_INFO = "system.get_info"
    SYSTEM_GET_HEALTH = "system.get_health"
    SYSTEM_GET_CAPABILITIES = "system.get_capabilities"
    SYSTEM_REBOOT = "system.reboot"
    LED_GET = "led.get"
    LED_SET = "led.set"
    LED_BLINK = "led.blink"
    BUZZER_TONE = "buzzer.tone"
    IR_OBSERVE = "ir.observe"
    SUBGHZ_OBSERVE = "subghz.observe"
    IR_CAPTURE = "ir.capture"
    IR_TRANSMIT = "ir.transmit"
    IBUTTON_READ = "ibutton.read"
    IBUTTON_READ_PAGE = "ibutton.read_page"
    IBUTTON_WRITE_PAGE = "ibutton.write_page"
    SUBGHZ_CHECK = "subghz.check"
    SUBGHZ_CAPTURE = "subghz.capture"
    SUBGHZ_TRANSMIT = "subghz.transmit"
    TOOLS_STOP = "tools.stop"


PICO_V1_COMMANDS = tuple(command.value for command in PicoCommand)
PICO_V1_CAPABILITIES = ("system", "status_led", "buzzer", "ir_rx", "ir_tx", "ibutton", "cc1101_433", "ibutton_memory", "passive_observers")


def validate_buzzer_tone(frequency_hz: int, duration_ms: int) -> dict[str, int]:
    if type(frequency_hz) is not int or not 2000 <= frequency_hz <= 5000:
        raise ValueError("fréquence du buzzer attendue entre 2000 et 5000 Hz")
    if type(duration_ms) is not int or not 10 <= duration_ms <= 100:
        raise ValueError("durée du buzzer attendue entre 10 et 100 ms")
    return {"frequency_hz": frequency_hz, "duration_ms": duration_ms}
