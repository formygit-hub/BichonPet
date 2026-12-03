# -*- coding: utf-8 -*-
"""BichonPet 支撑模块：路径、配置、字体、渲染、Win32、输入、菜单等。

这些模块不依赖任何第三方 GUI 框架，且尽可能与 Win32 解耦，
以便在非 Windows 的 CI 上跑纯逻辑测试。
"""
__version__ = "3"

from . import (ambient, config_store, dpi, fonts, fullscreen, input_poll,
               logging_util, menu, paths, pomodoro, render, sound, todo,
               todo_input, win32_api)

__all__ = [
    "__version__", "ambient", "config_store", "dpi", "fonts", "fullscreen", "input_poll",
    "logging_util", "menu", "paths", "pomodoro", "render", "sound",
    "todo", "todo_input", "win32_api",
]
