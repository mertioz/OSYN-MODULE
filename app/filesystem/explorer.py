from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path


class FileExplorerError(ValueError):
    """A readable and contained local file-browser error."""


@dataclass(frozen=True, slots=True)
class FileEntryView:
    name: str
    path: Path
    kind: str
    size_bytes: int | None
    modified_at: str
    readable: bool
    writable: bool

    @property
    def is_directory(self) -> bool:
        return self.kind == "directory"


@dataclass(frozen=True, slots=True)
class DirectoryView:
    root: Path
    current: Path
    entries: tuple[FileEntryView, ...]
    can_go_back: bool
    can_go_up: bool
    truncated: bool = False
    error: str | None = None

    @property
    def relative_path(self) -> str:
        relative = self.current.relative_to(self.root)
        return "Home" if relative == Path(".") else f"Home / {relative.as_posix()}"


class FileExplorer:
    """Browse beneath one root using only the current user's permissions."""

    def __init__(self, root: str | Path | None = None, *, max_entries: int = 400) -> None:
        if max_entries < 1 or max_entries > 2_000:
            raise ValueError("max_entries doit etre compris entre 1 et 2000")
        selected_root = Path.home() if root is None else Path(root)
        try:
            resolved_root = selected_root.expanduser().resolve(strict=True)
        except OSError as exc:
            raise FileExplorerError(f"Racine fichiers indisponible : {exc}") from exc
        if not resolved_root.is_dir():
            raise FileExplorerError("La racine fichiers doit etre un dossier")
        self.root = resolved_root
        self.current = resolved_root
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
            error = f"{type(exc).__name__}: {exc}"
        entries.sort(key=lambda item: (not item.is_directory, item.name.casefold()))
        return DirectoryView(
            root=self.root,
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
            with os.scandir(target):
                pass
        except (OSError, FileExplorerError) as exc:
            self._last_error = str(exc)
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

    def _require_contained(self, path: Path) -> None:
        try:
            path.relative_to(self.root)
        except ValueError as exc:
            raise FileExplorerError("Navigation en dehors du dossier utilisateur refusée") from exc

    @staticmethod
    def _entry_view(entry: os.DirEntry[str]) -> FileEntryView:
        try:
            stat = entry.stat(follow_symlinks=False)
            modified = datetime.fromtimestamp(stat.st_mtime).astimezone().strftime(
                "%d/%m/%Y · %H:%M"
            )
            if entry.is_symlink():
                kind = "link"
                size = None
            elif entry.is_dir(follow_symlinks=False):
                kind = "directory"
                size = None
            else:
                kind = "file"
                size = stat.st_size
            return FileEntryView(
                name=entry.name,
                path=Path(entry.path),
                kind=kind,
                size_bytes=size,
                modified_at=modified,
                readable=os.access(entry.path, os.R_OK),
                writable=os.access(entry.path, os.W_OK),
            )
        except OSError:
            return FileEntryView(
                name=entry.name,
                path=Path(entry.path),
                kind="unavailable",
                size_bytes=None,
                modified_at="Indisponible",
                readable=False,
                writable=False,
            )
