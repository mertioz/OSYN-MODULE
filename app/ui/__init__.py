"""Interface tactile OSYN, separee de la logique applicative et materielle."""

from app.ui.controller import RefreshController, RefreshResult
from app.ui.navigation import NavigationState, ScreenId
from app.ui.viewmodels import UISnapshot, build_ui_snapshot
from app.ui.virtual_keyboard import KeyboardSpec, VirtualKeyboardController


__all__ = [
    "NavigationState",
    "KeyboardSpec",
    "RefreshController",
    "RefreshResult",
    "ScreenId",
    "UISnapshot",
    "VirtualKeyboardController",
    "build_ui_snapshot",
]
