PROTOCOL_NAME = "osyn-pico"
PROTOCOL_VERSION = 1
FIRMWARE_VERSION = "1.0.0"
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

COMMANDS = (
    SYSTEM_PING,
    SYSTEM_GET_INFO,
    SYSTEM_GET_HEALTH,
    SYSTEM_GET_CAPABILITIES,
    SYSTEM_REBOOT,
    LED_GET,
    LED_SET,
    LED_BLINK,
)

CAPABILITIES = ("system", "status_led")

MESSAGE_FIELDS = frozenset(
    ("protocol", "version", "id", "type", "command", "payload", "ok", "error")
)
