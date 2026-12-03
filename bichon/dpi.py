# -*- coding: utf-8 -*-
"""DPI 换算：把逻辑像素边距、屏幕尺寸与物理像素坐标分开。

Per-Monitor V2 下 GetMonitorInfo 返回的 rcWork / CreateWindowEx 的坐标都是
物理像素；旧版把 8px 边距和 GetSystemMetrics 的返回值混用，非 100% 缩放时
会偏。这里提供可测试的纯函数，并由 win32_api 提供真实 DPI 查询。
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes

from . import win32_api as W

BASE_DPI = 96


def scale_from_dpi(dpi: int | float, base: int = BASE_DPI) -> float:
    """返回缩放系数，异常输入一律回退 1.0。"""
    try:
        value = float(dpi) / float(base)
    except (TypeError, ValueError, ZeroDivisionError):
        return 1.0
    return value if 0.5 <= value <= 4.0 else 1.0


def logical_to_physical(value: float, scale: float) -> int:
    return int(round(float(value) * float(scale)))


def physical_to_logical(value: float, scale: float) -> int:
    if not scale:
        return int(value)
    return int(round(float(value) / float(scale)))


def scale_margin(px: int = 8, dpi: int = BASE_DPI) -> int:
    """8px 是逻辑边距，在高 DPI 屏上要按缩放放大，视觉才一致。"""
    return max(1, logical_to_physical(px, scale_from_dpi(dpi)))


def monitor_dpi() -> int:
    """光标所在显示器的 DPI；非 Windows / 查询失败返回 96。"""
    if not W.IS_WINDOWS:
        return BASE_DPI
    try:
        pt = wintypes.POINT()
        W.user32.GetCursorPos(ctypes.byref(pt))
        return W.get_dpi_for_monitor(pt)
    except Exception:
        return BASE_DPI


def screen_size(dpi: int = BASE_DPI) -> tuple[int, int]:
    return W.screen_metrics(dpi)
