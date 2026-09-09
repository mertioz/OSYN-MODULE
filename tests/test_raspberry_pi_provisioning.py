import base64
import copy
import io
import subprocess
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
    _reload_user_systemd,
    _updated_repair_state,
    _verify_user_unit,
    build_managed_files,
    install_commands,
    main,
    repair,
    render_labwc_config,
    render_plan,
    validate_supported_host,
)


def settings(**overrides):
    values = {
        "user": "osyn",
        "home": "/home/osyn",
        "project_dir": "/home/osyn/osyn",
        "venv_dir": "/home/osyn/osyn/.venv",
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
        for project in (
            "OSYN-MODULE",
            "/home/osyn/../root/project",
            "/home/osyn/OSYN MODULE",
        ):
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
        self.assertEqual(rule.attrib["identifier"], "OSYNAppliance")
        self.assertEqual(rule.attrib["type"], "normal")
        self.assertNotIn("title", rule.attrib)

    def test_production_cursor_is_minimal(self):
        environment = self.by_name["environment"].content

        self.assertIn("XCURSOR_SIZE=1", environment)

    def test_ui_service_uses_venv_workdir_and_bounded_recovery(self):
        service = self.by_name["osyn-ui.service"].content
        self.assertIn("--appliance", service)

        self.assertIn("WorkingDirectory=/home/osyn/osyn", service)
        self.assertNotIn('WorkingDirectory="', service)
        self.assertIn(
            'ExecStart="/home/osyn/osyn/.venv/bin/python" '
            "-m app.main ui --fullscreen --hide-cursor --refresh-ms 2000",
            service,
        )
        self.assertIn("Restart=on-failure", service)
        self.assertIn("RestartSec=10s", service)
        self.assertIn("StartLimitBurst=4", service)
        self.assertIn("StartLimitIntervalSec=120", service)
        self.assertNotIn("--simulation", service)

    def test_physical_checkout_workdir_is_emitted_as_absolute_unquoted_path(self):
        physical = settings(
            project_dir="/home/osyn/osyn",
            venv_dir="/home/osyn/osyn/.venv",
        )
        service = next(
            file.content
            for file in build_managed_files(physical)
            if file.path.endswith("osyn-ui.service")
        )

        self.assertIn("WorkingDirectory=/home/osyn/osyn\n", service)
        self.assertNotIn('WorkingDirectory="/home/osyn/osyn"', service)

    def test_system_packages_are_minimal_and_do_not_install_a_desktop(self):
        self.assertIn("python3-tk", SYSTEM_PACKAGES)
        self.assertIn("labwc", SYSTEM_PACKAGES)
        self.assertIn("xwayland", SYSTEM_PACKAGES)
        self.assertIn("network-manager", SYSTEM_PACKAGES)
        self.assertIn("bluez", SYSTEM_PACKAGES)
        self.assertIn("rfkill", SYSTEM_PACKAGES)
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
        self.assertIn("-i", commands[2])
        self.assertIn("-i", commands[3])
        self.assertIn("/home/osyn/osyn/.venv", commands[2])
        self.assertIn("/home/osyn/osyn/requirements.txt", commands[3])
        tokens = {token for command in commands for token in command}
        self.assertTrue({"reboot", "shutdown", "poweroff"}.isdisjoint(tokens))
        self.assertNotIn("--simulation", tokens)

    def test_plan_is_complete_and_explicitly_non_rebooting(self):
        plan = render_plan(self.settings, self.files)

        self.assertIn("Simulation  : desactivee", plan)
        self.assertIn("Reboot      : jamais lance", plan)
        self.assertIn("SSH         : doit etre actif", plan)
        self.assertIn("maximum 4 demarrages/120 s", plan)
        self.assertIn("systemd-analyze --user verify", plan)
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


class RepairTests(unittest.TestCase):
    def old_state(self):
        current_settings = settings()
        original_profile = b"export ORIGINAL_PROFILE=1\n"
        files = build_managed_files(
            current_settings,
            existing_profile=original_profile.decode(),
        )
        snapshots = []
        for file in files:
            installed = file.content
            if file.path.endswith("osyn-ui.service"):
                installed = installed.replace(
                    "WorkingDirectory=/home/osyn/osyn",
                    'WorkingDirectory="/home/osyn/osyn"',
                )
            snapshots.append(
                {
                    "path": file.path,
                    "existed": True,
                    "content": base64.b64encode(
                        original_profile
                        if file.path == current_settings.login_profile
                        else f"rollback:{Path(file.path).name}".encode()
                    ).decode("ascii"),
                    "mode": 0o644,
                    "uid": 1000,
                    "gid": 1000,
                    "installed_sha256": _content_hash(installed.encode()),
                }
            )
        state = {
            "version": 1,
            "status": "installed",
            "settings": {
                "user": current_settings.user,
                "home": current_settings.home,
                "project_dir": current_settings.project_dir,
                "venv_dir": current_settings.venv_dir,
                "login_profile": current_settings.login_profile,
                "refresh_ms": current_settings.refresh_ms,
            },
            "previous_boot_option": "B1",
            "files": snapshots,
        }
        return current_settings, files, state

    def test_repair_state_updates_hashes_without_changing_rollback_data(self):
        _current_settings, files, state = self.old_state()
        original = copy.deepcopy(state)

        updated = _updated_repair_state(state, files)

        self.assertEqual(updated["previous_boot_option"], "B1")
        self.assertEqual(
            [item["content"] for item in updated["files"]],
            [item["content"] for item in original["files"]],
        )
        self.assertEqual(
            [item["mode"] for item in updated["files"]],
            [item["mode"] for item in original["files"]],
        )
        self.assertEqual(state, original)
        service = next(
            item for item in updated["files"] if item["path"].endswith("osyn-ui.service")
        )
        generated = next(
            item for item in files if item.path.endswith("osyn-ui.service")
        )
        self.assertEqual(
            service["installed_sha256"],
            _content_hash(generated.content.encode()),
        )

    @patch("provisioning.raspberry_pi._write_state")
    @patch("provisioning.raspberry_pi._reload_user_systemd")
    @patch("provisioning.raspberry_pi._verify_user_unit")
    @patch("provisioning.raspberry_pi._write_managed_file")
    @patch("provisioning.raspberry_pi._snapshot_file")
    @patch("provisioning.raspberry_pi._modified_managed_files", return_value=[])
    @patch("provisioning.raspberry_pi._check_ssh")
    @patch("provisioning.raspberry_pi._check_project")
    @patch("provisioning.raspberry_pi._lookup_user", return_value=(1000, 1000, "/bin/bash"))
    @patch("provisioning.raspberry_pi.validate_supported_host")
    @patch("provisioning.raspberry_pi.detect_host")
    @patch("provisioning.raspberry_pi._require_root")
    @patch("provisioning.raspberry_pi._read_state")
    @patch("provisioning.raspberry_pi._managed_file_is_regular", return_value=True)
    @patch(
        "provisioning.raspberry_pi._profile_for_repair",
        return_value="export ORIGINAL_PROFILE=1\n",
    )
    def test_repair_upgrades_old_managed_unit_and_preserves_original_state(
        self,
        _profile_for_repair,
        _managed_file_is_regular,
        read_state,
        _require_root,
        _detect_host,
        _validate_host,
        _lookup_user,
        _check_project,
        _check_ssh,
        _modified,
        snapshot_file,
        write_managed,
        verify_unit,
        reload_systemd,
        write_state,
    ):
        _current_settings, _files, state = self.old_state()
        original = copy.deepcopy(state)
        read_state.return_value = state
        snapshot_file.side_effect = lambda path: {
            "path": str(path),
            "existed": True,
            "content": base64.b64encode(b"old managed unit").decode("ascii"),
            "mode": 0o644,
            "uid": 1000,
            "gid": 1000,
        }

        with redirect_stdout(io.StringIO()):
            repair(assume_yes=True, state_path=Path("/state.json"))

        _profile_for_repair.assert_called_once_with(state, settings())
        self.assertEqual(
            {
                call.args[0]
                for call in _managed_file_is_regular.call_args_list
            },
            {
                item["path"]
                for item in state["files"]
                if not item["path"].endswith("osyn-ui.service")
            },
        )
        write_managed.assert_called_once()
        repaired_file = write_managed.call_args.args[0]
        self.assertTrue(repaired_file.path.endswith("osyn-ui.service"))
        self.assertIn(
            "WorkingDirectory=/home/osyn/osyn",
            repaired_file.content,
        )
        verify_unit.assert_called_once_with(settings(), 1000)
        reload_systemd.assert_called_once_with(settings(), 1000)
        updated = write_state.call_args.args[0]
        self.assertEqual(updated["previous_boot_option"], "B1")
        self.assertEqual(
            [item["content"] for item in updated["files"]],
            [item["content"] for item in original["files"]],
        )
        self.assertEqual(state, original)

    def test_failed_repair_restores_old_managed_file_and_keeps_state(self):
        _current_settings, files, state = self.old_state()
        new_service = next(
            file.content for file in files if file.path.endswith("osyn-ui.service")
        )
        old_service = new_service.replace(
            "WorkingDirectory=/home/osyn/osyn",
            'WorkingDirectory="/home/osyn/osyn"',
        )
        previous_snapshot = {
            "path": "/home/osyn/.config/systemd/user/osyn-ui.service",
            "existed": True,
            "content": base64.b64encode(old_service.encode()).decode("ascii"),
            "mode": 0o644,
            "uid": 1000,
            "gid": 1000,
        }
        with (
            patch("provisioning.raspberry_pi._require_root"),
            patch("provisioning.raspberry_pi.detect_host"),
            patch("provisioning.raspberry_pi.validate_supported_host"),
            patch(
                "provisioning.raspberry_pi._lookup_user",
                return_value=(1000, 1000, "/bin/bash"),
            ),
            patch("provisioning.raspberry_pi._check_project"),
            patch("provisioning.raspberry_pi._check_ssh"),
            patch("provisioning.raspberry_pi._read_state", return_value=state),
            patch(
                "provisioning.raspberry_pi._modified_managed_files",
                return_value=[],
            ),
            patch(
                "provisioning.raspberry_pi._managed_file_is_regular",
                return_value=True,
            ) as managed_file_is_regular,
            patch(
                "provisioning.raspberry_pi._profile_for_repair",
                return_value="export ORIGINAL_PROFILE=1\n",
            ) as profile_for_repair,
            patch(
                "provisioning.raspberry_pi._snapshot_file",
                return_value=previous_snapshot,
            ),
            patch("provisioning.raspberry_pi._write_managed_file"),
            patch(
                "provisioning.raspberry_pi._verify_user_unit",
                side_effect=subprocess.CalledProcessError(1, "systemd-analyze"),
            ),
            patch("provisioning.raspberry_pi._restore_files") as restore_files,
            patch("provisioning.raspberry_pi._reload_user_systemd") as reload_systemd,
            patch("provisioning.raspberry_pi._write_state") as write_state,
            self.assertRaises(subprocess.CalledProcessError),
            redirect_stdout(io.StringIO()),
        ):
            repair(assume_yes=True, state_path=Path("/state.json"))

        profile_for_repair.assert_called_once_with(state, settings())
        self.assertEqual(
            {
                call.args[0]
                for call in managed_file_is_regular.call_args_list
            },
            {
                item["path"]
                for item in state["files"]
                if not item["path"].endswith("osyn-ui.service")
            },
        )
        restore_files.assert_called_once_with([previous_snapshot])
        reload_systemd.assert_called_once_with(settings(), 1000, check=False)
        write_state.assert_not_called()

    @patch("provisioning.raspberry_pi._run")
    def test_root_verification_builds_explicit_target_user_session(self, run):
        _verify_user_unit(settings(), 1000)

        command = run.call_args.args[0]
        self.assertEqual(
            command[:6],
            ("runuser", "--user", "osyn", "--", "/usr/bin/env", "-i"),
        )
        self.assertIn("HOME=/home/osyn", command)
        self.assertIn("USER=osyn", command)
        self.assertIn("LOGNAME=osyn", command)
        self.assertIn("XDG_CONFIG_HOME=/home/osyn/.config", command)
        self.assertIn("XDG_RUNTIME_DIR=/run/user/1000", command)
        self.assertIn(
            "DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus",
            command,
        )
        self.assertIn("systemd-analyze", command)
        self.assertIn("--user", command)
        self.assertIn("verify", command)
        self.assertIn("/home/osyn/.config/systemd/user/osyn-ui.service", command)
        self.assertFalse(any(value.startswith("SUDO_") for value in command))
        self.assertFalse(any(value.startswith("SSH_") for value in command))

    @patch("provisioning.raspberry_pi._run")
    def test_user_daemon_reload_uses_same_runtime_and_bus(self, run):
        _reload_user_systemd(settings(), 1000)

        command = run.call_args.args[0]
        self.assertIn("XDG_RUNTIME_DIR=/run/user/1000", command)
        self.assertIn(
            "DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus",
            command,
        )
        self.assertEqual(command[-3:], ("systemctl", "--user", "daemon-reload"))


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
            "/home/osyn/osyn",
            "--venv-dir",
            "/home/osyn/osyn/.venv",
        )

        self.assertEqual(code, 0)
        self.assertIn("OSYN RASPBERRY PI APPLIANCE PLAN", output)
        self.assertEqual(error, "")

    @patch("provisioning.raspberry_pi.repair")
    def test_repair_uses_existing_provisioning_state(self, repair_command):
        code, output, error = self.run_cli("repair", "--yes")

        self.assertEqual(code, 0)
        self.assertEqual(output, "")
        self.assertEqual(error, "")
        repair_command.assert_called_once_with(assume_yes=True)

    @patch("provisioning.raspberry_pi.repair")
    def test_repair_never_accepts_force(self, repair_command):
        code, output, error = self.run_cli("repair", "--force")

        self.assertEqual(code, 2)
        self.assertEqual(output, "")
        self.assertIn("--force est reserve", error)
        repair_command.assert_not_called()

    @patch("provisioning.raspberry_pi._require_root", side_effect=ProvisioningError("sudo requis"))
    def test_install_failure_is_controlled(self, _require_root):
        code, output, error = self.run_cli(
            "install",
            "--user",
            "osyn",
            "--home",
            "/home/osyn",
            "--project-dir",
            "/home/osyn/osyn",
            "--venv-dir",
            "/home/osyn/osyn/.venv",
            "--yes",
        )

        self.assertEqual(code, 2)
        self.assertEqual(output, "")
        self.assertIn("sudo requis", error)


if __name__ == "__main__":
    unittest.main()
