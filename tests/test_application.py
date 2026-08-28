import unittest

from app.application import OSYNApplication
from app.configuration import OSYNConfig
from modules.base import ModuleReport, ModuleStatus, OSYNModule
from modules.registry import ModuleRegistry


class ApplicationModule(OSYNModule):
    def __init__(self, identifier: str, status: ModuleStatus) -> None:
        super().__init__(identifier, identifier.title(), "Module applicatif de test")
        self.status = status

    def diagnose(self) -> ModuleReport:
        return self.report(self.status)


def fake_system_info():
    return {
        "Hostname": "osyn-test",
        "Python": "3.13.5",
        "Systeme": "Test OS",
        "Machine": "armv7l",
    }


def fake_system_health():
    return {
        "temperature": "indisponible",
        "throttled": "indisponible",
        "disk_free_gb": 42.0,
        "ram_total_mb": None,
        "ram_available_mb": None,
    }


class ApplicationTests(unittest.TestCase):
    def build_application(self, registry=None, info=fake_system_info, health=fake_system_health):
        return OSYNApplication(
            OSYNConfig(device_name="OSYN-TEST"),
            registry=registry,
            system_info_provider=info,
            system_health_provider=health,
        )

    def test_status_aggregates_system_health_and_module_counts(self):
        registry = ModuleRegistry(
            (
                ApplicationModule("ready", ModuleStatus.AVAILABLE),
                ApplicationModule("off", ModuleStatus.DISABLED),
            )
        )

        status = self.build_application(registry).status()

        self.assertEqual(status["application"]["device_name"], "OSYN-TEST")
        self.assertEqual(status["system"]["Machine"], "armv7l")
        self.assertEqual(status["health"]["disk_free_gb"], 42.0)
        self.assertEqual(status["modules"]["total"], 2)
        self.assertEqual(status["modules"]["by_status"]["AVAILABLE"], 1)

    def test_empty_injected_registry_is_preserved(self):
        status = self.build_application(ModuleRegistry()).status()

        self.assertEqual(status["modules"]["total"], 0)

    def test_modules_returns_full_reports(self):
        registry = ModuleRegistry(
            (ApplicationModule("future", ModuleStatus.UNAVAILABLE),)
        )

        payload = self.build_application(registry).modules()

        self.assertEqual(payload["modules"][0]["identifier"], "future")
        self.assertEqual(payload["modules"][0]["status"], "UNAVAILABLE")

    def test_provider_exception_is_controlled(self):
        def failing_provider():
            raise OSError("ressource absente")

        with self.assertLogs("osyn.application", level="ERROR"):
            payload = self.build_application(
                ModuleRegistry(), info=failing_provider
            ).status()

        self.assertEqual(payload["system"]["error"]["type"], "OSError")
        self.assertIn("ressource absente", payload["system"]["error"]["message"])
        self.assertEqual(payload["application"]["status"], "ERROR")

    def test_doctor_is_error_when_a_module_is_in_error(self):
        registry = ModuleRegistry(
            (ApplicationModule("broken", ModuleStatus.ERROR),)
        )

        payload = self.build_application(registry).doctor()

        self.assertEqual(payload["overall_status"], "ERROR")
        self.assertEqual(payload["module_summary"]["by_status"]["ERROR"], 1)

    def test_unavailable_hardware_does_not_mark_core_as_error(self):
        registry = ModuleRegistry(
            (ApplicationModule("absent", ModuleStatus.UNAVAILABLE),)
        )

        payload = self.build_application(registry).doctor()

        self.assertEqual(payload["overall_status"], "AVAILABLE")

    def test_effective_config_contains_no_source_path(self):
        config = self.build_application(ModuleRegistry()).effective_config()

        self.assertNotIn("source_path", config)
        self.assertNotIn("secret", str(config).lower())

    def test_doctor_includes_runtime_and_storage_health(self):
        runtime_health = lambda: {
            "status": "AVAILABLE",
            "storage": {"status": "AVAILABLE", "backend": "memory"},
            "simulation": {"enabled": False},
        }
        application = OSYNApplication(
            OSYNConfig(),
            registry=ModuleRegistry(),
            system_info_provider=fake_system_info,
            system_health_provider=fake_system_health,
            runtime_health_provider=runtime_health,
        )

        payload = application.doctor()

        self.assertEqual(payload["runtime"]["storage"]["backend"], "memory")
        self.assertEqual(payload["overall_status"], "AVAILABLE")

    def test_runtime_health_error_marks_doctor_as_error(self):
        application = OSYNApplication(
            OSYNConfig(),
            registry=ModuleRegistry(),
            system_info_provider=fake_system_info,
            system_health_provider=fake_system_health,
            runtime_health_provider=lambda: {"status": "ERROR"},
        )

        self.assertEqual(application.doctor()["overall_status"], "ERROR")


if __name__ == "__main__":
    unittest.main()
