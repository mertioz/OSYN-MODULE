import io
import tempfile
import unittest
import xml.etree.ElementTree as ET
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from provisioning.raspberry_pi import (
    PROFILE_END,
    PROFILE_START,
    SYSTEM_PACKAGES,
    ApplianceSettings,
    HostInfo,
    ProvisioningError,
    _content_hash,
    _modified_managed_files,
    _parse_os_release,
    build_managed_files,
    install_commands,
    main,
    render_labwc_config,
    render_plan,
    validate_supported_host,
)


def settings(**overrides):
    values = {
        "user": "osyn",
        "home": "/home/osyn",
        "project_dir": "/home/osyn/OSYN-MODULE",
        "venv_dir": "/home/osyn/OSYN-MODULE/.venv",
        "login_profile": "/home/osyn/.profile",
        "refresh_ms": 2_000,
    }
    values.update(overrides)
    return ApplianceSettings(**values)


class ApplianceSettingsTests(unittest.TestCase):
    def test_accepts_normal_user_owned_layout(self):
        current = settings()

        self.assertEqual(current.labwc_dir.as_posix(), "/home/osyn/.config/labwc")
        self.assertEqual(
            current.systemd_user_dir.as_posix(),
            "/home/osyn/.config/systemd/user",
        )

    def test_rejects_root_and_shell_metacharacters_in_user(self):
        for user in ("root", "Bad User", "osyn;reboot"):
            with self.subTest(user=user), self.assertRaises(ValueError):
                settings(user=user)

    def test_rejects_paths_outside_owned_scope(self):
        invalid = (
            {"project_dir": "/opt/OSYN-MODULE"},
            {"venv_dir": "/tmp/venv"},
            {"login_profile": "/etc/profile"},
            {"home": "/"},
        )
        for values in invalid:
            with self.subTest(values=values), self.assertRaises(ValueError):
                settings(**values)

    def test_rejects_relative_and_parent_traversal_paths(self):
        for project in ("OSYN-MODULE", "/home/osyn/../root/project"):
            with self.subTest(project=project), self.assertRaises(ValueError):
                settings(project_dir=project)

    def test_refresh_interval_is_bounded_like_the_ui(self):
        for value in (499, 60_001):
            with self.subTest(value=value), self.assertRaises(ValueError):
                settings(refresh_ms=value)


class ConfigurationGenerationTests(unittest.TestCase):
    def setUp(self):
        self.settings = settings()
        self.files = build_managed_files(
            self.settings,
            existing_profile="export EXISTING_SETTING=kept\n",
        )
        self.by_name = {Path(item.path).name: item for item in self.files}

    def test_generates_only_expected_user_files(self):
        self.assertEqual(len(self.files), 6)
        self.assertEqual(
            {Path(item.path).name for item in self.files},
            {
                ".profile",
                "start-labwc.sh",
                "autostart",
                "environment",
                "rc.xml",
                "osyn-ui.service",
            },
        )
        self.assertTrue(all(item.path.startswith("/home/osyn/") for item in self.files))

    def test_profile_preserves_user_content_and_guards_ssh(self):
        profile = self.by_name[".profile"].content

        self.assertIn("export EXISTING_SETTING=kept", profile)
        self.assertIn(PROFILE_START, profile)
        self.assertIn(PROFILE_END, profile)
        self.assertIn("SSH_CONNECTION", profile)
        self.assertIn('= "/dev/tty1"', profile)

    def test_profile_managed_block_is_idempotent(self):
        first = self.by_name[".profile"].content
        second = build_managed_files(
            self.settings,
            existing_profile=first,
        )[0].content

        self.assertEqual(second.count(PROFILE_START), 1)
        self.assertEqual(second.count(PROFILE_END), 1)
        self.assertEqual(second.count("export EXISTING_SETTING=kept"), 1)

    def test_labwc_session_is_bare_and_starts_user_service(self):
        launcher = self.by_name["start-labwc.sh"].content
        autostart = self.by_name["autostart"].content

        self.assertIn("dbus-run-session -- /usr/bin/labwc", launcher)
        self.assertIn("systemctl --user start osyn-ui.service", autostart)
        self.assertIn("import-environment DISPLAY WAYLAND_DISPLAY", autostart)
        for desktop_component in ("pcmanfm", "wf-panel", "chromium", "lxsession"):
            self.assertNotIn(desktop_component, autostart)

    def test_labwc_config_is_valid_xml_and_touch_oriented(self):
        root = ET.fromstring(render_labwc_config())

        self.assertEqual(root.tag, "labwc_config")
        self.assertEqual(root.findtext("./core/reuseOutputMode"), "yes")
        self.assertEqual(root.find("./touch").attrib["mouseEmulation"], "yes")
        rule = root.find("./windowRules/windowRule")
        self.assertEqual(rule.attrib["serverDecoration"], "no")
        self.assertEqual(rule.attrib["fixedPosition"], "yes")

    def test_production_cursor_is_minimal(self):
        environment = self.by_name["environment"].content

        self.assertIn("XCURSOR_SIZE=1", environment)

    def test_ui_service_uses_venv_workdir_and_bounded_recovery(self):
        service = self.by_name["osyn-ui.service"].content

        self.assertIn('WorkingDirectory="/home/osyn/OSYN-MODULE"', service)
        self.assertIn(
            'ExecStart="/home/osyn/OSYN-MODULE/.venv/bin/python" '
            "-m app.main ui --fullscreen --hide-cursor --refresh-ms 2000",
            service,
        )
        self.assertIn("Restart=on-failure", service)
        self.assertIn("RestartSec=10s", service)
        self.assertIn("StartLimitBurst=4", service)
        self.assertIn("StartLimitIntervalSec=120", service)
        self.assertNotIn("--simulation", service)

    def test_system_packages_are_minimal_and_do_not_install_a_desktop(self):
        self.assertIn("python3-tk", SYSTEM_PACKAGES)
        self.assertIn("labwc", SYSTEM_PACKAGES)
        self.assertIn("xwayland", SYSTEM_PACKAGES)
        for heavy in ("rpd-wayland-core", "lightdm", "chromium", "wayfire"):
            self.assertNotIn(heavy, SYSTEM_PACKAGES)

    def test_install_commands_use_apt_venv_and_official_console_autologin(self):
        commands = install_commands(self.settings)

        self.assertEqual(commands[0], ("apt-get", "update"))
        self.assertEqual(commands[-1][-4:], ("raspi-config", "nonint", "do_boot_behaviour", "B2"))
        self.assertIn("SUDO_USER=osyn", commands[-1])
        self.assertIn(("--no-install-recommends"), commands[1])
        self.assertIn("HOME=/home/osyn", commands[2])
        self.assertIn("HOME=/home/osyn", commands[3])
        self.assertIn("/home/osyn/OSYN-MODULE/.venv", commands[2])
        self.assertIn("/home/osyn/OSYN-MODULE/requirements.txt", commands[3])
        tokens = {token for command in commands for token in command}
        self.assertTrue({"reboot", "shutdown", "poweroff"}.isdisjoint(tokens))
        self.assertNotIn("--simulation", tokens)

    def test_plan_is_complete_and_explicitly_non_rebooting(self):
        plan = render_plan(self.settings, self.files)

        self.assertIn("Simulation  : desactivee", plan)
        self.assertIn("Reboot      : jamais lance", plan)
        self.assertIn("SSH         : doit etre actif", plan)
        self.assertIn("maximum 4 demarrages/120 s", plan)
        self.assertIn("contenu existant preserve, non affiche", plan)
        self.assertNotIn("EXISTING_SETTING", plan)
        for item in self.files:
            self.assertIn(item.path, plan)


