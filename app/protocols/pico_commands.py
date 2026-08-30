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


PICO_V1_COMMANDS = tuple(command.value for command in PicoCommand)
PICO_V1_CAPABILITIES = ("system", "status_led")
