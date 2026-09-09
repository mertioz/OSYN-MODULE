from __future__ import annotations

import argparse
import base64
import copy
import getpass
import hashlib
import json
import os
import platform
import re
import shlex
import stat
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Mapping, Sequence


STATE_VERSION = 1
STATE_PATH = Path("/var/lib/osyn-appliance/state.json")
PROFILE_START = "# >>> OSYN APPLIANCE (managed) >>>"
PROFILE_END = "# <<< OSYN APPLIANCE (managed) <<<"
SUPPORTED_ARCHITECTURES = {"armv7l", "aarch64"}
SYSTEM_PACKAGES = (
    "python3-tk",
    "python3-venv",
    "labwc",
    "xwayland",
    "dbus-user-session",
    "dbus-daemon",
    "network-manager",
    "bluez",
    "rfkill",
    "wlr-randr",
    "fonts-dejavu-core",
    "git",
)
SYSTEM_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"


class ProvisioningError(RuntimeError):
    """Controlled appliance provisioning failure."""


@dataclass(frozen=True, slots=True)
class ApplianceSettings:
    user: str
    home: str
    project_dir: str
    venv_dir: str
    login_profile: str
    refresh_ms: int = 2_000

    def __post_init__(self) -> None:
        if not re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}", self.user):
            raise ValueError("user doit etre un nom de compte Linux simple")
        if self.user == "root":
            raise ValueError("l'appliance OSYN ne doit pas utiliser le compte root")
        for name in ("home", "project_dir", "venv_dir", "login_profile"):
            value = getattr(self, name)
            path = PurePosixPath(value)
            if (
                not path.is_absolute()
                or ".." in path.parts
                or str(path) != value
                or re.fullmatch(r"/[A-Za-z0-9._/-]*", value) is None
            ):
                raise ValueError(f"{name} doit etre un chemin Linux absolu et normalise")
        home = PurePosixPath(self.home)
        project = PurePosixPath(self.project_dir)
        venv = PurePosixPath(self.venv_dir)
        profile = PurePosixPath(self.login_profile)
        if home == PurePosixPath("/"):
            raise ValueError("home ne peut pas etre la racine")
        if not project.is_relative_to(home):
            raise ValueError("project_dir doit rester dans le home de l'utilisateur")
        if not venv.is_relative_to(project):
            raise ValueError("venv_dir doit rester dans project_dir")
        if not profile.is_relative_to(home):
            raise ValueError("login_profile doit rester dans le home")
        if not 500 <= self.refresh_ms <= 60_000:
            raise ValueError("refresh_ms doit etre compris entre 500 et 60000")

    @property
    def labwc_dir(self) -> PurePosixPath:
        return PurePosixPath(self.home) / ".config" / "labwc"

    @property
    def systemd_user_dir(self) -> PurePosixPath:
        return PurePosixPath(self.home) / ".config" / "systemd" / "user"

    @property
    def osyn_config_dir(self) -> PurePosixPath:
        return PurePosixPath(self.home) / ".config" / "osyn"


@dataclass(frozen=True, slots=True)
class ManagedFile:
    path: str
    content: str
    mode: int

    def __post_init__(self) -> None:
        if not PurePosixPath(self.path).is_absolute():
            raise ValueError("le chemin gere doit etre absolu")
        if self.mode not in {0o644, 0o755}:
            raise ValueError("mode de fichier gere non pris en charge")
        if not self.content.endswith("\n"):
            raise ValueError("un fichier gere doit finir par une nouvelle ligne")


@dataclass(frozen=True, slots=True)
class HostInfo:
    os_id: str
    os_name: str
    architecture: str
    model: str

    @property
    def supported(self) -> bool:
        return (
            self.os_id == "raspbian"
            and self.architecture in SUPPORTED_ARCHITECTURES
            and "raspberry pi" in self.model.casefold()
        )


