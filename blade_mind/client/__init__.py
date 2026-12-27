"""BLADE-MIND presentation layer: lazy exports so pygame-free submodules (e.g. audio) remain importable."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from blade_mind.client.audio import SoundManager
    from blade_mind.client.input_handler import (
        RESULT_CARD_MENU_BTN,
        RESULT_CARD_REPORT_BTN,
        RESULT_CARD_RESTART_BTN,
        InputHandler,
        UIFlags,
    )
    from blade_mind.client.renderer import InkRenderer
    from blade_mind.client.screens import GameScreens, MenuAction

__all__ = [
    "GameScreens",
    "InkRenderer",
    "InputHandler",
    "MenuAction",
    "RESULT_CARD_MENU_BTN",
    "RESULT_CARD_REPORT_BTN",
    "RESULT_CARD_RESTART_BTN",
    "SoundManager",
    "UIFlags",
]

_EXPORT_MAP = {
    "SoundManager": ("blade_mind.client.audio", "SoundManager"),
    "InputHandler": ("blade_mind.client.input_handler", "InputHandler"),
    "UIFlags": ("blade_mind.client.input_handler", "UIFlags"),
    "RESULT_CARD_MENU_BTN": ("blade_mind.client.input_handler", "RESULT_CARD_MENU_BTN"),
    "RESULT_CARD_REPORT_BTN": ("blade_mind.client.input_handler", "RESULT_CARD_REPORT_BTN"),
    "RESULT_CARD_RESTART_BTN": ("blade_mind.client.input_handler", "RESULT_CARD_RESTART_BTN"),
    "InkRenderer": ("blade_mind.client.renderer", "InkRenderer"),
    "GameScreens": ("blade_mind.client.screens", "GameScreens"),
    "MenuAction": ("blade_mind.client.screens", "MenuAction"),
}


def __getattr__(name: str) -> Any:
    spec = _EXPORT_MAP.get(name)
    if spec is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    mod_name, attr_name = spec
    mod = __import__(mod_name, fromlist=[attr_name])
    return getattr(mod, attr_name)
