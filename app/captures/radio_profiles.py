"""Narrowband watch descriptions, independent of a concrete radio driver.

A profile is configuration, never proof of an installed/operational receiver.
Survey implementations must suspend hopping while a frame is being captured.
"""
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class WatchProfile:
    receiver: str
    band: str
    frequency_hz: int
    modulation: str = "OOK"

    def __post_init__(self):
        if type(self.frequency_hz) is not int or not 300000000 <= self.frequency_hz <= 1000000000:
            raise ValueError("fréquence de réception hors limites")
        if self.modulation not in {"OOK", "2-FSK", "GFSK"}:
            raise ValueError("modulation non prise en charge")


WATCH_433 = WatchProfile("cc1101_433", "433 MHz", 433920000)
