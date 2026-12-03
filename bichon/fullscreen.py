# -*- coding: utf-8 -*-
"""全屏行为策略与前台全屏检测。

v3.1 把原来的二值开关「全屏时自动收起」换成四档：
  always   始终显示（压在全屏上）
  peeker   折叠成贴边小挂件（默认，既不被整个藏掉，也几乎不遮挡）
  hidden   完全隐藏，退出全屏自动恢复并冒一句气泡
  desktop  沉到桌面层，任何窗口自然盖住它（不做全屏检测）

检测侧的三处加固：
  1. 按**前台窗口所在的显示器**判断，而不是拿主屏 GetSystemMetrics 比，
     修掉副屏 / 负坐标 / 多屏不同缩放时的误判；
  2. 进入要连续 2 次确认、退出 1 次即恢复，避免 Alt+Tab 时反复闪烁；
  3. 任何 API 异常都返回 False（宁可不收起，也不误隐藏）。
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes

from . import win32_api as W

# --- 策略 ---
MODE_ALWAYS = "always"
MODE_PEEKER = "peeker"
MODE_HIDDEN = "hidden"
MODE_DESKTOP = "desktop"
MODES = (MODE_ALWAYS, MODE_PEEKER, MODE_HIDDEN, MODE_DESKTOP)
DEFAULT_MODE = MODE_PEEKER

MODE_LABELS = {
    MODE_ALWAYS: "始终显示",
    MODE_PEEKER: "折叠成侧边挂件",
    MODE_HIDDEN: "完全隐藏",
    MODE_DESKTOP: "沉到桌面层",
}

EDGES = ("right", "left")
DEFAULT_EDGE = "right"

PEEKER_SIZE = 56          # 挂件正方形边长（画在 480×470 画布角落）
PEEKER_MARGIN = 6         # 离画布边缘的距离
PEEKER_DIM_ALPHA = 190
PEEKER_HOVER_ALPHA = 255

_IGNORED_CLASSES = ("Progman", "WorkerW", "Shell_TrayWnd", "DesktopWindowXamlSource",
                    "BichonPetWnd")


def normalize_mode(value: object) -> str:
    return value if value in MODES else DEFAULT_MODE


def normalize_edge(value: object) -> str:
    return value if value in EDGES else DEFAULT_EDGE


def migrate(legacy_auto_hide: object, current: object) -> str:
    """老配置只有 auto_hide_fullscreen 布尔值，升级时映射到四档。

    True（原来的"自动收起"）-> peeker，False -> always。
    已经写过 fullscreen_mode 的配置优先。
    """
    if current in MODES:
        return str(current)
    if isinstance(legacy_auto_hide, bool):
        return MODE_PEEKER if legacy_auto_hide else MODE_ALWAYS
    return DEFAULT_MODE


# --- 检测 ---
def covers_screen(rect: tuple[int, int, int, int],
                  monitor: tuple[int, ...], tolerance: int = 2) -> bool:
    """窗口矩形是否几乎完整覆盖一块显示器。

    monitor 可以是 (left, top, right, bottom)，也可以兼容旧的
    (width, height) 两元组（按左上 0,0 处理）。
    """
    l, t, r, b = rect
    if len(monitor) == 4:
        ml, mt, mr, mb = monitor
    else:
        sw, sh = monitor[0], monitor[1]
        ml, mt, mr, mb = 0, 0, sw, sh
    if mr <= ml or mb <= mt:
        return False
    return (l <= ml + tolerance and t <= mt + tolerance
            and r >= mr - tolerance and b >= mb - tolerance)


def foreground_is_fullscreen() -> bool:
    """按前台窗口所在显示器判断；任何异常当作「没有全屏」。"""
    if not W.IS_WINDOWS:
        return False
    try:
        hwnd = W.user32.GetForegroundWindow()
        if not hwnd:
            return False
        buf = ctypes.create_unicode_buffer(128)
        W.user32.GetClassNameW(hwnd, buf, 128)
        if buf.value in _IGNORED_CLASSES:
            return False
        rc = wintypes.RECT()
        if not W.user32.GetWindowRect(hwnd, ctypes.byref(rc)):
            return False
        mon = W._bind(W.user32, "MonitorFromWindow")(hwnd, W.MONITOR_DEFAULTTONEAREST)
        mi = W.MONITORINFO()
        mi.cbSize = ctypes.sizeof(W.MONITORINFO)
        if mon and W.user32.GetMonitorInfoW(mon, ctypes.byref(mi)):
            m = mi.rcMonitor
            box = (m.left, m.top, m.right, m.bottom)
        else:
            sw, sh = W.screen_metrics()
            box = (0, 0, sw, sh)
        return covers_screen((rc.left, rc.top, rc.right, rc.bottom), box)
    except Exception:
        return False


class VoteBox:
    """状态迟滞：进入要连续 N 次确认，退出可以更快，避免切窗时来回闪。

    update(observed) -> (当前稳定值, 本次是否发生变化)
    """

    def __init__(self, enter_votes: int = 2, exit_votes: int = 1):
        self.value = False
        self._pending = False
        self._count = 0
        self.enter_votes = max(1, int(enter_votes))
        self.exit_votes = max(1, int(exit_votes))

    def update(self, observed: bool) -> tuple[bool, bool]:
        observed = bool(observed)
        if observed == self.value:
            self._pending = observed
            self._count = 0
            return self.value, False
        if observed != self._pending:
            self._pending = observed
            self._count = 1
        else:
            self._count += 1
        need = self.enter_votes if observed else self.exit_votes
        if self._count >= need:
            self.value = observed
            self._count = 0
            return self.value, True
        return self.value, False

    def reset(self, value: bool = False) -> None:
        self.value = bool(value)
        self._pending = self.value
        self._count = 0


# --- 挂件几何（纯函数，便于单测） ---
def peeker_rect(canvas_w: int, canvas_h: int, edge: str = DEFAULT_EDGE,
                size: int = PEEKER_SIZE,
                margin: int = PEEKER_MARGIN) -> tuple[int, int, int, int]:
    """小挂件画在 480×470 画布的哪个角落，返回 (x0, y0, x1, y1)。"""
    size = max(8, int(size))
    margin = max(0, int(margin))
    x = margin if edge == "left" else canvas_w - size - margin
    y = (canvas_h - size) // 2
    return x, y, x + size, y + size


def peeker_window_pos(monitor: tuple[int, int, int, int],
                      win_w: int, win_h: int,
                      edge: str = DEFAULT_EDGE) -> tuple[int, int]:
    """窗口整体挪到侧边，让画布角落的挂件正好贴住屏幕边缘。"""
    l, t, r, b = monitor
    y = t + max(0, (b - t - win_h) // 2)
    x = l if edge == "left" else r - win_w
    return int(x), int(y)


def hovering(cursor: tuple[int, int], win_pos: tuple[int, int],
             rect: tuple[int, int, int, int]) -> bool:
    """光标是否落在挂件上（用采样线程的光标快照，不碰消息循环）。"""
    cx, cy = cursor
    wx, wy = win_pos
    x0, y0, x1, y1 = rect
    return (wx + x0) <= cx <= (wx + x1) and (wy + y0) <= cy <= (wy + y1)
