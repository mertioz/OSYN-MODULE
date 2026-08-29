from __future__ import annotations

import os
import stat
from dataclasses import dataclass
from pathlib import Path


MAX_DOCUMENT_BYTES = 4 * 1024 * 1024


class DocumentError(OSError):
    """A normalized editor file error suitable for direct UI display."""


class DocumentPermissionError(DocumentError):
    pass


class DocumentExistsError(DocumentError):
    pass


@dataclass(slots=True)
class PythonDocument:
    path: Path | None = None
    text: str = ""
    _saved_text: str = ""
    read_only: bool = False

    @property
    def dirty(self) -> bool:
        return self.text != self._saved_text

    @property
    def display_path(self) -> str:
        return str(self.path) if self.path is not None else "Sans titre.py"

    def new(self) -> None:
        self.path = None
        self.text = ""
        self._saved_text = ""
        self.read_only = False

    def replace_text(self, text: str) -> None:
        if not isinstance(text, str):
            raise TypeError("le contenu du document doit être du texte")
        self.text = text

    def open(self, path: str | Path) -> None:
        selected = _python_path(path, must_exist=True)
        if not selected.is_file():
            raise DocumentError(f"Le chemin n’est pas un fichier ordinaire : {selected}")
        try:
            size = selected.stat().st_size
            if size > MAX_DOCUMENT_BYTES:
                raise DocumentError(
                    f"Fichier trop volumineux pour l’éditeur ({size} octets, "
                    f"maximum {MAX_DOCUMENT_BYTES})"
                )
            with selected.open("r", encoding="utf-8-sig") as source:
                content = source.read(MAX_DOCUMENT_BYTES + 1)
        except PermissionError as exc:
            raise DocumentPermissionError(f"Permission de lecture refusée : {selected}") from exc
        except UnicodeDecodeError as exc:
            raise DocumentError(f"Le fichier n’est pas un texte Python UTF-8 : {selected}") from exc
        except DocumentError:
            raise
        except OSError as exc:
            raise DocumentError(f"Impossible d’ouvrir {selected} : {exc}") from exc
        if len(content.encode("utf-8")) > MAX_DOCUMENT_BYTES:
            raise DocumentError(
                f"Fichier trop volumineux pour l’éditeur (maximum {MAX_DOCUMENT_BYTES} octets)"
            )
        self.path = selected
        self.text = content
        self._saved_text = content
        self.read_only = _read_only(selected)

    def save(self) -> Path:
        if self.path is None:
            raise DocumentError("Choisissez un chemin avec Enregistrer sous")
        return self._write(self.path, overwrite=True)

    def save_as(self, path: str | Path, *, overwrite: bool = False) -> Path:
        target = _python_path(path, must_exist=False)
        return self._write(target, overwrite=overwrite)

    def _write(self, target: Path, *, overwrite: bool) -> Path:
        exists = target.exists()
        if exists and target.is_dir():
            raise DocumentError(f"Le chemin désigne un dossier : {target}")
        if exists and not overwrite and target != self.path:
            raise DocumentExistsError(f"Le fichier existe déjà : {target}")
        if exists and _read_only(target):
            raise DocumentPermissionError(f"Fichier en lecture seule : {target}")
        parent = target.parent
        if not parent.is_dir():
            raise DocumentError(f"Dossier de destination introuvable : {parent}")
        mode = "w" if exists or overwrite else "x"
        try:
            with target.open(mode, encoding="utf-8", newline="") as destination:
                destination.write(self.text)
                destination.flush()
        except FileExistsError as exc:
            raise DocumentExistsError(f"Le fichier existe déjà : {target}") from exc
        except PermissionError as exc:
            raise DocumentPermissionError(f"Permission d’écriture refusée : {target}") from exc
        except OSError as exc:
            raise DocumentError(f"Impossible d’enregistrer {target} : {exc}") from exc
        self.path = target.resolve(strict=True)
        self._saved_text = self.text
        self.read_only = _read_only(self.path)
        return self.path


def _python_path(path: str | Path, *, must_exist: bool) -> Path:
    selected = Path(path).expanduser()
    if selected.suffix.casefold() != ".py":
        raise DocumentError("Seuls les fichiers .py peuvent être ouverts dans Python")
    try:
        return selected.resolve(strict=must_exist)
    except FileNotFoundError as exc:
        raise DocumentError(f"Fichier introuvable : {selected}") from exc
    except OSError as exc:
        raise DocumentError(f"Chemin indisponible {selected} : {exc}") from exc


def _read_only(path: Path) -> bool:
    try:
        mode = path.stat().st_mode
    except OSError:
        return True
    has_write_bit = bool(mode & (stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH))
    return not has_write_bit or not os.access(path, os.W_OK)