class HostValidationTests(unittest.TestCase):
    def test_parses_os_release_without_executing_commands(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "os-release"
            path.write_text(
                'ID=raspbian\nPRETTY_NAME="Raspberry Pi OS 13 (trixie)"\n',
                encoding="utf-8",
            )

            values = _parse_os_release(path)

        self.assertEqual(values["ID"], "raspbian")
        self.assertEqual(values["PRETTY_NAME"], "Raspberry Pi OS 13 (trixie)")

    def test_supported_host_requires_pi_os_model_and_arm(self):
        supported = HostInfo(
            os_id="raspbian",
            os_name="Raspberry Pi OS",
            architecture="armv7l",
            model="Raspberry Pi 3 Model A Plus Rev 1.0",
        )

        self.assertTrue(supported.supported)
        validate_supported_host(supported)

    def test_unsupported_hosts_are_rejected(self):
        hosts = (
            HostInfo("debian", "Debian", "armv7l", "Raspberry Pi 3"),
            HostInfo("raspbian", "Raspberry Pi OS", "x86_64", "Raspberry Pi 3"),
            HostInfo("raspbian", "Raspberry Pi OS", "armv7l", "Generic PC"),
        )
        for host in hosts:
            with self.subTest(host=host), self.assertRaises(ProvisioningError):
                validate_supported_host(host)


class RollbackSafetyTests(unittest.TestCase):
    def test_unchanged_managed_file_is_safe_to_restore(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "managed.conf"
            target.write_bytes(b"installed\n")
            snapshots = (
                {
                    "path": str(target),
                    "installed_sha256": _content_hash(b"installed\n"),
                },
            )

            self.assertEqual(_modified_managed_files(snapshots), [])

    def test_modified_managed_file_is_detected_before_rollback(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "managed.conf"
            target.write_bytes(b"user change\n")
            snapshots = (
                {
                    "path": str(target),
                    "installed_sha256": _content_hash(b"installed\n"),
                },
            )

            self.assertEqual(_modified_managed_files(snapshots), [str(target)])


class ProvisioningCLITests(unittest.TestCase):
    def run_cli(self, *arguments):
        stdout = io.StringIO()
        stderr = io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = main(arguments)
        return code, stdout.getvalue(), stderr.getvalue()

    def test_plan_runs_without_root_or_side_effects(self):
        code, output, error = self.run_cli(
            "plan",
            "--user",
            "osyn",
            "--home",
            "/home/osyn",
            "--project-dir",
            "/home/osyn/OSYN-MODULE",
            "--venv-dir",
            "/home/osyn/OSYN-MODULE/.venv",
        )

        self.assertEqual(code, 0)
        self.assertIn("OSYN RASPBERRY PI APPLIANCE PLAN", output)
        self.assertEqual(error, "")

    @patch("provisioning.raspberry_pi._require_root", side_effect=ProvisioningError("sudo requis"))
    def test_install_failure_is_controlled(self, _require_root):
        code, output, error = self.run_cli(
            "install",
            "--user",
            "osyn",
            "--home",
            "/home/osyn",
            "--project-dir",
            "/home/osyn/OSYN-MODULE",
            "--venv-dir",
            "/home/osyn/OSYN-MODULE/.venv",
            "--yes",
        )

        self.assertEqual(code, 2)
        self.assertEqual(output, "")
        self.assertIn("sudo requis", error)


if __name__ == "__main__":
    unittest.main()
