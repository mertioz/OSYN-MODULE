"""Passive power-source inspection for the OSYN appliance shell."""

from app.power.battery import BatteryStatus, read_battery_status

__all__ = ["BatteryStatus", "read_battery_status"]
