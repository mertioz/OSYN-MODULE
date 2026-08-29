from __future__ import annotations

import os
import stat as stat_module
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

try:
    import grp
    import pwd
except ImportError:  # Windows development environment.
    grp = None
    pwd = None


class FileExplorerError(ValueError):
    """A readable and contained local file-browser error."""


@dataclass(frozen=True, slots=True)
class FileEntryView:
    name: str
    path: Path
    kind: str
    size_bytes: int | None
    modified_at: str
    permissions: str
    owner: str
    group: str
    readable: bool
    writable: bool
    hidden: bool = False
    symlink_target: str | None = None
    broken_symlink: bool = False
    target_is_directory: bool = False
    mount_point: bool = False

    @property
    def is_directory(self) -> bool:
        return self.kind == "directory"

    @property
    def can_open_directory(self) -> bool:
        return self.is_directory or (
            self.kind == "symlink" and self.target_is_directory and not self.broken_symlink
        )


@dataclass(frozen=True, slots=True)
class DirectoryView:
    root: Path
    home: Path
    current: Path
    entries: tuple[FileEntryView, ...]
    can_go_back: bool
    can_go_up: bool
    truncated: bool = False
    error: str | None = None

    @property
    def relative_path(self) -> str:
        if self.current == self.home:
            return "Home"
        try:
            relative = self.current.relative_to(self.home)
        except ValueError:
            pass
        else:
            return f"Home / {relative.as_posix()}"
        return str(self.current)

    @property
    def breadcrumbs(self) -> tuple[tuple[str, Path], ...]:
        if self.current == self.root:
            return ((str(self.root), self.root),)
        relative = self.current.relative_to(self.root)
        crumbs = [(str(self.root), self.root)]
        path = self.root
        for part in relative.parts:
            path = path / part
            crumbs.append((part, path))
        return tuple(crumbs)

    @property
    def can_go_home(self) -> bool:
        return self.current != self.home


