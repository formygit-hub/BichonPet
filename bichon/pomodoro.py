# -*- coding: utf-8 -*-
"""番茄钟的时间与文案计算，纯函数，便于回归测试。"""
from __future__ import annotations

import math


def start_seconds(minutes: int | float) -> int:
    """倒计时按整分钟开始，范围 1..180 分钟。"""
    try:
        m = max(1, min(180, int(minutes)))
    except (TypeError, ValueError):
        m = 25
    return m * 60


def format_remaining(seconds: int | float) -> str:
    """剩余时间显示 MM:SS；最后一秒显示 00:01 而不是 00:00。"""
    left = max(1, int(seconds)) if seconds > 0 else 0
    return f"{left // 60:02d}:{left % 60:02d}"


def label(minutes: int, tomato: dict | None, done_until: float,
          now: float) -> str:
    """菜单第一项文案，与原 _pomo_label 逐字一致。"""
    if tomato:
        left = max(0, int(math.ceil(float(tomato.get("end", now)) - now)))
        return f"番茄钟：关（还剩 {left // 60:02d}:{left % 60:02d}）"
    if now < done_until:
        return "番茄钟：关（刚完成）"
    return f"番茄钟：开 {int(minutes or 25)} 分钟"


def focus_minutes(seconds: float) -> int:
    """退出时提示已专注的分钟数。"""
    return max(0, int(seconds)) // 60
