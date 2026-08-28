"""Interface tactile OSYN, separee de la logique applicative et materielle."""

from app.ui.controller import RefreshController, RefreshResult
from app.ui.navigation import NavigationState, ScreenId
from app.ui.viewmodels import UISnapshot, build_ui_snapshot


__all__ = [
    "NavigationState",
    "RefreshController",
    "RefreshResult",
    "ScreenId",
    "UISnapshot",
    "build_ui_snapshot",
]