class FileExplorer:
    """Browse beneath one root using only the current user's permissions."""

    def __init__(
        self,
        root: str | Path | None = None,
        *,
        home: str | Path | None = None,
        max_entries: int = 400,
    ) -> None:
        if max_entries < 1 or max_entries > 2_000:
            raise ValueError("max_entries doit etre compris entre 1 et 2000")
        selected_root = (
            Path("/") if os.name == "posix" else Path(Path.home().anchor)
        ) if root is None else Path(root)
        try:
            resolved_root = selected_root.expanduser().resolve(strict=True)
        except OSError as exc:
            raise FileExplorerError(f"Racine fichiers indisponible : {exc}") from exc
        if not resolved_root.is_dir():
            raise FileExplorerError("La racine fichiers doit etre un dossier")
        selected_home = Path.home() if home is None and root is None else (
            resolved_root if home is None else Path(home)
        )
        try:
            resolved_home = selected_home.expanduser().resolve(strict=True)
            resolved_home.relative_to(resolved_root)
        except (OSError, ValueError) as exc:
            raise FileExplorerError(f"Dossier utilisateur indisponible : {exc}") from exc
        if not resolved_home.is_dir():
            raise FileExplorerError("Le dossier utilisateur doit être un dossier")
        self.root = resolved_root
        self.home = resolved_home
        self.current = resolved_home
        self.max_entries = max_entries
        self._history: list[Path] = []
        self._last_error: str | None = None

    def view(self) -> DirectoryView:
        entries: list[FileEntryView] = []
        truncated = False
        error = self._last_error
        self._last_error = None
        try:
            with os.scandir(self.current) as iterator:
                for index, entry in enumerate(iterator):
                    if index >= self.max_entries:
                        truncated = True
                        break
                    entries.append(self._entry_view(entry))
        except OSError as exc:
            error = _filesystem_error(exc)
        entries.sort(key=lambda item: (not item.is_directory, item.name.casefold()))
        return DirectoryView(
            root=self.root,
            home=self.home,
            current=self.current,
            entries=tuple(entries),
            can_go_back=bool(self._history),
            can_go_up=self.current != self.root,
            truncated=truncated,
            error=error,
        )

    def open_directory(self, name_or_path: str | Path) -> DirectoryView:
        raw = Path(name_or_path)
        candidate = raw if raw.is_absolute() else self.current / raw
        try:
            target = candidate.resolve(strict=True)
            self._require_contained(target)
            if not target.is_dir():
                raise FileExplorerError("Cet élément n'est pas un dossier")
        except (OSError, FileExplorerError) as exc:
            self._last_error = _filesystem_error(exc) if isinstance(exc, OSError) else str(exc)
            return self.view()
        if target != self.current:
            self._history.append(self.current)
            self.current = target
        return self.view()

    def up(self) -> DirectoryView:
        if self.current == self.root:
            return self.view()
        return self.open_directory(self.current.parent)

    def back(self) -> DirectoryView:
        if not self._history:
            return self.view()
        target = self._history.pop()
        self.current = target
        return self.view()

    def go_home(self) -> DirectoryView:
        return self.open_directory(self.home)

    def go_root(self) -> DirectoryView:
        return self.open_directory(self.root)

    def _require_contained(self, path: Path) -> None:
        try:
            path.relative_to(self.root)
        except ValueError as exc:
            raise FileExplorerError("Navigation en dehors du dossier utilisateur refusée") from exc

    @staticmethod
    def _entry_view(entry: os.DirEntry[str]) -> FileEntryView:
        try:
            item_stat = entry.stat(follow_symlinks=False)
            modified = datetime.fromtimestamp(item_stat.st_mtime).astimezone().strftime(
                "%d/%m/%Y · %H:%M"
            )
            if entry.is_symlink():
                kind = "symlink"
                size = item_stat.st_size
                try:
                    symlink_target = os.readlink(entry.path)
                except OSError:
                    symlink_target = None
                broken_symlink = not entry.is_dir(follow_symlinks=True) and not entry.is_file(
                    follow_symlinks=True
                )
                target_is_directory = entry.is_dir(follow_symlinks=True)
            elif entry.is_dir(follow_symlinks=False):
                kind = "directory"
                size = None
                symlink_target = None
                broken_symlink = False
                target_is_directory = False
            else:
                kind = "file"
                size = item_stat.st_size
                symlink_target = None
                broken_symlink = False
                target_is_directory = False
            return FileEntryView(
                name=entry.name,
                path=Path(entry.path),
                kind=kind,
                size_bytes=size,
                modified_at=modified,
                permissions=stat_module.filemode(item_stat.st_mode),
                owner=_owner_name(item_stat.st_uid),
                group=_group_name(item_stat.st_gid),
                readable=os.access(entry.path, os.R_OK),
                writable=os.access(entry.path, os.W_OK),
                hidden=entry.name.startswith("."),
                symlink_target=symlink_target,
                broken_symlink=broken_symlink,
                target_is_directory=target_is_directory,
                mount_point=_is_mount(entry.path),
            )
        except OSError as exc:
            return FileEntryView(
                name=entry.name,
                path=Path(entry.path),
                kind="unavailable",
                size_bytes=None,
                modified_at=_filesystem_error(exc),
                permissions="??????????",
                owner="—",
                group="—",
                readable=False,
                writable=False,
                hidden=entry.name.startswith("."),
            )


def _owner_name(identifier: int) -> str:
    if pwd is not None:
        try:
            return pwd.getpwuid(identifier).pw_name
        except KeyError:
            pass
    return str(identifier)


def _group_name(identifier: int) -> str:
    if grp is not None:
        try:
            return grp.getgrgid(identifier).gr_name
        except KeyError:
            pass
    return str(identifier)


def _is_mount(path: str) -> bool:
    try:
        return os.path.ismount(path)
    except OSError:
        return False


def _filesystem_error(error: OSError) -> str:
    if isinstance(error, PermissionError):
        return "Permission refusée"
    return f"{type(error).__name__}: {error}"
