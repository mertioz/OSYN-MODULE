import unittest
from unittest.mock import Mock

from app.application import OSYNApplication
from app.configuration import HardwareSettings, OSYNConfig
from app.hardware.inventory import (
    HardwareDiscoveryIssue,
    HardwareInventory,
    SerialDevice,
)
from app.hardware.matching import DeviceMatcher
from modules.base import ModuleStatus


PICO_DEVICE = SerialDevice(
    device="COM7",
    description="Configured test candidate",
    vid=0x1234,
    pid=0x5678,
)


def inventory(devices=(), errors=(), enabled=True):
    return HardwareInventory(
        discovered_at="2026-08-28T12:30:00Z",
        platform="TestOS",
        discovery_enabled=enabled,
        serial_devices=tuple(devices),
        errors=tuple(errors),
    )


def config(pico=False, proxmark=False, profiles=None):
    return OSYNConfig(
        modules={
            "pico": pico,
            "proxmark": proxmark,
            "subghz": False,
            "infrared": False,
            "ibutton": False,
        },
        hardware=HardwareSettings(
            profiles=profiles
            or {"pico": DeviceMatcher(), "proxmark": DeviceMatcher()}
        ),
    )


class HardwareApplicationTests(unittest.TestCase):
    def test_disabled_pico_stays_disabled_even_with_candidate(self):
        application = OSYNApplication(
            config(profiles={
                "pico": DeviceMatcher(vid=0x1234),
                "proxmark": DeviceMatcher(),
            }),
            hardware_inventory=inventory((PICO_DEVICE,)),
        )

        report = application.registry.refresh("pico")

        self.assertIs(report.status, ModuleStatus.DISABLED)

    def test_enabled_pico_without_candidate_is_unavailable(self):
        application = OSYNApplication(
            config(pico=True),
            hardware_inventory=inventory(),
        )

        report = application.registry.refresh("pico")

        self.assertIs(report.status, ModuleStatus.UNAVAILABLE)

    def test_pico_candidate_is_unknown_until_driver_handshake(self):
        application = OSYNApplication(
            config(
                pico=True,
                profiles={
                    "pico": DeviceMatcher(vid=0x1234, pid=0x5678),
                    "proxmark": DeviceMatcher(),
                },
            ),
            hardware_inventory=inventory((PICO_DEVICE,)),
        )

        report = application.registry.refresh("pico")

        self.assertIs(report.status, ModuleStatus.UNKNOWN)
        self.assertEqual(report.metadata["candidate_count"], 1)
        self.assertEqual(report.metadata["validation"], "driver_handshake_required")
        self.assertIsNot(report.status, ModuleStatus.AVAILABLE)

    def test_proxmark_candidate_is_never_available(self):
        application = OSYNApplication(
            config(
                proxmark=True,
                profiles={
                    "pico": DeviceMatcher(),
                    "proxmark": DeviceMatcher(description="configured test"),
                },
            ),
            hardware_inventory=inventory((PICO_DEVICE,)),
        )

        report = application.registry.refresh("proxmark")

        self.assertIs(report.status, ModuleStatus.UNKNOWN)
        self.assertIsNot(report.status, ModuleStatus.AVAILABLE)

    def test_enabled_proxmark_without_candidate_is_unavailable(self):
        application = OSYNApplication(
            config(proxmark=True),
            hardware_inventory=inventory(),
        )

        report = application.registry.refresh("proxmark")

        self.assertIs(report.status, ModuleStatus.UNAVAILABLE)

    def test_enabled_pico_with_disabled_discovery_is_unavailable(self):
        application = OSYNApplication(
            config(pico=True),
            hardware_inventory=inventory(enabled=False),
        )

        report = application.registry.refresh("pico")

        self.assertIs(report.status, ModuleStatus.UNAVAILABLE)
        self.assertIn("desactivee", report.message)

    def test_empty_profiles_avoid_false_positive(self):
        application = OSYNApplication(
            config(pico=True, proxmark=True),
            hardware_inventory=inventory((PICO_DEVICE,)),
        )

        reports = application.registry.refresh_all()

        self.assertNotIn(ModuleStatus.AVAILABLE, [report.status for report in reports])
        self.assertEqual(application.hardware()["summary"]["candidate_matches"], 0)

    def test_hardware_payload_counts_ports_and_candidates(self):
        application = OSYNApplication(
            config(profiles={
                "pico": DeviceMatcher(vid=0x1234),
                "proxmark": DeviceMatcher(),
            }),
            hardware_inventory=inventory((PICO_DEVICE,)),
        )

        payload = application.hardware()

        self.assertEqual(payload["summary"]["serial_ports"], 1)
        self.assertEqual(payload["summary"]["candidate_matches"], 1)
        self.assertEqual(payload["summary"]["validated_devices"], 0)

    def test_doctor_includes_non_fatal_discovery_errors(self):
        issue = HardwareDiscoveryIssue("pyserial", "OSError", "test")
        application = OSYNApplication(
            config(),
            hardware_inventory=inventory(errors=(issue,)),
        )

        payload = application.doctor()

        self.assertEqual(payload["overall_status"], "AVAILABLE")
        self.assertEqual(payload["hardware"]["inventory"]["errors"][0]["message"], "test")

    def test_discovery_is_cached_for_one_application_run(self):
        discovery = Mock()
        discovery.discover.return_value = inventory((PICO_DEVICE,))
        application = OSYNApplication(config(), hardware_discovery=discovery)

        application.hardware()
        application.hardware()
        application.modules()

        discovery.discover.assert_called_once_with(enabled=True)


if __name__ == "__main__":
    unittest.main()
