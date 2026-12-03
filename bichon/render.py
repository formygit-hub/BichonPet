# -*- coding: utf-8 -*-
"""渲染相关的纯函数：预乘 alpha、自适应描边、空闲帧率决策。

与 Win32 完全解耦，可在 CI 的 Linux runner 上直接单测。
"""
from __future__ import annotations

from typing import Any

import numpy as np
from PIL import Image, ImageFilter

ACTIVE_FPS = 30


def premultiply_rgba(img: Image.Image) -> tuple[bytes, int, int]:
    """RGBA -> UpdateLayeredWindow 需要的 BGRA 预乘字节流。

    与原实现逐位一致：uint16 乘法后整除 255，再交换 R/B 通道。
    """
    arr = np.asarray(img.convert("RGBA"), dtype=np.uint8)
    h, w = arr.shape[:2]
    a = arr[:, :, 3:4].astype(np.uint16)
    rgb = arr[:, :, :3].astype(np.uint16)
    premul = (rgb * a) // 255
    buf = np.empty((h, w, 4), dtype=np.uint8)
    buf[:, :, 0] = premul[:, :, 2]   # B
    buf[:, :, 1] = premul[:, :, 1]   # G
    buf[:, :, 2] = premul[:, :, 0]   # R
    buf[:, :, 3] = arr[:, :, 3]
    return buf.tobytes(), w, h


def hit_test_alpha(img: Image.Image, step: int = 4) -> np.ndarray:
    """给 WM_NCHITTEST 用的降采样 alpha 表。"""
    arr = np.asarray(img.convert("RGBA"), dtype=np.uint8)
    return arr[::step, ::step, 3]


def add_outline(img: Image.Image, color: tuple[int, int, int, int] = (74, 70, 70, 255),
                width: int = 2, threshold: int = 24) -> Image.Image:
    """给不透明内容加一圈柔和外描边，让白狗在浅色壁纸上也有轮廓。

    只在配置开启时调用，默认关闭，不改变既有美术观感。
    """
    src = img.convert("RGBA")
    alpha = src.getchannel("A")
    mask = alpha.point(lambda v: 255 if v > threshold else 0)
    grown = mask.filter(ImageFilter.MaxFilter(max(3, width * 2 + 1)))
    edge = Image.new("RGBA", src.size, color)
    edge.putalpha(grown)
    out = Image.new("RGBA", src.size, (0, 0, 0, 0))
    out.alpha_composite(edge)
    out.alpha_composite(src)
    return out


def is_busy(state: dict[str, Any], now: float) -> bool:
    """画面是否还在动：决定用满帧还是空闲帧率。纯函数，便于单测。"""
    if state.get("dragging") or state.get("petting"):
        return True
    for key in ("fetch", "stroll", "push", "belly", "ambient", "tomato"):
        if state.get(key):
            return True
    bubble = state.get("bubble")
    if bubble and float(bubble.get("until", 0)) > now:
        return True
    toast = state.get("unlock_toast")
    if toast and float(toast.get("until", 0)) > now:
        return True
    if state.get("keycaps") or state.get("hearts"):
        return True
    if float(state.get("kb_alpha", 1.0)) not in (0.0, 1.0):
        return True  # 键盘正在淡入淡出
    if state.get("clock_until", 0) and now < float(state["clock_until"]):
        return True
    return False


def choose_fps(state: dict[str, Any], now: float, *, active_fps: int = ACTIVE_FPS,
               idle_fps: int = 20, sleep_fps: int = 8) -> int:
    """动画中 30fps；醒着发呆 20fps；睡着 8fps。"""
    idle_fps = max(1, min(30, int(idle_fps)))
    sleep_fps = max(1, min(30, int(sleep_fps)))
    if is_busy(state, now):
        return max(1, min(60, int(active_fps)))
    return sleep_fps if state.get("sleeping") else idle_fps


def should_render(now: float, last_blit: float, fps: int) -> bool:
    """按目标帧率节流；fps<=0 视为不渲染。"""
    if fps <= 0:
        return False
    if last_blit <= 0:
        return True
    return (now - last_blit) >= (1.0 / fps) - 0.001
