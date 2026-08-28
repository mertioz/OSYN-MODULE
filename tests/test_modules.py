import unittest

from modules.base import ModuleReport, ModuleStatus, OSYNModule
from modules.placeholders import (
    DEFAULT_MODULES,
    ModuleDefinition,
    PlaceholderModule,
    build_default_registry,
)
from modules.registry import DuplicateModuleError, ModuleRegistry


class StaticModule(OSYNModule):
    def __init__(
        self,
        identifier: str = "test",
        status: ModuleStatus = ModuleStatus.AVAILABLE,
    ) -> None:
        super().__init__(identifier, "Module test", "Module utilise par les tests")
        self.status = status

    def diagnose(self) -> ModuleReport:
        return self.report(
            self.status,
            message="diagnostic termine",
            metadata={"source": "fake"},
        )


class FailingModule(StaticModule):
    def diagnose(self) -> ModuleReport:
        raise RuntimeError("panne simulee")


class InvalidReportModule(StaticModule):
    def diagnose(self):
        return None


class ModuleModelTests(unittest.TestCase):
    def test_status_values_are_explicit_strings(self):
        self.assertEqual(
            [status.value for status in ModuleStatus],
            ["AVAILABLE", "UNAVAILABLE", "DISABLED", "ERROR", "UNKNOWN"],
        )

    def test_report_is_serializable(self):
        report = StaticModule().diagnose()

        self.assertEqual(
            report.to_dict(),
            {
                "identifier": "test",
                "display_name": "Module test",
                "description": "Module utilise par les tests",
                "status": "AVAILABLE",
                "message": "diagnostic termine",
                "metadata": {"source": "fake"},
            },
        )

    def test_report_copies_metadata(self):
        metadata = {"port": "fake"}
        report = ModuleReport(
            "test", "Test", "Description", ModuleStatus.UNKNOWN, metadata=metadata
        )

        metadata["port"] = "changed"
        self.assertEqual(report.metadata["port"], "fake")

    def test_module_rejects_empty_identity_fields(self):
        with self.assertRaises(ValueError):
            StaticModule(identifier=" ")


class ModuleRegistryTests(unittest.TestCase):
    def test_registers_and_retrieves_a_module(self):
        module = StaticModule()
        registry = ModuleRegistry()

        registry.register(module)

        self.assertIs(registry.get("test"), module)
        self.assertEqual(registry.all(), (module,))
        self.assertEqual(len(registry), 1)

    def test_preserves_registration_order(self):
        registry = ModuleRegistry((StaticModule("first"), StaticModule("second")))

        self.assertEqual(
            [module.identifier for module in registry.all()],
            ["first", "second"],
        )

    def test_rejects_duplicate_identifiers(self):
        registry = ModuleRegistry((StaticModule(),))

        with self.assertRaisesRegex(DuplicateModuleError, "deja enregistre"):
            registry.register(StaticModule())

    def test_unknown_identifier_has_a_clear_error(self):
        with self.assertRaisesRegex(KeyError, "Module inconnu"):
            ModuleRegistry().get("missing")

    def test_refresh_returns_normal_report(self):
        registry = ModuleRegistry((StaticModule(),))

        report = registry.refresh("test")

        self.assertIs(report.status, ModuleStatus.AVAILABLE)
        self.assertEqual(report.metadata, {"source": "fake"})

    def test_exception_becomes_error_report(self):
        registry = ModuleRegistry((FailingModule("broken"),))

        with self.assertLogs("osyn.modules", level="ERROR"):
            report = registry.refresh("broken")

        self.assertIs(report.status, ModuleStatus.ERROR)
        self.assertIn("RuntimeError: panne simulee", report.message)

    def test_invalid_driver_result_becomes_error_report(self):
        registry = ModuleRegistry((InvalidReportModule("invalid"),))

        with self.assertLogs("osyn.modules", level="ERROR"):
            report = registry.refresh("invalid")

        self.assertIs(report.status, ModuleStatus.ERROR)
        self.assertIn("TypeError", report.message)

    def test_one_exception_does_not_stop_other_modules(self):
        registry = ModuleRegistry(
            (FailingModule("broken"), StaticModule("working"))
        )

        with self.assertLogs("osyn.modules", level="ERROR"):
            reports = registry.refresh_all()

        self.assertEqual(
            [report.status for report in reports],
            [ModuleStatus.ERROR, ModuleStatus.AVAILABLE],
        )

    def test_states_refreshes_every_module(self):
        registry = ModuleRegistry(
            (
                StaticModule("available", ModuleStatus.AVAILABLE),
                StaticModule("unavailable", ModuleStatus.UNAVAILABLE),
            )
        )

        self.assertEqual(
            registry.states(),
            {
                "available": ModuleStatus.AVAILABLE,
                "unavailable": ModuleStatus.UNAVAILABLE,
            },
        )


class PlaceholderModuleTests(unittest.TestCase):
    def test_default_registry_contains_expected_subsystems(self):
        registry = build_default_registry({})

        self.assertEqual(
            [module.identifier for module in registry.all()],
            [definition.identifier for definition in DEFAULT_MODULES],
        )
        self.assertTrue(
            all(
                report.status is ModuleStatus.DISABLED
                for report in registry.refresh_all()
            )
        )

    def test_enabled_placeholder_is_unavailable_not_available(self):
        module = PlaceholderModule(
            ModuleDefinition("future", "Future", "Pilote futur"), enabled=True
        )

        report = module.diagnose()

        self.assertIs(report.status, ModuleStatus.UNAVAILABLE)
        self.assertIn("Aucun pilote", report.message)

    def test_disabled_placeholder_reports_configuration_reason(self):
        module = PlaceholderModule(
            ModuleDefinition("future", "Future", "Pilote futur"), enabled=False
        )

        report = module.diagnose()

        self.assertIs(report.status, ModuleStatus.DISABLED)
        self.assertIn("configuration", report.message)


if __name__ == "__main__":
    unittest.main()
