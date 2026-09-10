PROTOCOL_NAME = "osyn-pico"
PROTOCOL_VERSION = 1
FIRMWARE_VERSION = "1.6.0"
MAX_MESSAGE_BYTES = 16_384
MAX_IDENTIFIER_CHARS = 128
MAX_COMMAND_CHARS = 128

SYSTEM_PING = "system.ping"
SYSTEM_GET_INFO = "system.get_info"
SYSTEM_GET_HEALTH = "system.get_health"
SYSTEM_GET_CAPABILITIES = "system.get_capabilities"
SYSTEM_REBOOT = "system.reboot"
LED_GET = "led.get"
LED_SET = "led.set"
LED_BLINK = "led.blink"
BUZZER_TONE = "buzzer.tone"
BUZZER_PIN = 22
BUZZER_MIN_HZ = 1400
BUZZER_MAX_HZ = 5000
BUZZER_MIN_MS = 10
BUZZER_MAX_MS = 100

COMMANDS = (
    SYSTEM_PING,
    SYSTEM_GET_INFO,
    SYSTEM_GET_HEALTH,
    SYSTEM_GET_CAPABILITIES,
    SYSTEM_REBOOT,
    LED_GET,
    LED_SET,
    LED_BLINK,
    BUZZER_TONE,
    "ir.observe", "subghz.observe", "ir.capture", "ir.transmit", "ibutton.read",
    "ibutton.read_page", "ibutton.write_page", "subghz.check",
    "subghz.capture", "subghz.transmit", "tools.stop",
)

CAPABILITIES = ("system", "status_led", "buzzer", "ir_rx", "ir_tx", "ibutton", "cc1101_433", "ibutton_memory", "passive_observers")

MESSAGE_FIELDS = frozenset(
    ("protocol", "version", "id", "type", "command", "payload", "ok", "error")
)
