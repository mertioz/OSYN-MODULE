"""Abstractions et registre des sous-systemes OSYN."""

from modules.base import ModuleReport, ModuleStatus, OSYNModule
from modules.placeholders import build_default_registry
from modules.registry import DuplicateModuleError, ModuleRegistry

__all__ = [
    "DuplicateModuleError",
    "ModuleRegistry",
    "ModuleReport",
    "ModuleStatus",
    "OSYNModule",
    "build_default_registry",
]