def _user_environment(
    settings: ApplianceSettings,
    uid: int | str | None = None,
) -> tuple[str, ...]:
    values = [
        f"HOME={settings.home}",
        f"USER={settings.user}",
        f"LOGNAME={settings.user}",
        f"XDG_CONFIG_HOME={settings.home}/.config",
        "LANG=C.UTF-8",
        "LC_ALL=C.UTF-8",
        f"PATH={SYSTEM_PATH}",
    ]
    if uid is not None:
        runtime_directory = f"/run/user/{uid}"
        values.extend(
            (
                f"XDG_RUNTIME_DIR={runtime_directory}",
                f"DBUS_SESSION_BUS_ADDRESS=unix:path={runtime_directory}/bus",
            )
        )
    return tuple(values)


def _runuser_command(
    settings: ApplianceSettings,
    command: Sequence[str],
    *,
    uid: int | str | None = None,
) -> tuple[str, ...]:
    return (
        "runuser",
        "--user",
        settings.user,
        "--",
        "/usr/bin/env",
        "-i",
        *_user_environment(settings, uid),
        *command,
    )


def _shell_quote(value: str) -> str:
    return shlex.quote(value)


def _systemd_quote(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def _render_profile(existing: str, settings: ApplianceSettings) -> str:
    cleaned = _remove_profile_block(existing).rstrip()
    block = "\n".join(
        (
            PROFILE_START,
            'if [ "$(tty 2>/dev/null || true)" = "/dev/tty1" ] \\',
            '  && [ -z "${SSH_CONNECTION:-}" ] \\',
            '  && [ -z "${WAYLAND_DISPLAY:-}" ]; then',
            f"  exec {_shell_quote(str(settings.osyn_config_dir / 'start-labwc.sh'))}",
            "fi",
            PROFILE_END,
        )
    )
    return f"{cleaned}\n\n{block}\n" if cleaned else f"{block}\n"


def _remove_profile_block(content: str) -> str:
    pattern = re.compile(
        rf"(?:^|\n){re.escape(PROFILE_START)}\n.*?\n{re.escape(PROFILE_END)}(?:\n|$)",
        flags=re.DOTALL,
    )
    return pattern.sub("\n", content)


def render_labwc_launcher(settings: ApplianceSettings) -> str:
    labwc_config = _shell_quote(str(settings.labwc_dir))
    return "\n".join(
        (
            "#!/bin/sh",
            "set -eu",
            "",
            "# A tty1 login starts the compositor; SSH sessions never enter here.",
            'if [ -n "${SSH_CONNECTION:-}" ]; then',
            "  exit 0",
            "fi",
            "export XDG_SESSION_TYPE=wayland",
            "export XDG_CURRENT_DESKTOP=labwc",
            f'exec dbus-run-session -- /usr/bin/labwc -C {labwc_config}',
            "",
        )
    )


def render_labwc_autostart() -> str:
    return "\n".join(
        (
            "#!/bin/sh",
            "# OSYN appliance autostart. No desktop panel or file manager is launched.",
            (
                "systemctl --user import-environment DISPLAY WAYLAND_DISPLAY "
                "XDG_RUNTIME_DIR XDG_SESSION_TYPE"
            ),
            "systemctl --user daemon-reload",
            "systemctl --user start osyn-ui.service",
            "",
        )
    )


def render_labwc_environment() -> str:
    return "\n".join(
        (
            "# OSYN appliance environment.",
            "XDG_SESSION_TYPE=wayland",
            "XCURSOR_SIZE=1",
            "",
        )
    )


def render_labwc_config() -> str:
    return "\n".join(
        (
            '<?xml version="1.0"?>',
            "<labwc_config>",
            "  <core>",
            "    <decoration>server</decoration>",
            "    <gap>0</gap>",
            "    <reuseOutputMode>yes</reuseOutputMode>",
            "  </core>",
            "  <placement>",
            "    <policy>center</policy>",
            "  </placement>",
            '  <touch deviceName="" mapToOutput="" mouseEmulation="yes" />',
            "  <windowRules>",
            '    <windowRule identifier="OSYNAppliance" type="normal" serverDecoration="no"',
            '      skipTaskbar="yes" skipWindowSwitcher="yes" fixedPosition="yes" />',
            "  </windowRules>",
            "</labwc_config>",
            "",
        )
    )


def render_ui_service(settings: ApplianceSettings) -> str:
    python = str(PurePosixPath(settings.venv_dir) / "bin" / "python")
    return "\n".join(
        (
            "[Unit]",
            "Description=OSYN fullscreen touchscreen UI",
            "StartLimitIntervalSec=120",
            "StartLimitBurst=4",
            "",
            "[Service]",
            "Type=simple",
            f"WorkingDirectory={settings.project_dir}",
            (
                f"ExecStart={_systemd_quote(python)} -m app.main ui --fullscreen "
                f"--hide-cursor --refresh-ms {settings.refresh_ms} --appliance"
            ),
            "Environment=PYTHONUNBUFFERED=1",
            "Restart=on-failure",
            "RestartSec=10s",
            "TimeoutStopSec=15s",
            "StandardOutput=journal",
            "StandardError=journal",
            "SyslogIdentifier=osyn-ui",
            "",
        )
    )


def build_managed_files(
    settings: ApplianceSettings,
    *,
    existing_profile: str = "",
) -> tuple[ManagedFile, ...]:
    return (
        ManagedFile(
            path=settings.login_profile,
            content=_render_profile(existing_profile, settings),
            mode=0o644,
        ),
        ManagedFile(
            path=str(settings.osyn_config_dir / "start-labwc.sh"),
            content=render_labwc_launcher(settings),
            mode=0o755,
        ),
        ManagedFile(
            path=str(settings.labwc_dir / "autostart"),
            content=render_labwc_autostart(),
            mode=0o755,
        ),
        ManagedFile(
            path=str(settings.labwc_dir / "environment"),
            content=render_labwc_environment(),
            mode=0o644,
        ),
        ManagedFile(
            path=str(settings.labwc_dir / "rc.xml"),
            content=render_labwc_config(),
            mode=0o644,
        ),
        ManagedFile(
            path=str(settings.systemd_user_dir / "osyn-ui.service"),
            content=render_ui_service(settings),
            mode=0o644,
        ),
    )


def install_commands(settings: ApplianceSettings) -> tuple[tuple[str, ...], ...]:
    python = str(PurePosixPath(settings.venv_dir) / "bin" / "python")
    requirements = str(PurePosixPath(settings.project_dir) / "requirements.txt")
    return (
        ("apt-get", "update"),
        (
            "apt-get",
            "install",
            "--yes",
            "--no-install-recommends",
            *SYSTEM_PACKAGES,
        ),
        _runuser_command(
            settings,
            (
                "python3",
                "-m",
                "venv",
                settings.venv_dir,
            ),
        ),
        _runuser_command(
            settings,
            (
                python,
                "-m",
                "pip",
                "install",
                "--disable-pip-version-check",
                "-r",
                requirements,
            ),
        ),
        (
            "/usr/bin/env",
            "-i",
            f"SUDO_USER={settings.user}",
            f"HOME={settings.home}",
            f"PATH={SYSTEM_PATH}",
            "raspi-config",
            "nonint",
            "do_boot_behaviour",
            "B2",
        ),
    )


def render_plan(settings: ApplianceSettings, files: Sequence[ManagedFile]) -> str:
    lines = [
        "=== OSYN RASPBERRY PI APPLIANCE PLAN ===",
        f"Utilisateur : {settings.user}",
        f"Projet      : {settings.project_dir}",
        f"Venv        : {settings.venv_dir}",
        "Simulation  : desactivee",
        "Reboot      : jamais lance par ce script",
        "SSH         : doit etre actif; aucune configuration SSH n'est modifiee",
        "",
        "Commandes prevues :",
    ]
    lines.extend(f"  $ {shlex.join(command)}" for command in install_commands(settings))
    lines.extend(("", "Fichiers geres :"))
    for managed in files:
        displayed_content = managed.content.rstrip()
        if managed.path == settings.login_profile:
            marker_index = displayed_content.find(PROFILE_START)
            if marker_index > 0:
                displayed_content = (
                    "[contenu existant preserve, non affiche]\n\n"
                    + displayed_content[marker_index:]
                )
        lines.extend(
            (
                "",
                f"--- {managed.path} (mode {managed.mode:o}) ---",
                displayed_content,
            )
        )
    lines.extend(
        (
            "",
            "Verification apres generation :",
            (
                "  $ "
                + shlex.join(
                    _unit_verify_command(settings, f"<uid:{settings.user}>")
                )
            ),
            "",
            "Recuperation : Restart=on-failure, delai 10 s, maximum 4 demarrages/120 s.",
            "Rollback     : restaure le boot precedent et tous les fichiers remplaces.",
        )
    )
    return "\n".join(lines)


def detect_host(root: Path = Path("/")) -> HostInfo:
    release = _parse_os_release(root / "etc" / "os-release")
    model_path = root / "proc" / "device-tree" / "model"
    try:
        model = model_path.read_bytes().replace(b"\0", b"").decode("utf-8")
    except (OSError, UnicodeDecodeError):
        model = "unknown"
    return HostInfo(
        os_id=release.get("ID", "unknown"),
        os_name=release.get("PRETTY_NAME", "unknown"),
        architecture=platform.machine().casefold(),
        model=model.strip(),
    )


def _parse_os_release(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return values
    for line in lines:
        if not line or line.lstrip().startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key] = value.strip().strip('"')
    return values


def validate_supported_host(host: HostInfo) -> None:
    if not host.supported:
        raise ProvisioningError(
            "installation refusee hors Raspberry Pi OS armv7l/aarch64 "
            f"(detecte: {host.os_name}, {host.architecture}, {host.model})"
        )


def _run(
    command: Sequence[str],
    *,
    check: bool = True,
    capture: bool = False,
    extra_env: Mapping[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    if extra_env:
        environment.update(extra_env)
    return subprocess.run(
        list(command),
        check=check,
        text=True,
        capture_output=capture,
        env=environment,
    )


def _require_root() -> None:
    if os.name != "posix" or not hasattr(os, "geteuid") or os.geteuid() != 0:
        raise ProvisioningError(
            "install/repair/status/uninstall doit etre lance avec sudo sur le Pi"
        )


def _lookup_user(settings: ApplianceSettings) -> tuple[int, int, str]:
    try:
        import pwd

        account = pwd.getpwnam(settings.user)
    except (ImportError, KeyError) as exc:
        raise ProvisioningError(f"utilisateur Linux introuvable : {settings.user}") from exc
    if account.pw_dir != settings.home:
        raise ProvisioningError(
            f"home attendu {account.pw_dir}, recu {settings.home}"
        )
    if PurePosixPath(account.pw_shell).name not in {"bash", "sh", "dash"}:
        raise ProvisioningError(
            "le demarrage tty1 gere actuellement bash/sh uniquement "
            f"(shell detecte: {account.pw_shell})"
        )
    return account.pw_uid, account.pw_gid, account.pw_shell


def _check_project(settings: ApplianceSettings) -> None:
    project = Path(settings.project_dir)
    expected = (project / "app" / "main.py", project / "requirements.txt")
    missing = [str(path) for path in expected if not path.is_file()]
    if missing:
        raise ProvisioningError(
            "checkout OSYN incomplet; fichier(s) absent(s): " + ", ".join(missing)
        )


def _check_ssh() -> None:
    result = _run(("systemctl", "is-enabled", "ssh.service"), check=False, capture=True)
    if result.returncode != 0:
        raise ProvisioningError(
            "SSH doit etre active avant provisioning: "
            "sudo systemctl enable --now ssh.service"
        )


def _boot_option() -> str:
    boot = _run(
        ("raspi-config", "nonint", "get_boot_cli"), capture=True
    ).stdout.strip()
    autologin = _run(
        ("raspi-config", "nonint", "get_autologin"), capture=True
    ).stdout.strip()
    mapping = {
        ("0", "1"): "B1",
        ("0", "0"): "B2",
        ("1", "1"): "B3",
        ("1", "0"): "B4",
    }
    try:
        return mapping[(boot, autologin)]
    except KeyError as exc:
        raise ProvisioningError(
            f"etat de boot raspi-config inattendu: boot={boot!r}, autologin={autologin!r}"
        ) from exc


def _snapshot_file(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"path": str(path), "existed": False}
    if path.is_symlink():
        raise ProvisioningError(f"lien symbolique refuse pour une cible geree: {path}")
    if not path.is_file():
        raise ProvisioningError(f"la cible geree n'est pas un fichier: {path}")
    info = path.stat()
    return {
        "path": str(path),
        "existed": True,
        "content": base64.b64encode(path.read_bytes()).decode("ascii"),
        "mode": stat.S_IMODE(info.st_mode),
        "uid": info.st_uid,
        "gid": info.st_gid,
    }


def _content_hash(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _modified_managed_files(
    snapshots: Sequence[Mapping[str, Any]],
) -> list[str]:
    modified: list[str] = []
    for snapshot in snapshots:
        expected = snapshot.get("installed_sha256")
        target = Path(str(snapshot["path"]))
        if expected is None:
            continue
        if target.is_symlink():
            modified.append(str(target))
            continue
        if not target.exists():
            continue
        if not target.is_file():
            modified.append(str(target))
            continue
        try:
            actual = _content_hash(target.read_bytes())
        except OSError:
            modified.append(str(target))
            continue
        if actual != expected:
            modified.append(str(target))
    return modified


def _write_state(state: Mapping[str, Any], state_path: Path = STATE_PATH) -> None:
    state_path.parent.mkdir(parents=True, exist_ok=True)
    temporary = state_path.with_suffix(".tmp")
    temporary.write_text(
        json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.chmod(0o600)
    os.replace(temporary, state_path)


def _read_state(state_path: Path = STATE_PATH) -> dict[str, Any]:
    try:
        state = json.loads(state_path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ProvisioningError("aucun provisioning OSYN installe") from exc
    except (OSError, json.JSONDecodeError) as exc:
        raise ProvisioningError(f"etat de provisioning illisible: {exc}") from exc
    if state.get("version") != STATE_VERSION:
        raise ProvisioningError("version d'etat de provisioning non prise en charge")
    return state


def _write_managed_file(file: ManagedFile, uid: int, gid: int) -> None:
    target = Path(file.path)
    missing_parents: list[Path] = []
    current = target.parent
    while not current.exists():
        missing_parents.append(current)
        current = current.parent
    target.parent.mkdir(parents=True, exist_ok=True)
    for directory in reversed(missing_parents):
        os.chown(directory, uid, gid)
    temporary = target.with_name(f".{target.name}.osyn-tmp")
    temporary.write_text(file.content, encoding="utf-8", newline="\n")
    temporary.chmod(file.mode)
    os.chown(temporary, uid, gid)
    os.replace(temporary, target)


def _restore_files(snapshots: Sequence[Mapping[str, Any]]) -> None:
    for snapshot in reversed(tuple(snapshots)):
        target = Path(str(snapshot["path"]))
        if target.is_symlink():
            target.unlink()
        if snapshot.get("existed"):
            target.parent.mkdir(parents=True, exist_ok=True)
            content = base64.b64decode(str(snapshot["content"]))
            target.write_bytes(content)
            target.chmod(int(snapshot["mode"]))
            os.chown(target, int(snapshot["uid"]), int(snapshot["gid"]))
        elif target.exists() and target.is_file():
            target.unlink()


def _confirm(action: str) -> None:
    answer = input(f"Confirmer {action} [y/N] : ").strip().casefold()
    if answer not in {"y", "yes", "o", "oui"}:
        raise ProvisioningError("operation annulee; aucun changement applique")


def _unit_verify_command(
    settings: ApplianceSettings,
    uid: int | str,
) -> tuple[str, ...]:
    unit_path = str(settings.systemd_user_dir / "osyn-ui.service")
    return _runuser_command(
        settings,
        (
            "systemd-analyze",
            "--user",
            "verify",
            unit_path,
        ),
        uid=uid,
    )


def _verify_user_unit(settings: ApplianceSettings, uid: int) -> None:
    _run(_unit_verify_command(settings, uid))


def _reload_user_systemd(
    settings: ApplianceSettings,
    uid: int,
    *,
    check: bool = True,
) -> None:
    _run(
        _runuser_command(
            settings,
            (
                "systemctl",
                "--user",
                "daemon-reload",
            ),
            uid=uid,
        ),
        check=check,
    )


def _settings_from_state(state: Mapping[str, Any]) -> ApplianceSettings:
    values = state.get("settings")
    if not isinstance(values, Mapping):
        raise ProvisioningError("etat de provisioning sans configuration exploitable")
    try:
        return ApplianceSettings(**dict(values))
    except (TypeError, ValueError) as exc:
        raise ProvisioningError(f"configuration de provisioning invalide: {exc}") from exc


def _updated_repair_state(
    state: Mapping[str, Any],
    files: Sequence[ManagedFile],
) -> dict[str, Any]:
    updated = copy.deepcopy(dict(state))
    snapshots = updated.get("files")
    if not isinstance(snapshots, list):
        raise ProvisioningError("etat de provisioning sans snapshots de rollback")
    by_path = {
        str(snapshot.get("path")): snapshot
        for snapshot in snapshots
        if isinstance(snapshot, dict)
    }
    expected_paths = {file.path for file in files}
    if len(by_path) != len(snapshots) or set(by_path) != expected_paths:
        raise ProvisioningError(
            "ensemble de fichiers geres incompatible; rollback preserve, repair refuse"
        )
    for file in files:
        by_path[file.path]["installed_sha256"] = _content_hash(
            file.content.encode("utf-8")
        )
    updated["status"] = "installed"
    return updated


def _profile_for_repair(
    state: Mapping[str, Any],
    settings: ApplianceSettings,
) -> str:
    profile_path = Path(settings.login_profile)
    if profile_path.exists():
        return profile_path.read_text(encoding="utf-8")
    for snapshot in state.get("files", ()):
        if (
            isinstance(snapshot, Mapping)
            and snapshot.get("path") == settings.login_profile
            and snapshot.get("existed")
        ):
            try:
                return base64.b64decode(str(snapshot["content"])).decode("utf-8")
            except (KeyError, ValueError, UnicodeDecodeError) as exc:
                raise ProvisioningError(
                    "snapshot du profil de connexion illisible"
                ) from exc
    return ""


def _managed_file_is_regular(path: str) -> bool:
    """Filesystem boundary used when repair decides which files need refresh."""

    return Path(path).is_file()


def install(
    settings: ApplianceSettings,
    *,
    assume_yes: bool,
    state_path: Path = STATE_PATH,
) -> None:
    _require_root()
    host = detect_host()
    validate_supported_host(host)
    uid, gid, _shell = _lookup_user(settings)
    _check_project(settings)
    _check_ssh()
    if state_path.exists():
        raise ProvisioningError(
            "un provisioning existe deja; utilisez status, repair ou uninstall"
        )
    profile_path = Path(settings.login_profile)
    profile = profile_path.read_text(encoding="utf-8") if profile_path.exists() else ""
    files = build_managed_files(settings, existing_profile=profile)
    print(render_plan(settings, files))
    if not assume_yes:
        _confirm("l'installation")

    previous_boot = _boot_option()
    snapshots = []
    for file in files:
        snapshot = _snapshot_file(Path(file.path))
        snapshot["installed_sha256"] = _content_hash(file.content.encode("utf-8"))
        snapshots.append(snapshot)
    state: dict[str, Any] = {
        "version": STATE_VERSION,
        "status": "installing",
        "settings": {
            "user": settings.user,
            "home": settings.home,
            "project_dir": settings.project_dir,
            "venv_dir": settings.venv_dir,
            "login_profile": settings.login_profile,
            "refresh_ms": settings.refresh_ms,
        },
        "previous_boot_option": previous_boot,
        "files": snapshots,
    }
    _write_state(state, state_path)
    try:
        for command in install_commands(settings)[:-1]:
            _run(command)
        for file in files:
            _write_managed_file(file, uid, gid)
        _verify_user_unit(settings, uid)
        _run(install_commands(settings)[-1])
        state["status"] = "installed"
        _write_state(state, state_path)
    except (OSError, subprocess.CalledProcessError, ProvisioningError):
        _restore_files(snapshots)
        try:
            _run(
                (
                    "/usr/bin/env",
                    "-i",
                    f"SUDO_USER={settings.user}",
                    f"HOME={settings.home}",
                    f"PATH={SYSTEM_PATH}",
                    "raspi-config",
                    "nonint",
                    "do_boot_behaviour",
                    previous_boot,
                )
            )
        finally:
            state_path.unlink(missing_ok=True)
        raise
    print("Installation preparee. Aucun reboot n'a ete lance.")


def repair(
    *,
    assume_yes: bool,
    state_path: Path = STATE_PATH,
) -> None:
    """Safely refresh unchanged managed files without replacing rollback data."""

    _require_root()
    validate_supported_host(detect_host())
    state = _read_state(state_path)
    if state.get("status") != "installed":
        raise ProvisioningError(
            "repair exige un provisioning installe et complet"
        )
    settings = _settings_from_state(state)
    uid, gid, _shell = _lookup_user(settings)
    _check_project(settings)
    _check_ssh()

    snapshots = state.get("files")
    if not isinstance(snapshots, list):
        raise ProvisioningError("etat de provisioning sans snapshots de rollback")
    modified = _modified_managed_files(snapshots)
    if modified:
        paths = "\n  - ".join(modified)
        raise ProvisioningError(
            "repair refuse: des fichiers geres ont ete modifies depuis "
            f"l'installation:\n  - {paths}\n"
            "le rollback original est conserve; aucune ecriture effectuee"
        )

    profile = _profile_for_repair(state, settings)
    files = build_managed_files(settings, existing_profile=profile)
    updated_state = _updated_repair_state(state, files)
    old_hashes = {
        str(snapshot.get("path")): snapshot.get("installed_sha256")
        for snapshot in snapshots
        if isinstance(snapshot, Mapping)
    }
    changed = [
        file
        for file in files
        if old_hashes.get(file.path)
        != _content_hash(file.content.encode("utf-8"))
        or not _managed_file_is_regular(file.path)
    ]

    print("=== OSYN RASPBERRY PI APPLIANCE REPAIR ===")
    print(f"Utilisateur : {settings.user}")
    print(f"Projet      : {settings.project_dir}")
    print("Rollback    : snapshots d'origine preserves")
    print(f"Fichiers    : {len(changed)} mise(s) a jour")
    for file in changed:
        print(f"  - {file.path}")
    if not assume_yes and changed:
        _confirm("la reparation")

    current_snapshots = [_snapshot_file(Path(file.path)) for file in changed]
    try:
        for file in changed:
            _write_managed_file(file, uid, gid)
        _verify_user_unit(settings, uid)
        _reload_user_systemd(settings, uid)
        _write_state(updated_state, state_path)
    except (OSError, subprocess.CalledProcessError, ProvisioningError):
        _restore_files(current_snapshots)
        _reload_user_systemd(settings, uid, check=False)
        raise
    print("Repair termine. Rollback d'origine conserve; aucun reboot lance.")


def uninstall(
    *,
    assume_yes: bool,
    force: bool = False,
    state_path: Path = STATE_PATH,
) -> None:
    _require_root()
    state = _read_state(state_path)
    settings_data = state.get("settings", {})
    settings = ApplianceSettings(**settings_data)
    print(
        "Rollback OSYN: arret de l'UI, restauration des fichiers et du mode de boot "
        f"{state['previous_boot_option']}."
    )
    print("Les paquets et le venv sont conserves pour eviter toute suppression destructive.")
    modified = _modified_managed_files(state.get("files", ()))
    if modified and not force:
        paths = "\n  - ".join(modified)
        raise ProvisioningError(
            "rollback refuse: des fichiers geres ont ete modifies depuis "
            f"l'installation:\n  - {paths}\n"
            "sauvegardez-les puis relancez avec --force si leur remplacement est voulu"
        )
    if not assume_yes:
        _confirm("le rollback")
    try:
        import pwd

        uid = pwd.getpwnam(settings.user).pw_uid
    except (ImportError, KeyError):
        uid = None
    if uid is not None:
        _run(
            _runuser_command(
                settings,
                (
                    "systemctl",
                    "--user",
                    "stop",
                    "osyn-ui.service",
                ),
                uid=uid,
            ),
            check=False,
        )
    _restore_files(state.get("files", ()))
    _run(
        (
            "/usr/bin/env",
            "-i",
            f"SUDO_USER={settings.user}",
            f"HOME={settings.home}",
            f"PATH={SYSTEM_PATH}",
            "raspi-config",
            "nonint",
            "do_boot_behaviour",
            str(state["previous_boot_option"]),
        )
    )
    state_path.unlink(missing_ok=True)
    print("Rollback termine. Aucun reboot et aucune suppression de paquet n'ont ete lances.")


def status(state_path: Path = STATE_PATH) -> int:
    _require_root()
    try:
        state = _read_state(state_path)
    except ProvisioningError as exc:
        print(f"OSYN appliance: non installe ({exc})")
        return 1
    missing = [
        str(item["path"])
        for item in state.get("files", ())
        if not Path(str(item["path"])).is_file()
    ]
    modified = _modified_managed_files(state.get("files", ()))
    print(f"OSYN appliance: {state.get('status', 'unknown')}")
    print(f"Utilisateur: {state.get('settings', {}).get('user', 'inconnu')}")
    print(f"Fichiers manquants: {len(missing)}")
    for path in missing:
        print(f"  - {path}")
    print(f"Fichiers modifies: {len(modified)}")
    for path in modified:
        print(f"  - {path}")
    return (
        0
        if state.get("status") == "installed" and not missing and not modified
        else 2
    )


def _default_user() -> str:
    return os.environ.get("SUDO_USER") or os.environ.get("USER") or getpass.getuser()


def _default_home(user: str) -> str:
    if os.name == "posix":
        try:
            import pwd

            return pwd.getpwnam(user).pw_dir
        except (ImportError, KeyError):
            pass
    return f"/home/{user}"


def _default_profile(home: str) -> str:
    posix_home = PurePosixPath(home)
    for name in (".bash_profile", ".bash_login"):
        candidate = posix_home / name
        if Path(str(candidate)).exists():
            return str(candidate)
    return str(posix_home / ".profile")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Provisioning inspectable de l'appliance Raspberry Pi OSYN"
    )
    parser.add_argument(
        "action",
        choices=("plan", "install", "repair", "status", "uninstall"),
    )
    parser.add_argument("--user", help="utilisateur non-root de l'appliance")
    parser.add_argument("--home", help="home Linux absolu de l'utilisateur")
    parser.add_argument("--project-dir", help="checkout OSYN absolu")
    parser.add_argument("--venv-dir", help="venv Python absolu")
    parser.add_argument("--refresh-ms", type=int, default=2_000)
    parser.add_argument(
        "--yes",
        action="store_true",
        help="confirmer explicitement install/repair/uninstall sans question interactive",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="autoriser uninstall a restaurer un fichier gere modifie",
    )
    return parser


def _settings_from_args(args: argparse.Namespace) -> ApplianceSettings:
    user = args.user or _default_user()
    home = args.home or _default_home(user)
    repository_root = str(Path(__file__).resolve().parents[1])
    project = args.project_dir or repository_root
    venv = args.venv_dir or str(PurePosixPath(project) / ".venv")
    return ApplianceSettings(
        user=user,
        home=home,
        project_dir=project,
        venv_dir=venv,
        login_profile=_default_profile(home),
        refresh_ms=args.refresh_ms,
    )


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.force and args.action != "uninstall":
            raise ProvisioningError("--force est reserve a uninstall")
        if args.action == "status":
            return status()
        if args.action == "repair":
            repair(assume_yes=args.yes)
            return 0
        settings = _settings_from_args(args)
        if args.action == "plan":
            profile_path = Path(settings.login_profile)
            profile = (
                profile_path.read_text(encoding="utf-8")
                if profile_path.exists()
                else ""
            )
            print(
                render_plan(
                    settings,
                    build_managed_files(settings, existing_profile=profile),
                )
            )
            return 0
        if args.action == "install":
            install(
                settings,
                assume_yes=args.yes,
            )
            return 0
        uninstall(assume_yes=args.yes, force=args.force)
        return 0
    except (ProvisioningError, ValueError, OSError, subprocess.CalledProcessError) as exc:
        print(f"Erreur provisioning: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
