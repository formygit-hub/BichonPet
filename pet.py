# -*- coding: utf-8 -*-
"""比熊桌宠：一只跟随键鼠动作的 Windows 桌面宠物。

纯 Python + Pillow 实现：Win32 分层窗口（逐像素透明 + 置顶 + 空白处穿透），
30Hz 状态更新 + 自适应渲染帧率，GetAsyncKeyState / GetCursorPos 轮询键鼠，
无第三方 GUI 依赖。Win32 声明、配置、字体、菜单等支撑代码见 bichon/ 包。
"""
from __future__ import annotations

import ctypes
import math
import os
import random
import sys
import threading
import time
import traceback
from ctypes import wintypes

from PIL import Image, ImageDraw, ImageFilter

from bichon import __version__ as APP_VERSION
from bichon import (ambient as _ambient, config_store as _cfg_store, dpi as _dpi,
                    fullscreen as _fullscreen, input_poll as _input_poll,
                    logging_util as _logutil, menu as _menu, paths as _paths,
                    pomodoro as _pomodoro, render as _render, sound as _sound,
                    todo as _todo, todo_input as _todo_input)
from bichon.fonts import (FONT_SMALL, FONT_KEY, FONT_KEY_S, FONT_CN, FONT_CN_S,
                          FONT_CN_B, FONT_CN_BB, FONT_CN_T, FONT_NUM)
# 显式列出依赖的 Win32 名字：静态检查可验证，不会出现 import * 的隐式命名冲突
from bichon.win32_api import (
    AC_SRC_ALPHA, AC_SRC_OVER, AppBarData, BITMAPINFO, BITMAPINFOHEADER,
    BI_RGB, BLENDFUNCTION, DIB_RGB_COLORS, ERROR_ALREADY_EXISTS, HINST,
    HTCLIENT, HTTRANSPARENT, HWND_TOPMOST, HWND_NOTOPMOST, HWND_BOTTOM,
    MF_POPUP,
    MF_SEPARATOR,
    MF_STRING, MONITORINFO, SWP_NOACTIVATE, SWP_NOMOVE, SWP_NOSIZE,
    SWP_NOZORDER,
    SW_HIDE, SW_SHOW, TPM_NONOTIFY, TPM_RETURNCMD,
    TPM_RIGHTBUTTON, ULW_ALPHA, WM_APP_SHOW, WM_CLOSE, WM_DESTROY,
    WM_LBUTTONDOWN, WM_LBUTTONUP, WM_MOUSEMOVE, WM_NCHITTEST, WM_NULL,
    WM_RBUTTONUP, WNDCLASSEXW, WNDPROC, WS_EX_TOPMOST_FLAGS, WS_POPUP,
    gdi32, shell32, user32,
)
from bichon import win32_api as _win32


def now_t():
    """动画的时间基准：走 monotonic，系统对时/睡眠唤醒都不会把动作打乱。"""
    return time.monotonic()


# ---------------------------------------------------------------- 路径与配置
# 只读资源在程序目录（或 PyInstaller 解包目录），可写数据一律在 %APPDATA%。
ASSETS = _paths.assets_dir()
SOUNDS = _paths.sounds_dir()
APP_DIR = _paths.user_data_dir()          # 兼容旧引用：待办清单也放这里
CONFIG_PATH = _cfg_store.config_path()
LOG_PATH = _logutil.log_path()

DEFAULT_CONFIG = _cfg_store.DEFAULT_CONFIG
CONFIG_STATUS = {}                        # 启动时的配置修复/迁移说明


def load_config():
    cfg, status = _cfg_store.load()
    CONFIG_STATUS.update(status)
    return cfg


def save_config(cfg):
    """原子写；返回是否成功。调用点保持与旧版一致，不使用返回值。"""
    return _cfg_store.save(cfg)


CFG = load_config()


def log(msg, level="INFO", key=None):
    """分级 + 限流日志；旧代码所有 log(msg) 调用自动受益。"""
    return _logutil.log(msg, level=level, key=key)


def _as_uintptr(handle):
    """HMENU 句柄转成 AppendMenuW 需要的整数，兼容不同 ctypes 返回类型。"""
    if handle is None:
        return 0
    value = getattr(handle, "value", handle)
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _last_error():
    """ctypes.get_last_error 在非 Windows 平台不存在，做一层兜底。"""
    getter = getattr(ctypes, "get_last_error", None)
    return getter() if getter else 0


def _win_error(code):
    """ctypes.WinError 在非 Windows 平台不存在，退回普通 OSError。"""
    factory = getattr(ctypes, "WinError", None)
    return factory(code) if factory else OSError(f"Win32 error {code}")


# ---------------------------------------------------------------- 画布布局
BASE_W, BASE_H = 480, 470
DOG_CENTER = 240
DOG_BOTTOM = 406
RUN_FRAMES = 6            # 跑动循环帧数（assets/run_0..5.png）
RUN_PX_PER_FRAME = 18     # 每走这么多像素换一帧：步幅拉长、腿倒得慢，脚踩地不打滑
CHASE_FRAMES = 4          # 追球冲刺帧数（assets/chase_0..3.png）
CHASE_PX_PER_FRAME = 13   # 追球时每走这么多像素换一帧

# 每套装扮都配一整套"动作帧"（assets/<装扮>_<动作>.png），
# 由 tools/key_one.py 按对应基准帧抠图，画布与脚底和基准帧完全一致，
# 所以坐标换算继续用基准帧的 foot，不用另算。
OUTFIT_ACTS = ("run_0", "run_1", "run_2", "run_3",
               "chase_0", "chase_1", "chase_2", "chase_3",
               "turn_0", "turn_1", "beg", "beg_1",
               "hold", "pounce", "sleep", "startle", "belly", "push")

# 可以"成组"播放的几个动作：和没穿装扮时用的帧数完全对齐，
# 装扮侧少一张就整组回落到 base，不会出现"这套少几帧"。
OUTFIT_SEQS = {"run": ("run_0", "run_1", "run_2", "run_3"),
               "chase": ("chase_0", "chase_1", "chase_2", "chase_3"),
               "turn": ("turn_0", "turn_1"),
               "beg": ("beg", "beg_1")}

COL_OUTLINE = (74, 70, 70, 255)
COL_KEY = (255, 255, 255, 252)
COL_KEY_EDGE = (214, 217, 222, 255)
COL_KEY_LIT = (255, 236, 214, 255)
COL_BOARD = (246, 247, 249, 216)
COL_BOARD_EDGE = (204, 208, 214, 235)
COL_TEXT = (86, 80, 80, 255)
# 装扮/气泡/牌子用的配色（和狗保持同一套低饱和色）
COL_HEART = (246, 150, 160, 255)
COL_HEART_EDGE = (206, 112, 124, 255)
COL_GOLD = (226, 182, 92, 255)
HEART_SPAWN = 0.30           # 摸头时每隔多久冒一颗心
# 春节当天穿小马甲，年份范围 2027~2035
SPRING_FESTIVAL = {"2027-02-06", "2028-01-26", "2029-02-13", "2030-02-03",
                   "2031-01-23", "2032-02-11", "2033-01-31", "2034-02-19",
                   "2035-02-08"}

KEY_W, KEY_H, GAP_X, GAP_Y = 19, 16, 3, 3
# 61 键（60% ANSI）布局：每行是 (标签, 宽几个单位)，五行合计 61 键
KB_ROWS = [
    [("Esc", 1), ("1", 1), ("2", 1), ("3", 1), ("4", 1), ("5", 1), ("6", 1),
     ("7", 1), ("8", 1), ("9", 1), ("0", 1), ("-", 1), ("=", 1), ("Del", 2)],
    [("Tab", 1.5), ("Q", 1), ("W", 1), ("E", 1), ("R", 1), ("T", 1), ("Y", 1),
     ("U", 1), ("I", 1), ("O", 1), ("P", 1), ("[", 1), ("]", 1), ("\\", 1.5)],
    [("Caps", 1.75), ("A", 1), ("S", 1), ("D", 1), ("F", 1), ("G", 1), ("H", 1),
     ("J", 1), ("K", 1), ("L", 1), (";", 1), ("'", 1), ("Enter", 2.25)],
    [("Shift", 2.25), ("Z", 1), ("X", 1), ("C", 1), ("V", 1), ("B", 1), ("N", 1),
     ("M", 1), (",", 1), (".", 1), ("/", 1), ("Shift", 2.75)],
    [("Ctrl", 1.25), ("Win", 1), ("Alt", 1.25), ("Space", 6.5),
     ("Alt", 1.25), ("Win", 1), ("Ctrl", 1.25), ("Fn", 1.5)],
]


def _key_w(units):
    return round(KEY_W * units + GAP_X * (units - 1))


def _row_width(row):
    return sum(_key_w(u) for _, u in row) + GAP_X * (len(row) - 1)


BOARD_W = max(_row_width(r) for r in KB_ROWS) + 16
BOARD_H = len(KB_ROWS) * (KEY_H + GAP_Y) - GAP_Y + 16
BOARD_X = (BASE_W - BOARD_W) // 2
BOARD_Y = BASE_H - 8 - BOARD_H
KEYS_X0 = BOARD_X + 8
KEYS_Y0 = BOARD_Y + 8
BOARD_CX = BOARD_X + BOARD_W / 2.0     # 左右两只爪子分工的分界线


def _build_key_rects():
    """标签 -> 按键矩形。同名键（Shift/Alt/Ctrl/Win）只保留第一个，够用了。"""
    rects = {}
    for r, row in enumerate(KB_ROWS):
        x = KEYS_X0
        y = KEYS_Y0 + r * (KEY_H + GAP_Y)
        for label, units in row:
            w = _key_w(units)
            rects.setdefault(label, (x, y, w, KEY_H))
            x += w + GAP_X
    return rects


KEY_RECTS = _build_key_rects()


def _build_ghost_rects():
    """键盘上没画出来的键（F1-F12、方向键、编辑键、小键盘）也各给一个虚拟键位：
    照样高亮、照样飘字，只是没有实体键帽。
    F 行按物理位置排在数字行上方（F1 对着 1、F12 对着 =）；
    方向键和编辑键排成两列，贴着键盘右侧的边，跟键盘一起出现。
    """
    g = {}
    anchors = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "0", "-", "="]
    for i, anchor in enumerate(anchors):
        x, _y, w, _h = KEY_RECTS[anchor]
        g[f"F{i + 1}"] = (x + w / 2 - 11, BOARD_Y - KEY_H - 4, 22, KEY_H)
    col1 = ["↑", "↓", "←", "→", "Ins", "Home"]
    col2 = ["PgUp", "PgDn", "Del", "Num", "PrtSc", "Apps"]
    for labels, x in ((col1, BOARD_X + BOARD_W + 4), (col2, BOARD_X + BOARD_W + 36)):
        for i, lab in enumerate(labels):
            g[lab] = (x, BOARD_Y + i * 19, 28, 16)
    # 很少用到的几个先跟隔壁共用一个位置，免得位置不够
    g["ScrLk"] = g["PrtSc"]
    g["Pause"] = g["Apps"]
    g["+"] = g["Num"]
    g["*"] = g["Num"]
    return g


GHOST_RECTS = _build_ghost_rects()

VK_CHAR = {}
for vk in range(0x41, 0x5B):          # A-Z
    VK_CHAR[vk] = chr(vk)
for vk in range(0x30, 0x3A):          # 0-9
    VK_CHAR[vk] = chr(vk)
VK_CHAR[0x20] = "Space"
VK_CHAR[0x0D] = "Enter"
VK_CHAR[0x08] = "Del"
VK_CHAR[0x09] = "Tab"
VK_CHAR[0x1B] = "Esc"
for vk in (0xBD, 0xBB, 0xBC, 0xBA, 0xDE, 0xDB, 0xDD, 0xDC, 0xC0):   # - = , . ; [ ] \ `
    VK_CHAR[vk] = {0xBD: "-", 0xBB: "=", 0xBC: ",", 0xBA: ".", 0xDE: "'",
                   0xDB: "[", 0xDD: "]", 0xDC: "\\", 0xC0: "`"}[vk]

# 修饰键 / 编辑键 / 方向键 / 小键盘：只亮键位并飘出键名
for vk, ch in {
    0x10: "Shift", 0xA0: "Shift", 0xA1: "Shift",
    0x11: "Ctrl", 0xA2: "Ctrl", 0xA3: "Ctrl",
    0x12: "Alt", 0xA4: "Alt", 0xA5: "Alt",
    0x14: "Caps", 0x5B: "Win", 0x5C: "Win", 0x5D: "Apps",
    0x2E: "Del", 0x2D: "Ins", 0x24: "Home", 0x23: "End",
    0x21: "PgUp", 0x22: "PgDn", 0x2C: "PrtSc", 0x91: "ScrLk",
    0x13: "Pause", 0x90: "Num",
    0x25: "←", 0x26: "↑", 0x27: "→", 0x28: "↓",
    0x6A: "*", 0x6B: "+", 0x6D: "-", 0x6E: ".", 0x6F: "/",
}.items():
    VK_CHAR.setdefault(vk, ch)

for vk in range(0x70, 0x7C):          # F1-F12
    VK_CHAR[vk] = f"F{vk - 0x6F}"
for vk in range(0x60, 0x6A):          # 小键盘数字
    VK_CHAR.setdefault(vk, chr(0x30 + vk - 0x60))

# 字体统一由 bichon.fonts 提供：多候选路径 + Pillow 内置兜底，见模块头部导入。


def key_rect(ch):
    """按键标签 -> 键盘上的矩形；画出来的键优先，其次是没有键帽的虚拟键位。"""
    r = KEY_RECTS.get(ch) or GHOST_RECTS.get(ch)
    if r:
        return r
    i = (ord(ch[0]) * 7) % 10
    return KEY_RECTS["QWERTYUIOP"[i]]


def make_keyboard(lit=False):
    """预渲染整块键盘（半透明底板 + 61 个按键）。"""
    img = Image.new("RGBA", (BASE_W, BASE_H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([BOARD_X, BOARD_Y, BOARD_X + BOARD_W, BOARD_Y + BOARD_H], 10,
                        fill=COL_BOARD, outline=COL_BOARD_EDGE, width=2)
    for r, row in enumerate(KB_ROWS):
        x = KEYS_X0
        y = KEYS_Y0 + r * (KEY_H + GAP_Y)
        for label, units in row:
            w = _key_w(units)
            d.rounded_rectangle([x, y, x + w, y + KEY_H], 4,
                                fill=COL_KEY, outline=COL_KEY_EDGE, width=1)
            d.text((x + w / 2, y + KEY_H / 2 + 1), label,
                   font=FONT_KEY if len(label) == 1 else FONT_KEY_S,
                   fill=(142, 140, 145, 255), anchor="mm")
            x += w + GAP_X
    return img


def lit_key_image(ch):
    x, y, w, h = key_rect(ch)
    im = Image.new("RGBA", (w + 6, h + 6), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([3, 3, 3 + w, 3 + h], 4, fill=COL_KEY_LIT, outline=(240, 176, 120, 255), width=2)
    return im, (x - 3, y - 3)


def fade(im, a):
    """按不透明度 a（0~1）复制一份：键盘、爪子、飘字共用这一套淡出。"""
    if a >= 0.999:
        return im
    out = im.copy()
    out.putalpha(out.getchannel("A").point(lambda v: int(v * a)))
    return out


def ease_io(p):
    """缓入缓出，免得位移看起来像匀速平移。"""
    p = max(0.0, min(1.0, p))
    return p * p * (3 - 2 * p)


def alpha_bottom(im, thr=40):
    """图片里不透明像素的最低点（用来把脚对到同一条地面线）。"""
    a = im.getchannel("A")
    for y in range(im.height - 1, -1, -1):
        row = a.crop((0, y, im.width, y + 1))
        if max(row.getdata()) > thr:
            return y + 1
    return im.height


def alpha_box(im, thr=40):
    """按阈值算内容外框：抗锯齿的淡边不算，量大小才准。"""
    return im.getchannel("A").point(lambda v: 255 if v > thr else 0).getbbox()


def pose_into(im, w, h, bottom_y):
    """把一张帧按原大小摆进 w×h 空画布：内容底边落在 bottom_y、水平居中。

    转身组的"正面"那格直接用坐姿帧摆进去，这样切回坐姿是同一张图，
    不会因为是两张分别画的图而在交接处"弹"一下。
    """
    bb = im.getbbox()
    out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    if not bb:
        return out
    cx = (bb[0] + bb[2]) / 2.0
    out.alpha_composite(im, (round(w / 2.0 - cx), round(bottom_y - bb[3])))
    return out


def load_sprite(name, height=None, crop=True):
    path = os.path.join(ASSETS, name + ".png")
    im = Image.open(path).convert("RGBA")
    if CFG.get("outline_on"):
        im = _render.add_outline(im)
    # 先按透明通道裁掉四周留白，否则自带大画布的素材缩放后会变得很小
    if crop:
        box = im.getchannel("A").point(lambda v: 255 if v > 8 else 0).getbbox()
        if box and box != (0, 0, im.width, im.height):
            im = im.crop(box)
    if height:
        ratio = height / im.height
        im = im.resize((max(1, round(im.width * ratio)), height), Image.LANCZOS)
    return im


def clampf(v, lo=0.0, hi=1.0):
    """把数值夹在区间里（心情/精力/饿都是 0~1）。"""
    return lo if v < lo else (hi if v > hi else v)


def paste_rgba(canvas, im, pos):
    """把带透明通道的图贴到画布上，越界部分自动裁剪（允许负坐标）。"""
    x, y = int(round(pos[0])), int(round(pos[1]))
    sx, sy = max(0, -x), max(0, -y)
    dx, dy = max(0, x), max(0, y)
    w = min(im.width - sx, canvas.width - dx)
    h = min(im.height - sy, canvas.height - dy)
    if w <= 0 or h <= 0:
        return
    if (sx, sy) != (0, 0) or (w, h) != (im.width, im.height):
        im = im.crop((sx, sy, sx + w, sy + h))
    canvas.alpha_composite(im, (dx, dy))


def _heart(canvas, x, y, s, a):
    """一颗小爱心（两圆一角，4 倍超采样再缩小，边缘才圆润）。"""
    S = 4
    w = max(5, int(19 * s))
    h = max(5, int(w * 0.95))
    im = Image.new("RGBA", (w * S, h * S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    W, H = w * S, h * S
    r = W * 0.275
    cy = H * 0.33
    col = (COL_HEART[0], COL_HEART[1], COL_HEART[2], 255)
    d.ellipse([W * 0.29 - r, cy - r, W * 0.29 + r, cy + r], fill=col)
    d.ellipse([W * 0.71 - r, cy - r, W * 0.71 + r, cy + r], fill=col)
    d.polygon([(W * 0.015, H * 0.40), (W * 0.985, H * 0.40), (W * 0.5, H * 0.97)], fill=col)
    d.ellipse([W * 0.20, H * 0.17, W * 0.34, H * 0.31],
              fill=(255, 255, 255, 190))       # 高光
    im = im.resize((w, h), Image.LANCZOS)
    if a < 255:
        al = im.getchannel("A").point(lambda v: int(v * a / 255.0))
        im.putalpha(al)
    paste_rgba(canvas, im, (x - w / 2, y - h / 2))


def _star(canvas, x, y, r, a):
    im = Image.new("RGBA", (int(r * 2) + 6, int(r * 2) + 6), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    cx = cy = r + 3
    pts = []
    for i in range(8):
        ang = i * math.pi / 4 - math.pi / 2
        rr = r if i % 2 == 0 else r * 0.36
        pts.append((cx + math.cos(ang) * rr, cy + math.sin(ang) * rr))
    d.polygon(pts, fill=(250, 214, 126, a))
    paste_rgba(canvas, im, (x - cx, y - cy))


# ---------------------------------------------------------------- 桌宠核心
class Pet:
    FLOOR_Y = 431
    PUSH_SHOVES = (0.52, 0.92, 1.32)     # 推窗口：三下发力（与窗口位移一格格对齐）
    RUN_BOTTOM = 424          # 跑动时站在键盘前面，脚落在桌面附近                     # 球在地面滚动时的中心高度
    BALL_X_IN = 512                   # 球从右侧画外滚进来
    BALL_X_STOP = 366                 # 第一次停在狗爪前
    MOUTH = (DOG_CENTER + 12, 302)    # 叼住时球的位置

    def __init__(self):
        self.cfg = CFG
        self.scale = float(self.cfg.get("scale", 1.0))
        self.sprites = {
            "idle": load_sprite("dog_idle"),
            "look_left": load_sprite("dog_look_left"),
            "bark": load_sprite("dog_bark"),
            "sleep": load_sprite("dog_sleep"),
            "walk": load_sprite("dog_walk"),
        }
        self.sprites["look_right"] = self.sprites["look_left"].transpose(Image.FLIP_LEFT_RIGHT)

        # "汪一声"那张是另画的一版，比坐姿整大了 17%（250×251 对 213×217），
        # 该帧比坐姿大 17%，载入时按坐姿内容高度缩小，避免叫一声时整只变大。
        # 按坐姿的内容高度等比缩回来，脚底对到同一条线。
        _idle_im = self.sprites["idle"]
        _bk = self.sprites["bark"]
        if _bk.height and abs(_bk.height - _idle_im.height) > 3:
            _k = alpha_bottom(_idle_im) / float(max(1, alpha_bottom(_bk)))
            self.sprites["bark"] = _bk.resize(
                (max(1, round(_bk.width * _k)), max(1, round(_bk.height * _k))),
                Image.LANCZOS)

        # 跑动是逐帧素材（run_0..5 六帧循环），画布已经统一好，不能再裁边
        self.run_frames = [load_sprite(f"run_{i}", None, crop=False)
                           for i in range(RUN_FRAMES)]
        self.run_flip = [im.transpose(Image.FLIP_LEFT_RIGHT) for im in self.run_frames]
        self.run_foot = max(alpha_bottom(im) for im in self.run_frames)
        self.run_phase = 0.0
        self._last_dx = DOG_CENTER

        # 玩球专用帧：追球冲刺 / 兴奋乞求 / 前扑 / 叼球，各自一套画布
        chase = [load_sprite(f"chase_{i}", None, crop=False)
                 for i in range(CHASE_FRAMES)]
        self.figs = {
            "run": self.run_frames,
            "chase": chase,
            "beg": [load_sprite(f"beg_{i}", None, crop=False) for i in range(2)],
            "pounce": [load_sprite("pounce_0", None, crop=False)],
            "hold": [load_sprite("hold_0", None, crop=False)],
            # 起身转身：正面坐姿 → 侧身压低，2 帧（正常/反过来用都行）
            "turn": [load_sprite(f"turn_{i}", None, crop=False) for i in range(2)],
            # 推窗口：双爪前伸顶住的发力帧
            "push": [load_sprite("push_0", None, crop=False)],
        }
        self.fig_flip = {k: [im.transpose(Image.FLIP_LEFT_RIGHT) for im in v]
                         for k, v in self.figs.items()}
        # 每组自己的"脚底"位置：贴地时按它把整组对到同一条地面线
        self.foot = {k: max(alpha_bottom(im) for im in v) for k, v in self.figs.items()}
        self.px_per_frame = {"run": RUN_PX_PER_FRAME, "chase": CHASE_PX_PER_FRAME}
        self.phase = {k: 0.0 for k in self.px_per_frame}
        # 跑动组站在键盘前面，站立组站在键盘后面
        self.fig_bottom = {"run": self.RUN_BOTTOM, "chase": self.RUN_BOTTOM,
                           "pounce": self.RUN_BOTTOM, "beg": DOG_BOTTOM,
                           "hold": DOG_BOTTOM, "turn": self.RUN_BOTTOM,
                           "push": DOG_BOTTOM}
        # 坐姿（idle）脚底落在哪条线上：推窗口等"站着不动"的动作都对齐到这里
        idle_im = self.sprites["idle"]
        self.ground = DOG_BOTTOM - (idle_im.height - alpha_bottom(idle_im))

        # 表情帧：摸头/惊吓/舔嘴/困倦/打哈欠/露肚皮/微转头，画布统一 292 高、脚底 284
        self.faces = {
            "pet_0": load_sprite("pet_0", None, crop=False),
            "pet_1": load_sprite("pet_1", None, crop=False),
            "pet_2": load_sprite("pet_2", None, crop=False),
            "pet_3": load_sprite("pet_3", None, crop=False),
            "startle": load_sprite("startle_0", None, crop=False),
            "lick": load_sprite("lick_0", None, crop=False),
            "sleepy": load_sprite("sleepy_0", None, crop=False),
            "yawn": load_sprite("yawn_0", None, crop=False),
            "belly_0": load_sprite("belly_0", None, crop=False),
            "belly_1": load_sprite("belly_1", None, crop=False),
            "head_l": load_sprite("head_l", None, crop=False),
            "head_r": load_sprite("head_r", None, crop=False),
        }
        self.face_foot = {k: alpha_bottom(im) for k, im in self.faces.items()}

        # 装扮：整套"形象帧"，不是往身上贴图。每套都有
        #   坐姿 / 张嘴（喘气、也是"汪一声"）/ 闭眼（摸头、蹭）/ 困（犯困）
        # 四套一律四帧，缺帧就沿用上一张，绝不出现"穿这套不会张嘴"的情况。
        self.outfits = {}
        for _name, _files in (("hat", ("hat_0", "hat_1", "hat_2", "hat_3")),
                              ("scarf", ("scarf_0", "scarf_1", "scarf_2", "scarf_3")),
                              ("vest", ("vest_0", "vest_1", "vest_2", "vest_3")),
                              ("collar", ("collar_0", "collar_1", "collar_2", "collar_3"))):
            _fr = []
            for _f in _files:
                if os.path.exists(os.path.join(ASSETS, _f + ".png")):
                    _im = load_sprite(_f, None, crop=False)
                elif _fr:
                    _im = _fr[-1]
                else:
                    _im = load_sprite(_f, None, crop=False)
                _fr.append(_im)
            self.outfits[_name] = {"idle": _fr[0], "open": _fr[1],
                                   "pet": _fr[2], "sleepy": _fr[3]}
        self.outfit_foot = {k: {r: alpha_bottom(im) for r, im in v.items()}
                            for k, v in self.outfits.items()}

        # 转头帧：每套两张（朝左 + 镜像朝右）。不穿衣服时是 5 档真转头，
        # 穿装扮时用整帧转头图，视线超过一档时直接换帧。
        self.outfit_look = {}
        for _name in self.outfits:
            if not os.path.exists(os.path.join(ASSETS, "%s_look_l.png" % _name)):
                continue
            _l = load_sprite("%s_look_l" % _name, None, crop=False)
            if os.path.exists(os.path.join(ASSETS, "%s_look_r.png" % _name)):
                _r = load_sprite("%s_look_r" % _name, None, crop=False)   # 画了右转就用画的
            else:
                _r = _l.transpose(Image.FLIP_LEFT_RIGHT)                  # 否则镜像顶上
            self.outfit_look[_name] = {"l": _l, "r": _r}
            self.outfit_foot[_name]["look_l"] = alpha_bottom(_l)
            self.outfit_foot[_name]["look_r"] = alpha_bottom(_r)

        # 装扮的动作帧：跑 4 帧 + 讨要/叼球/前扑/趴睡/惊吓/翻肚/推窗
        # 抠图时已按基准帧对齐画布和底边，缺哪张就跳过（调用处回落到底图）
        self.outfit_act = {}
        self.outfit_act_foot = {}
        for _name in self.outfits:
            _act, _ft = {}, {}
            for _k in OUTFIT_ACTS:
                if not os.path.exists(os.path.join(ASSETS, f"{_name}_{_k}.png")):
                    continue
                _im = load_sprite(f"{_name}_{_k}", None, crop=False)
                _ref = self._act_ref(_k)
                # 同一套衣服的同一动作，大小必须和没穿衣服那张一致。
                # 帽子天生高出一截（帽尖），所以只拿"没帽子的三套"来对高度。
                if _ref is not None and _name != "hat" and _k not in ("turn_0", "turn_1"):
                    _im = self._fit_scale(_im, _ref)
                _act[_k] = _im
                _ft[_k] = alpha_bottom(_im)
            self.outfit_act[_name] = _act
            self.outfit_act_foot[_name] = _ft
        self._act_flip_cache = {}

        # 转身组的"正面"那格直接用坐姿帧摆进去：转身坐下时最后这一步就是坐姿本身，
        # 转身组正面格由坐姿帧生成，与坐姿是同一张图。
        # 画布要按"最高的那张"来定：戴帽子的坐姿比侧身格高，照抄侧身格画布会把帽尖裁掉。
        for _kind in self.outfits:
            _a = self.outfit_act.get(_kind, {})
            if "turn_0" in _a and "turn_1" in _a:
                _t1 = _a["turn_1"]
                _idle = self.outfits[_kind]["idle"]
                _ib = _idle.getbbox() or (0, 0, _idle.width, _idle.height)
                # 脚底线要留够坐姿那一格的高度，否则 pose_into 会把帽尖顶出画布
                _foot = max(alpha_bottom(_t1), (_ib[3] - _ib[1]) + 6)
                _w = max(_t1.width, _idle.width)
                _h = _foot + 4
                _a["turn_1"] = pose_into(_t1, _w, _h, _foot)
                _a["turn_0"] = pose_into(_idle, _w, _h, _foot)
                self.outfit_act_foot[_kind]["turn_0"] = alpha_bottom(_a["turn_0"])
                self.outfit_act_foot[_kind]["turn_1"] = alpha_bottom(_a["turn_1"])
        _t1 = self.figs["turn"][1]
        self.figs["turn"][0] = pose_into(self.sprites["idle"], _t1.width, _t1.height,
                                        alpha_bottom(_t1))
        self.fig_flip["turn"][0] = self.figs["turn"][0].transpose(Image.FLIP_LEFT_RIGHT)
        self.foot["turn"] = max(alpha_bottom(im) for im in self.figs["turn"])

        # 木牌 / 气泡 / 小图标的底图（美术出的，文字另画上去）
        self.skin_board = load_sprite("board")
        self.skin_bubble = load_sprite("bubble")
        self.ico = {"tomato": load_sprite("ico_tomato"), "glass": load_sprite("ico_glass")}
        self._skin_cache = {}

        self.paw = load_sprite("paw", 32)      # 和键帽差不多大
        self.paw_flip = self.paw.transpose(Image.FLIP_LEFT_RIGHT)
        self.ball = load_sprite("ball", 50)
        self.ball_pos = None

        self.kb = make_keyboard()
        self.kb_alpha = 0.0          # 进入动画淡入
        self.w, self.h = self._window_size()

        # 状态
        self.start_time = now_t()
        self.last_input = now_t()
        self.sleeping = False
        self.bark_until = 0.0
        self.look = 0
        # 两只爪子：0=左（键盘左半边）1=右（右半边），各有自己的目标位置
        paw_y = KEY_RECTS["F"][1] + KEY_H * 0.55
        self.paws = [
            {"x": KEY_RECTS["F"][0] + KEY_W / 2, "y": paw_y,
             "tx": KEY_RECTS["F"][0] + KEY_W / 2, "ty": paw_y, "until": 0.0},
            {"x": KEY_RECTS["J"][0] + KEY_W / 2, "y": paw_y,
             "tx": KEY_RECTS["J"][0] + KEY_W / 2, "ty": paw_y, "until": 0.0},
        ]
        self.keycaps = []
        self.keys_down = set()
        self.cursor = (0, 0)
        self.fetch = None
        self.stroll = None
        self.motion = {"dx": DOG_CENTER, "run": False, "face": 1, "jump": 0.0, "bob": 0.0}
        self.mischief_until = 0.0
        self.push = None              # 推窗口动画状态（瞄准/抬爪/发力/收势）

        # ---- 养成 / 互动状态（数值都存 config，关掉再开还认得你） ----
        self.mood = float(self.cfg.get("mood", 0.62))
        self.energy = float(self.cfg.get("energy", 0.78))
        self.hunger = float(self.cfg.get("hunger", 0.22))
        self.pet_count = int(self.cfg.get("pet_count", 0))
        self.ball_count = int(self.cfg.get("ball_count", 0))
        self.push_count = int(self.cfg.get("push_count", 0))
        self.unlocked = list(self.cfg.get("unlocked", []))
        self.petting = None           # {"t0":…, "last":…, "counted":bool}
        self.pet_anim = 0.0           # 摸头动作的相位（换帧用）
        self.hearts = []              # 飘起来的小爱心
        self.next_heart = 0.0
        self.startle = None           # {"t0":…}
        self.ambient = None           # {"kind","t0","dur","alpha","progress","lean"}
        self.next_ambient = now_t() + _ambient.next_gap()
        self._last_ambient_kind = None
        # --- v3.1 全屏四档策略运行时状态 ---
        self._fs_mode = _fullscreen.normalize_mode(self.cfg.get("fullscreen_mode"))
        self._fs_votes = _fullscreen.VoteBox(enter_votes=2, exit_votes=1)
        self._peeker_active = False
        self._peeker_hover = False
        self._peeker_expanded_until = 0.0
        self._peeker_expanded = False
        self._saved_pos = None
        self._hidden_by_fullscreen = False
        self._next_fs_check = 0.0
        self.belly = None             # 彩蛋：翻肚皮 {"t0":…}
        self.bubble = None            # 头顶气泡 {"text":…, "until":…, "kind":…}
        self.tomato = None            # 番茄钟 {"end":…, "total":…}
        self.tomato_done_until = 0.0
        self.remind_next = 0.0
        self._todo_pending = 0.0      # "办完啦"演完再翻下一条
        self._bubble_rect = None      # 气泡在画布上的位置（点它 = 办完）
        self.todo_items = []
        self.todo_loaded_at = 0.0
        self.next_todo_pop = now_t() + 20
        self.clock_hour = -1
        self.battery_low = None       # None / {"pct":…}
        self.next_power_check = 0.0
        self.accessory = self.cfg.get("accessory", "auto")
        self.days_away = 0
        self.unlock_toast = None      # {"text":…,"until":…}
        self.pointer_speed = 0.0
        self._prev_cursor = None
        self._cursor_t = now_t()
        self.startle_cd = 0.0
        self.last_click_t = 0.0
        self.acc_cache = {}
        self.next_monitor_check = 0.0
        self.clock_until = 0.0
        self.next_lazy = now_t() + 45.0
        self._last_update = now_t()
        self._last_save = now_t()
        self._pet_px = self._pet_py = None
        self._pet_acc = 0.0           # 头部蹭动累计（够 70px 才起手）
        self._pet_still = 1.0         # 停手计时
        self._pet_after_until = 0.0   # 手拿开后"余韵"表情的截止时间
        self._pet_hover = 0.0         # 先停在头上的时长（>=0.14s 才允许开始摸）
        self._pet_calm_until = 0.0    # 摸完这段时间内不判惊吓
        self._look_cand = 0
        self._look_cand_t = 0.0
        self._last_dx = DOG_CENTER
        # 隔了几天没见
        try:
            last = float(self.cfg.get("last_seen", 0) or 0)
            self.days_away = int(max(0, (time.time() - last) // 86400)) if last else 0
        except Exception:
            self.days_away = 0

        self.exiting = False
        self.canvas = Image.new("RGBA", (BASE_W, BASE_H), (0, 0, 0, 0))
        self.alpha_small = None

    def _window_size(self):
        return (round(BASE_W * self.scale), round(BASE_H * self.scale))

    # ------------------------------------------------------------ 声音
    def play(self, name):
        if name == "bark" and not self.cfg.get("sound_bark", True):
            return
        if name == "key" and not self.cfg.get("sound_key", True):
            return
        path = os.path.join(SOUNDS, name + ".wav")
        if not os.path.exists(path):
            return
        _sound.play_wav(path)

    # ------------------------------------------------------------ 输入轮询
    def poll_input(self):
        now = now_t()
        # 键盘：独立采样线程以 120Hz 保留"按下边沿"，短按键不会在两次渲染之间丢失
        sampler = _input_poll.get_sampler(list(VK_CHAR.keys()))
        new_keys = sampler.drain_new_keys()
        self.keys_down = sampler.pressed_keys()
        for vk in new_keys:
            ch = VK_CHAR.get(vk)
            if not ch:
                continue
            self.last_input = now
            if self.sleeping:
                self.sleeping = False
                self.kb_alpha = min(1.0, self.kb_alpha)
            x, y, w, h = key_rect(ch)
            self._paw_press(x + w / 2, y + h * 0.55, now)
            self.keycaps.append({"ch": ch, "x": x + w / 2, "y": y, "t0": now})
            if len(self.keycaps) > 14:
                self.keycaps = self.keycaps[-14:]
            self.play("key")

        # 鼠标：同样取自采样快照，不额外再打一次 Win32 调用
        self.cursor = sampler.cursor()
        if not hasattr(self, "_last_cursor"):
            self._last_cursor = self.cursor
        if self.cursor != self._last_cursor:
            self.last_input = now
            if self.sleeping:
                self.sleeping = False
            self._last_cursor = self.cursor

        # 闲置入睡
        idle = now - self.last_input
        if not self.sleeping and self.cfg.get("sleep_minutes", 2) > 0:
            if idle > self.cfg["sleep_minutes"] * 60:
                self.sleeping = True

        # 多屏：光标跑到别的屏上，狗也跟着搬过去（只在"贴右下角"的模式下）
        if now >= getattr(self, "next_monitor_check", 0.0):
            self.next_monitor_check = now + 1.5
            if self.cfg.get("pos", [0, 0]) == [0, 0] and not getattr(self, "dragging", False) \
                    and not (self.fetch or self.stroll or self.push):
                ax, ay = self._auto_pos()
                if abs(ax - self.win_x) > 4 or abs(ay - self.win_y) > 4:
                    self.move_to(ax, ay)

    # ------------------------------------------------------------ 每帧更新
    def update(self, now):
        # 键盘淡入（开场动画时）
        target = 1.0 if (self.cfg.get("show_keyboard", True) and not self.sleeping) else 0.0
        self.kb_alpha += (target - self.kb_alpha) * 0.30
        if target == 0.0 and self.kb_alpha < 0.12:
            self.kb_alpha = 0.0          # 收尾归零，避免残留半透明残影
        if target == 1.0 and self.kb_alpha > 0.94:
            self.kb_alpha = 1.0

        # 视线朝向：把光标位置换算到窗口坐标系（五档：-2..2）
        cx = self.cursor[0] - self.win_x
        dx = cx - DOG_CENTER * self.scale
        if self.sleeping:
            cand = 0
        elif dx < -210 * self.scale:
            cand = -2
        elif dx < -64 * self.scale:
            cand = -1
        elif dx > 210 * self.scale:
            cand = 2
        elif dx > 64 * self.scale:
            cand = 1
        else:
            cand = 0
        # 加点阻尼：光标压在阈值上时不至于来回跳帧（要稳定 0.14s 才换）
        if cand != self.look:
            if self._look_cand != cand:
                self._look_cand, self._look_cand_t = cand, now
            elif now - self._look_cand_t > 0.14:
                self.look = cand
        else:
            self._look_cand = cand

        # 键帽飘字清理
        self.keycaps = [k for k in self.keycaps if now - k["t0"] < 0.75]
        # 推窗口动画收尾
        if self.push and now - self.push["t0"] > 2.20:
            self.push = None
        # 两只爪子朝目标滑
        self._paws_update(now)

        # ---------------- 隐状态：慢慢衰减，摸一摸、玩一玩会长回来 ----
        dt = min(0.10, max(0.0, now - getattr(self, "_last_update", now)))
        self._last_update = now
        busy = bool(self.fetch or self.stroll or self.push or self.belly)
        e_rate = 0.020 if (self.sleeping or self.petting) else (-0.012 if busy else -0.004)
        self.energy = clampf(self.energy + e_rate * dt)
        self.hunger = clampf(self.hunger + 0.0016 * dt)
        drift = -0.005 if (busy or self.hunger > 0.85) else 0.0015
        self.mood = clampf(self.mood + drift * dt)

        # ---------------- 摸头：先停稳，再连续蹭，才算 ----------------
        # ① 光标要在头顶停住一小会儿（默认 0.28s）；② 之后连续移动才起手；
        # ③ 摸完离开不算惊吓（有过一次摸头，就安静一段时间）。
        head_l = self.win_x + (self.motion["dx"] - 104) * self.scale
        head_r = self.win_x + (self.motion["dx"] + 104) * self.scale
        head_t = self.win_y + 132 * self.scale
        head_b = self.win_y + 315 * self.scale
        mx, my = self.cursor
        on_head = head_l <= mx <= head_r and head_t <= my <= head_b
        busy_now = bool(self.fetch or self.stroll or self.push or self.belly or self.sleeping)

        if self._pet_px is None:                     # 第一帧没有上一位置，先记下
            self._pet_px, self._pet_py = mx, my
        step = math.hypot(mx - self._pet_px, my - self._pet_py)
        self._pet_px, self._pet_py = mx, my
        spd = step / max(dt, 0.008)                  # 光标速度 px/s

        # ① "停在头上"计时：只有几乎不动才算停稳（0.14s 就够，太慢会让人觉得"摸不动"）
        if on_head and not busy_now and step <= 2.2:
            self._pet_hover += dt
        elif not on_head:
            self._pet_hover = 0.0                    # 离开头部就重新计
        hovered = self._pet_hover >= 0.14

        # ② 停稳之后的连续移动才算"在蹭"；慢速轻蹭不用等那一下停稳，多快都不拦（>1800px/s 当划过去）
        gentle = 0.35 < step and spd < 900
        stroke = (0.35 < step and spd < 1800) and (hovered or gentle)
        if spd >= 1800:                              # 猛地划过：清零
            self._pet_acc = 0.0
            self._pet_still = 1.0
            self._pet_hover = 0.0

        if on_head and not busy_now:
            if stroke:
                self._pet_acc = min(600.0, getattr(self, "_pet_acc", 0.0) + step)
                self._pet_still = 0.0
            else:
                self._pet_still = getattr(self, "_pet_still", 0.0) + dt
                self._pet_acc = max(0.0, getattr(self, "_pet_acc", 0.0) - 260 * dt)
        else:
            self._pet_still = getattr(self, "_pet_still", 0.0) + dt
            self._pet_acc = max(0.0, getattr(self, "_pet_acc", 0.0) - 900 * dt)
            self._pet_hover = 0.0

        if self.petting is None and self._pet_acc >= 46 and self._pet_still < 0.32:
            self.petting = {"t0": now, "last": now, "move": 0.0}
            self._pet_acc = 0.0                      # 起手那一段不重复计数
            self.next_heart = min(self.next_heart, now + 0.10)
        if self.petting is not None:
            # 摸的过程中一直"安静"：手拿开、往回走都不算别的
            self._pet_calm_until = now + 1.30
            manual = bool(self.petting.get("manual")) and now - self.petting["t0"] < 1.60
            if not manual and (busy_now or self._pet_still > 0.50):
                self.petting = None
                self._pet_acc = 0.0                  # 收手：这一次蹭算结束
                self._pet_after_until = now + 0.50   # 手拿开后继续显示满足表情 0.5 秒
                self._pet_calm_until = now + 1.30
            elif manual:
                # 菜单里点的"摸摸头"：这几秒一直眯眼、飘爱心，到点自己收
                self.petting["last"] = now
                if now >= self.next_heart:
                    self._spawn_heart(now)
                    self.next_heart = now + HEART_SPAWN
            else:
                self.petting["last"] = now
                self.petting["move"] += step
                self.energy = clampf(self.energy + step * 0.00004)
                self.mood = clampf(self.mood + step * 0.00007)
                if stroke and now >= self.next_heart:
                    self._spawn_heart(now)
                    self.next_heart = now + HEART_SPAWN
                if self.petting["move"] > 420 and not self.petting.get("counted"):
                    self.petting["counted"] = True    # 蹭够一段算一次
                    self.pet_count += 1
                    self.mood = clampf(self.mood + 0.035)
                    self.cfg["pet_count"] = self.pet_count
                    self._check_unlock(now)

        # ---------------- 惊吓动作已移除，快速划过的鼠标不做处理 ----
        self._prev_cursor = self.cursor
        self._cursor_t = now
        self.startle = None

        # ---------------- 打滚 / 待机小动作 ----------------
        if self.belly and now - self.belly["t0"] > 3.45:
            self.belly = None
        # v3.1：表情按 enter/hold/exit/ended 四段走，alpha 由纯函数算好；
        # 渲染与清理读同一份状态，不会再出现"画面已回坐姿、状态还没清"的错位。
        if self.ambient:
            ph, alpha, prog = _ambient.phase(
                self.ambient["t0"], self.ambient["dur"], now,
                self.ambient.get("fade_in", _ambient.FADE_IN),
                self.ambient.get("fade_out", _ambient.FADE_OUT))
            self.ambient["alpha"] = alpha
            self.ambient["progress"] = prog
            if ph == "ended":
                self.ambient = None
                self.next_ambient = now + _ambient.next_gap()
        busy = bool(self.petting or self.fetch or self.stroll or self.push
                    or self.belly or self.startle or self.ambient
                    or self._peeker_active)
        # 必须等当前动作 ended 之后才允许起下一个：否则 next_ambient 已过期的
        # 那几秒里每帧都会 _pick_ambient()，把 t0 重置成 now，alpha 永远停在 0。
        if (self.ambient is None
                and _ambient.should_start(now, self.next_ambient,
                                          self.cfg.get("ambient_enabled", True),
                                          busy, self.sleeping)):
            self._pick_ambient(now)

        # ---------------- 活跃缓冲：摸过之后短时间内不趴下 ----------------
        if self.petting:
            self.next_lazy = now + 26.0
        elif not hasattr(self, "next_lazy"):
            self.next_lazy = now + 40.0
        laziness = getattr(self, "next_lazy", now)

        # ---------------- 番茄钟 ----------------
        if self.tomato:
            left = self.tomato["end"] - now
            if left <= 0:
                mins = int(self.tomato.get("total", 1500) // 60)
                self.tomato = None
                self.tomato_done_until = now + 9.0
                self.bubble = {"text": f"专注 {mins} 分钟完成！", "until": now + 9.0, "kind": "done"}
                self.mood = clampf(self.mood + 0.12)
                self.play("bark")
                threading.Timer(0.9, lambda: self.play("bark")).start()
                for i in range(8):
                    threading.Timer(0.18 * i, lambda: self._spawn_heart(now_t())).start()

        # ---------------- 久坐提醒（默认关） ----------------
        if self.cfg.get("remind_on", False):
            if not self.remind_next:
                gap = max(5, int(self.cfg.get("remind_minutes", 45))) * 60
                self.remind_next = now + gap
            elif now >= self.remind_next:
                self.remind_next = now + max(5, int(self.cfg.get("remind_minutes", 45))) * 60
                self.do_remind()

        # ---------------- 头顶待办气泡 ----------------
        self.bubble = self.bubble if (self.bubble and now < self.bubble["until"]) else None
        if getattr(self, "_todo_pending", 0.0) and now >= self._todo_pending:
            self._todo_pending = 0.0                  # "打勾"演完，再翻下一条
            nxt = self._next_todo()
            if nxt and self.cfg.get("todo_on", False):
                self.bubble = {"text": nxt, "until": now + 9.0, "kind": "todo"}
                self.next_todo_pop = now + 9.5
        if self.cfg.get("todo_on", False):
            if now - self.todo_loaded_at > 12 or not self.todo_items:
                self._load_todo()
            if self.bubble is None and not getattr(self, "_todo_pending", 0.0) \
                    and now >= self.next_todo_pop:
                item = self._next_todo()
                if item:
                    self.bubble = {"text": item, "until": now + 9.0, "kind": "todo"}
                    self.next_todo_pop = now + 9.5
                else:
                    self.next_todo_pop = now + 60
        else:
            self.next_todo_pop = now + 20

        # ---------------- 整点看表 ----------------
        if self.cfg.get("clock_on", True) and not self.sleeping:
            h = time.localtime().tm_hour
            if self.clock_hour < 0:
                self.clock_hour = h
            elif h != self.clock_hour:
                self.clock_hour = h
                self.clock_until = now + 6.0
                if self.ambient is None:
                    # clock 不是表情，不参与淡入淡出；补齐字段免得 update()
                    # 把默认的 1.5/2.0 秒套到这个 6 秒占位上。
                    self.ambient = {"kind": "clock", "t0": now, "dur": 6.0,
                                    "lean": 0.0, "alpha": 1.0, "progress": 0.0,
                                    "fade_in": 0.0, "fade_out": 0.0}
        if getattr(self, "clock_until", 0.0) and now > self.clock_until:
            self.clock_until = 0.0

        # ---------------- 电量 ----------------
        if self.cfg.get("battery_on", True):
            self._check_power(now)
        else:
            self.battery_low = None

        # ---------------- 住处太小：偶尔趴着休息 ----------------
        if (not self.sleeping and self.energy < 0.22 and now > laziness
                and self.ambient is None and self.petting is None
                and self.fetch is None and self.stroll is None and self.push is None
                and self.belly is None and self.startle is None):
            self.energy = clampf(self.energy + 0.22)
            self.sleeping = True
            self.last_input = now - self.cfg.get("sleep_minutes", 2) * 60

        # 解锁提示到期
        if self.unlock_toast and now > self.unlock_toast["until"]:
            self.unlock_toast = None
        # 爱心飘完就清掉
        self.hearts = [h for h in self.hearts if now - h["t0"] < 2.2]

        # 每两分钟把养成进度落盘，异常退出也不至于一次全丢
        if now - getattr(self, "_last_save", 0) > 120:
            self._last_save = now
            self.cfg.update({"mood": round(self.mood, 3), "energy": round(self.energy, 3),
                             "hunger": round(self.hunger, 3), "pet_count": self.pet_count,
                             "ball_count": self.ball_count, "push_count": self.push_count,
                             "unlocked": self.unlocked, "last_seen": time.time()})
            save_config(self.cfg)

    # ------------------------------------------------------------ 渲染
    def _draw_keyboard(self, canvas, now):
        if self.kb_alpha <= 0.02:
            return
        paste_rgba(canvas, fade(self.kb, self.kb_alpha), (0, 0))
        for k in self.keycaps:
            if now - k["t0"] < 0.35:
                im, pos = lit_key_image(k["ch"])
                paste_rgba(canvas, fade(im, self.kb_alpha), pos)

    def compose(self, now):
        canvas = Image.new("RGBA", (BASE_W, BASE_H), (0, 0, 0, 0))

        self.motion, self.ball_pos = self._motion(now)
        # 步频跟着实际位移走：走多远放几帧，脚就不会"打滑"
        fig = self.motion.get("fig")
        if fig in self.px_per_frame:
            step = abs(self.motion["dx"] - self._last_dx) / self.px_per_frame[fig]
            self.phase[fig] = (self.phase[fig] + step) % len(self.figs[fig])
        self._last_dx = self.motion["dx"]
        body, bx, by = self._body_frame(now)
        front = self.motion.get("front", False)      # 跑动/追球时狗画在键盘前面

        if not front:
            paste_rgba(canvas, body, (round(bx), round(by)))
        self._draw_keyboard(canvas, now)
        if front:
            paste_rgba(canvas, body, (round(bx), round(by)))

        self._draw_keycaps(canvas, now)
        self._draw_ball(canvas, now)
        if (self.kb_alpha > 0.0 and not self.sleeping and not front
                and self.fetch is None and self.stroll is None and self.push is None):
            self._draw_paws(canvas, now)
        self._draw_effects(canvas, now)

        # 缩放
        if self.scale != 1.0:
            canvas = canvas.resize((self.w, self.h), Image.BILINEAR)
        return canvas

    def _ground_lerp(self, p):
        """跑动站位（键盘前 RUN_BOTTOM）→ 坐姿脚底线，按 p 平滑滑过去。

        终点必须正好是坐姿那条线（self.ground），这样最后一格和下一秒的 idle 是同一个位置。
        """
        p = 0.0 if p < 0 else (1.0 if p > 1 else p)
        k = p * p * (3 - 2 * p)
        return self.RUN_BOTTOM + (self.ground - self.RUN_BOTTOM) * k

    def _pose_key(self, now):
        """当前这一帧属于哪个"姿势段"（调试/自检用；渲染已经不再按它叠化）。"""
        if self.motion.get("settle") is not None:
            return "settle"
        if self.push and now - self.push["t0"] < 1.72:
            return "push"
        if self.sleeping:
            return "sleep"
        if self.belly and now - self.belly["t0"] < 3.40:
            return "belly"
        if self.petting:
            return "pet"
        if self.ball_pos:
            ph = self.motion.get("phase")
            if not ph:
                ph = "hold" if self.ball_pos.get("hold") else "misc"
            return "ball:" + ph
        if self.ambient and now - self.ambient["t0"] < self.ambient["dur"]:
            return "ambient:" + str(self.ambient.get("kind"))
        f = self.motion.get("fig")
        if f:
            return "fig:" + f
        if self.motion.get("run"):
            return "run"
        return "idle"

    # 姿势之间一律硬切：叠化是把两张分别画的图半透明叠在一起，必然重影（"闪"）。
    # 唯一要做的是保证"演完那一格"和"坐姿那一格"是同一张图、同一个位置，
    # 所以所有动作收尾都落到 _sit_body() 上，交接处像素级一致。

    def _body_frame(self, now):
        return self._body_raw(now)

    def _sit_body(self, now, m, bottom=None):
        """坐姿的唯一出口：整套形象帧 + 视线轻转 + 呼吸 + 汪一声的小顶。

        所有动作（跑圈、扔球、推窗、翻肚、趴睡、叫一声）演完都收到这一帧上，
        bottom 给定时按那条线贴地（收尾往下滑的那几帧用），否则用坐姿线 self.ground。
        """
        t = now - self.start_time
        base = self.ground if bottom is None else bottom
        dress = self._outfit_kind()
        barking = now < self.bark_until
        look = self.look
        if self.ball_pos:                            # 球在场：头跟着球转
            look = 2 if self.ball_pos["x"] > m["dx"] else -2
        turned = False
        if dress:
            # 原版是 barking or _pant_blip(t) 的二元换帧：每 6.4 秒 idle -> open
            # -> idle 两次硬切，且只有穿装扮时才走这条，是「突然笑一下」的主因。
            # v3.1.2 曾改成把 open 按 alpha 叠到 idle 上，但两张张嘴/闭嘴帧叠加
            # 会同时看见两个半透明嘴 —— 用户说的"重影"也包括这里。
            # v3.1.3：**整帧直显**，只用连续曲线驱动这一张帧的轻微缩放/下沉。
            _lk = self.outfit_look.get(dress) or {}
            _side = "l" if look <= -2 else ("r" if look >= 2 else None)
            if _side and _lk.get(_side) is not None and not barking:
                body = _lk[_side]                     # 真转头帧：头偏过去、眼珠朝侧
                foot = self.outfit_foot[dress]["look_" + _side]
                turned = True
            else:
                body = self._dressed(dress, "idle")
                foot = self.outfit_foot[dress]["idle"]
            pa = _ambient.pant_alpha(t) if not barking else 0.0
            if barking:
                # 叫一声是明确的用户动作，张嘴配气泡和音效，保持整帧
                body = self._dressed(dress, "open")
                foot = self.outfit_foot[dress]["open"]
                turned = False
            elif pa > 0.001:
                opened = self._dressed(dress, "open")
                if opened is not None:
                    scale, _sink = _ambient.morph(pa)
                    oh = opened.height
                    w2, h2 = (max(1, round(opened.width * scale)),
                              max(1, round(oh * scale)))
                    body = (opened.resize((w2, h2), Image.BILINEAR)
                            if (w2, h2) != (opened.width, oh) else opened)
                    foot = self.outfit_foot[dress]["open"] * (h2 / max(1, oh))
                    turned = False                    # 换帧了，按普通帧做旋转/平移
        else:
            if barking:
                body = self.sprites["bark"]
            elif self.ball_pos and abs(self.ball_pos["x"] - DOG_CENTER) > 26:
                body = (self.sprites["look_right"] if self.ball_pos["x"] > DOG_CENTER
                        else self.sprites["look_left"])
            elif self.look <= -2:
                body = self.sprites["look_left"]
            elif self.look == -1:
                body = self.faces["head_l"]
            elif self.look == 1:
                body = self.faces["head_r"]
            elif self.look >= 2:
                body = self.sprites["look_right"]
            else:
                body = self.sprites["idle"]
            foot = alpha_bottom(body)
        if turned:                                   # 已经是转过去的画，就不要再叠旋转/平移
            deg = 0.0
            shift = 0.0
        else:
            deg = (-1.9, -1.0, 0.0, 1.0, 1.9)[look + 2]
            shift = (-5.0, -2.6, 0.0, 2.6, 5.0)[look + 2]
        flip = getattr(self, "_dress_flip", 0.0) - now   # 刚换装：抖一下毛
        if flip > 0:
            q = 1.0 - flip / 0.45
            deg += math.sin(q * 26.0) * 2.2 * (1 - q)
            shift += math.sin(q * 22.0) * 2.4 * (1 - q)
        rot, ox, oy = self._rot_bottom(body, deg)
        by = base - foot + oy + math.sin(t * 2.2) * 1.0
        if barking:                                  # 汪一声：身子往下一顶、再起来（两下）
            by -= 1.8 + 1.6 * abs(math.sin(t * 9.0))
        return rot, m["dx"] - rot.width / 2 + ox + shift, by - m.get("jump", 0.0)

    def _body_raw(self, now):
        t = now - self.start_time
        m = self.motion
        sk = m.get("settle")
        if sk is not None and not self.push and not self.sleeping:   # 收尾：落到坐姿（可指定贴地线）
            return self._sit_body(now, m, bottom=sk)
        if t < 1.80:                                  # 从左边跑进来（大步幅快跑）
            p = min(1.0, t / 1.80)
            ease = 1 - (1 - p) ** 3
            dx = -90 + ease * (DOG_CENTER + 90)
            frames = self._act_run() or self.run_frames
            body = frames[int((dx + 90) / 24) % len(frames)]
            return body, dx - body.width / 2, DOG_BOTTOM - self.run_foot
        if self.sleeping:
            body = self._act("sleep") or self.sprites["sleep"]
            bx = DOG_CENTER - body.width / 2
            by = BASE_H - 8 - body.height + math.sin(t * 1.6) * 1.2
            return body, bx, by
        if self.push:
            pt = now - self.push["t0"]
            _d = self._outfit_kind()
            idle = (self._dressed(_d, "idle") if _d else None) or self.sprites["idle"]
            pu = self._act("push") or self.figs["push"][0]
            pfoot = self._act_foot("push", self.foot["push"])
            py = self.ground - pfoot
            iy = self.ground - alpha_bottom(idle)
            ix = m["dx"] - idle.width / 2
            px = m["dx"] - pu.width / 2
            if pt < 0.34:                             # 0 坐好，注意到那个窗口
                return idle, ix, iy
            if pt < 0.46:                             # 1 蓄力：坐姿往下一沉（脚不动）
                k = (pt - 0.34) / 0.12
                h2 = round(idle.height * (1 - 0.045 * k))
                w2 = round(idle.width * (1 + 0.025 * k))
                sq = idle.resize((w2, h2), Image.BILINEAR)
                foot = alpha_bottom(idle)
                return sq, m["dx"] - w2 / 2, self.ground - foot * (h2 / idle.height)
            if pt < 1.72:                             # 2 三下：顶住 → 压 → 松，跟着窗口一起走
                press = 0.0
                for st in self.PUSH_SHOVES:
                    if st <= pt < st + 0.30:
                        k = (pt - st) / 0.30
                        press = 2.6 * math.sin(math.pi * k)
                        break
                tremble = math.sin(pt * 46.0) * 0.7
                by = py + press - 1.4 + tremble
                if press > 0.15:                      # 发力时身体压扁一点（脚不动）
                    k = press / 2.6
                    w2 = round(pu.width * (1 + 0.014 * k))
                    h2 = round(pu.height * (1 - 0.020 * k))
                    squashed = pu.resize((w2, h2), Image.BILINEAR)
                    by = py + pfoot * (1 - h2 / pu.height) + press - 1.4 + tremble
                    return squashed, m["dx"] - w2 / 2, by
                return pu, px, by
            return self._sit_body(now, m)              # 3 收爪回坐姿，装无辜
        idle_now = self.fetch is None and self.stroll is None
        if idle_now and self.belly:                   # 彩蛋：翻肚皮打滚
            bt = now - self.belly["t0"]
            sit, sit_foot = self._sit_frame()
            if bt < 0.55:                             # 翻身下去：坐姿压扁 → 肚皮
                k = bt / 0.55
                body = sit
                h2 = max(1, round(body.height * (1 - 0.30 * k)))
                w2 = round(body.width * (1 + 0.10 * k))
                sq = body.resize((w2, h2), Image.BILINEAR)
                return sq, m["dx"] - w2 / 2, self.ground - sit_foot
            if bt < 2.90:                             # 躺着左右蹭（一张图 + 轻微转/呼吸，避免两帧硬切）
                k2 = bt - 0.55
                sway = math.sin(k2 * 5.4) * 3.0
                breathe = 1.0 + 0.012 * math.sin(k2 * 3.6)
                body = self._act("belly") or self.faces["belly_0"]
                h2 = max(1, round(body.height * breathe))
                if h2 != body.height:
                    body = body.resize((body.width, h2), Image.BILINEAR)
                rot, ox, oy = self._rot_bottom(body, sway)
                return rot, m["dx"] - rot.width / 2 + ox, \
                    self.ground - self._act_foot("belly", self.face_foot["belly_0"]) - 20 + oy
            if bt < 3.40:                             # 爬起来
                k = (bt - 2.90) / 0.50
                body = sit
                h2 = max(1, round(body.height * (0.70 + 0.30 * k)))
                w2 = round(body.width * (1.10 - 0.10 * k))
                sq = body.resize((w2, h2), Image.BILINEAR)
                return sq, m["dx"] - w2 / 2, self.ground - sit_foot * (h2 / body.height)
            return self._sit_body(now, m)              # 爬起来了，落到坐姿上
        if idle_now and now < self.bark_until:        # 汪一声优先：盖过摸头余韵/哈欠/犯困
            return self._sit_body(now, m)
        if idle_now and self.petting:                 # 摸头：闭眼、歪头、跟着手转
            cx = (self.cursor[0] - self.win_x) / self.scale if self.scale else DOG_CENTER
            rel = (cx - m["dx"]) / 60.0               # 手在头的哪一侧
            dress = self._outfit_kind()
            if dress:                                 # 穿着衣服：用装扮自己的闭眼帧
                body = self._dressed(dress, "pet")
                foot = self.outfit_foot[dress]["pet"]
            else:
                if rel < -0.55:
                    key = "pet_2"
                elif rel > 0.55:
                    key = "pet_3"
                else:
                    key = "pet_1" if math.sin((now - self.petting["t0"]) * 5.2) > 0 else "pet_0"
                body = self.faces[key]
                foot = self.face_foot[key]
            wob = math.sin((now - self.petting["t0"]) * 7.0) * 1.8
            rot, ox, oy = self._rot_bottom(body, wob)
            # 手在左边就往左靠一点，像把脸递过去
            lean = max(-7.0, min(7.0, rel * 6.0))
            nod = math.sin((now - self.petting["t0"]) * 3.4) * 1.2
            return rot, m["dx"] - rot.width / 2 + ox + lean, self.ground - foot + oy + nod
        if idle_now and now < getattr(self, "_pet_after_until", 0.0):   # 手拿开后的余韵
            dress = self._outfit_kind()
            if dress:
                body = self._dressed(dress, "pet")
                foot = self.outfit_foot[dress]["pet"]
            else:
                body, foot = self.faces["pet_0"], self.face_foot["pet_0"]
            k = max(0.0, (self._pet_after_until - now) / 0.50)
            rot, ox, oy = self._rot_bottom(body, -1.0 * k)
            return rot, m["dx"] - rot.width / 2 + ox, self.ground - foot + oy + 1.5 * (1 - k)

        if (idle_now and self.ambient
                and self.ambient.get("kind") != "clock"
                and self.ambient.get("alpha", 0.0) > 0.001):
            # 整点看表（kind="clock"）不是表情：身体本来就该保持坐姿，怀表由
            # _draw_clock() 独立画在 canvas 上。若让它进这个分支，会被末尾的
            # stare 兜底误渲染成歪头凝视帧 —— 这是 v3.1 引入的回归，这里修掉。
            #
            # v3.1.3：**单帧直显，不做任何两帧混合**。之前把表情帧与坐姿帧
            # 按 alpha 叠在一起（alpha_composite / Image.blend 都试过），两张
            # 图的姿态、尺寸、脚底位置都不同，中间态必然同时看见两只半透明
            # 狗 —— 用户说的"重影"就是它，换合成公式消不掉。现在返回的永远
            # 是**一张**素材帧，alpha 只在 _finish_expr() 里驱动这张帧自身的
            # 轻微缩放/下沉，画布上不可能出现第二只狗。
            return self._ambient_expr(now, m, self.ambient)

        if m.get("fig"):
            name = m["fig"]
            face = m.get("face", 1)
            frames = self.fig_flip[name] if face < 0 else self.figs[name]
            foot = self.foot[name]
            # 穿着装扮：跑/追/转身/讨要按整组取，帧数与不穿时一致，
            # 叼球/前扑/推窗是单帧。缺组就回落到 base。
            _dmap = {"run": "run", "chase": "chase", "turn": "turn", "beg": "beg",
                     "hold": "hold", "pounce": "pounce", "push": "push"}
            _dk = _dmap.get(name)
            _ft = {}
            if _dk:
                _seq = self._act_seq(_dk, face)
                if _seq:
                    frames = _seq
                    _ft = self.outfit_act_foot.get(self._outfit_kind(), {})
                    # 跑动/冲刺：整组用同一条脚底线，换帧时脚不抖；
                    # 讨要/转身：每格各自贴地（后腿站起来那一格本来就高一截）
                    if _dk in ("run", "chase"):
                        foot = max(_ft.get(k, foot) for k in OUTFIT_SEQS[_dk])
                        _ft = {}
                else:                                  # 单帧动作（叼球/前扑/推窗）
                    _one = self._act(_dk)
                    if _one is not None:
                        frames = [_one]
                        foot = self._act_foot(_dk, foot)
            idx = m.get("frame")
            if idx is None:
                if name in self.phase:
                    idx = int(self.phase[name])       # 按走了多远换帧
                else:
                    idx = int(t * 4.0)                # 原地姿势（兴奋）按时间交替
            body = frames[idx % len(frames)]
            if _ft:
                foot = _ft.get(OUTFIT_SEQS[_dk][idx % len(frames)], foot)
            bottom = m.get("bottom")
            if bottom is None:
                bottom = self.fig_bottom[name]
            if name == "turn" and idx % len(frames) == 0:
                # 转身组的正面那格就是坐姿帧本身：直接走坐姿出口，
                # 呼吸/视线/位置和下一秒的 idle 完全一致，交接处不会"卡"或"弹"。
                return self._sit_body(now, m, bottom=bottom)
            return (body, m["dx"] - body.width / 2,
                    bottom - foot - m["jump"] - m["bob"])
        # ---- 坐姿（穿了还是光的）全部走同一个出口，任何动作演完都落在它上面 ----
        if self.ball_pos and self.ball_pos.get("hold"):
            dh = self._act("hold")                     # 穿着装扮：叼球也是装扮版
            if dh is not None:
                return (dh, m["dx"] - dh.width / 2,
                        DOG_BOTTOM - self._act_foot("hold", alpha_bottom(dh))
                        - m["jump"] - self.ball_pos.get("bob", 0.0))
        return self._sit_body(now, m)

    def _ambient_expr(self, now, m, a):
        """选一张待机表情帧，交给 _finish_expr 做单帧内的形变与对齐。

        每个分支只给出 (帧, 脚底, 额外水平位移, 额外垂直位移, 形变幅度)，
        不再自己算最终坐标 —— 这样所有 kind 都走同一套变换，切换瞬间不会
        因为定位基准不同而跳位。全程只有一张帧，没有第二张图叠上来。
        """
        kind = a["kind"]
        at = now - a["t0"]
        prog = a.get("progress", 0.0)
        dress = self._outfit_kind()
        if kind == "yawn":
            if dress:
                body, foot = self._dressed(dress, "open"), self.outfit_foot[dress]["open"]
            else:
                body, foot = self.faces["yawn"], self.face_foot["yawn"]
            # 原版在 0.95s 从哈欠帧硬切到伸懒腰；改成整段一次连续拉伸
            return self._finish_expr(body, foot, now, m, a, stretch_amt=0.06)
        if kind == "sleepy":
            if dress:
                body, foot = self._dressed(dress, "sleepy"), self.outfit_foot[dress]["sleepy"]
            else:
                body, foot = self.faces["sleepy"], self.face_foot["sleepy"]
            return self._finish_expr(body, foot, now, m, a,
                                     extra_dy=math.sin(at * 2.0) * 1.2)
        if kind == "lick":
            if dress:                             # 穿着衣服时没有舌头帧，改成低头嗅一下
                body, foot = self._dressed(dress, "idle"), self.outfit_foot[dress]["idle"]
                return self._finish_expr(body, foot, now, m, a,
                                         extra_dy=abs(math.sin(at * 2.6)) * 2.0)
            return self._finish_expr(self.faces["lick"], self.face_foot["lick"],
                                     now, m, a,
                                     extra_dy=-abs(math.sin(at * 3.4)) * 1.5)
        if kind == "nuzzle":
            if dress:
                body, foot = self._dressed(dress, "pet"), self.outfit_foot[dress]["pet"]
            else:
                body, foot = self.faces["pet_1"], self.face_foot["pet_1"]
            return self._finish_expr(body, foot, now, m, a,
                                     extra_dx=a.get("lean", 0.0),
                                     extra_dy=math.sin(at * 4.0) * 1.0)
        # stare：原版在 1.2~1.8s 插一张舔嘴帧，是第二次硬切；改成稳定凝视
        if dress:
            body, foot = self._dressed(dress, "idle"), self.outfit_foot[dress]["idle"]
            # _finish_expr() 内部已按 look 加了 ±2.6/±5.0 的平移；这里再传
            # extra_dx 就会变成双倍位移（v3.1.3 统一收口时叠上去的）。
            return self._finish_expr(body, foot, now, m, a)
        key = "head_l" if self.look <= 0 else "head_r"
        return self._finish_expr(self.faces[key], self.face_foot[key],
                                 now, m, a,
                                 extra_dy=math.sin(prog * math.pi) * 1.2)

    def _finish_expr(self, body, foot, now, m, a,
                     extra_dx=0.0, extra_dy=0.0, stretch_amt=0.02):
        """单帧收口：只变换这一张图，绝不引入第二张帧。

        ① stretch(progress)：整段一次连续形变，首尾严格回到 1.0；
        ② morph(alpha)：进出时略微缩小+下沉，稳定段回到原尺寸（取代 cross-fade）；
        ③ 套用与 _sit_body 完全相同的视线旋转 / 平移 / 呼吸，切换瞬间不跳位。
        """
        t = now - self.start_time
        prog = max(0.0, min(1.0, float(a.get("progress", 0.0))))
        alpha = max(0.0, min(1.0, float(a.get("alpha", 1.0))))

        # ①② 合并：stretch(动作形变) × morph(进出缓动) 只做**一次** BILINEAR。
        # 原来分两次 resize，既累积模糊，foot 又被连续缩放两次相乘产生定位误差。
        # 始终只变换这一张帧，不叠第二只狗。
        sw, sh = _ambient.stretch(prog, amount=stretch_amt)
        scale, sink = _ambient.morph(alpha)
        wf, hf = sw * scale, sh * scale
        oh = body.height
        w2, h2 = max(1, round(body.width * wf)), max(1, round(oh * hf))
        if (w2, h2) != (body.width, oh):
            body = body.resize((w2, h2), Image.BILINEAR)
            foot = foot * (h2 / max(1, oh))

        # ③ 与坐姿出口对齐
        look = self.look
        deg = (-1.9, -1.0, 0.0, 1.0, 1.9)[look + 2]
        shift = (-5.0, -2.6, 0.0, 2.6, 5.0)[look + 2]
        rot, ox, oy = self._rot_bottom(body, deg)
        by = (self.ground - foot + oy + math.sin(t * 2.2) * 1.0
              + extra_dy + sink)
        return rot, m["dx"] - rot.width / 2 + ox + shift + extra_dx, by

    def _paw_press(self, px, py, now):
        """打字：按左右分区，让对应那只爪子按到键上。"""
        i = 0 if px < BOARD_CX else 1
        p = self.paws[i]
        p["tx"], p["ty"] = px, py
        p["until"] = now + 0.16

    # ------------------------------------------------------------ 小道具与状态
    def _rot_bottom(self, im, deg):
        """绕脚底中点轻微旋转（摸头、打滚用），返回 (图, dx, dy) 三个量。"""
        if abs(deg) < 0.15:
            return im, 0, 0
        pad = int(im.height * 0.4) + 2
        big = Image.new("RGBA", (im.width + pad * 2, im.height + pad * 2), (0, 0, 0, 0))
        big.paste(im, (pad, pad))
        rot = big.rotate(deg, resample=Image.BICUBIC,
                         center=(pad + im.width / 2.0, pad + im.height))
        bb = rot.getchannel("A").getbbox()
        if not bb:
            return im, 0, 0
        return rot.crop(bb), bb[0] - pad, bb[1] - pad

    def _spawn_heart(self, now, dx=None):
        """爱心从头顶两侧（耳朵外沿）冒出来，不糊在脸上。"""
        dx = self.motion.get("dx", DOG_CENTER) if dx is None else dx
        side = random.choice((-1, 1))
        self.hearts.append({"x": dx + side * random.uniform(54, 84),
                            "y": 132 + random.uniform(-6, 8),
                            "t0": now, "vx": side * random.uniform(5, 13),
                            "vy": random.uniform(-52, -36), "s": random.uniform(0.70, 1.00)})

    def _daypart(self):
        h = time.localtime().tm_hour
        if 5 <= h < 10:
            return "morning"
        if 12 <= h < 14:
            return "noon"
        if h >= 23 or h < 5:
            return "night"
        return "day"

    # ------------------------------------------------------------ 装扮（整套形象帧）
    def _outfit_kind(self):
        """现在该穿哪一套：hat / scarf / vest / collar，或 None（不穿）。"""
        acc = (self.accessory or "auto").strip()
        if acc == "none":
            return None
        if acc in self.outfits:
            return acc
        today = time.strftime("%m-%d")
        bday = str(self.cfg.get("birthday", "")).strip()
        if bday and bday == today:
            return "hat"
        if today in ("12-24", "12-25", "12-26"):
            return "scarf"
        if today in SPRING_FESTIVAL:
            return "vest"
        if "collar" in self.unlocked:
            return "collar"
        return None

    def wear(self, name, quiet=False):
        """换装扮：落配置 + 抖一下毛 + 说一句，菜单和演示都走这里，行为才一致。"""
        self.accessory = name
        self.cfg["accessory"] = name
        save_config(self.cfg)
        self._dress_flip = now_t() + 0.45
        if quiet:
            return
        self.bubble = {"text": {"none": "那就光着吧", "auto": "换回节日装",
                                "hat": "戴上小帽子", "scarf": "围上红围巾",
                                "vest": "穿上小马甲", "collar": "系上金项圈"}.get(
                                    self._outfit_kind() or "none", "换好啦"),
                       "until": now_t() + 1.6, "kind": "info"}

    def _dressed(self, kind, role):
        return self.outfits.get(kind, {}).get(role)

    def _sit_frame(self):
        """现在这身衣服的坐姿帧 + 它的脚底（没穿就是基础坐姿，按图高对齐）。"""
        kind = self._outfit_kind()
        if kind:
            im = self._dressed(kind, "idle")
            if im is not None:
                return im, self.outfit_foot[kind]["idle"]
        return self.sprites["idle"], alpha_bottom(self.sprites["idle"])

    # ------------------------------------------------------------ 装扮的动作帧
    def _act(self, key):
        """现在穿着的这套的动作帧；没穿或这套没这张就返回 None。"""
        kind = self._outfit_kind()
        if not kind:
            return None
        return self.outfit_act.get(kind, {}).get(key)

    def _act_foot(self, key, base):
        """动作帧的脚底位置（抠图时对齐过基准帧，取不到就用 base）。"""
        kind = self._outfit_kind()
        if not kind:
            return base
        return self.outfit_act_foot.get(kind, {}).get(key, base)

    def _act_ref(self, key):
        """某个装扮动作帧对应的"没穿衣服"基准帧，用来统一大小。"""
        for _grp, _pref in (("run", "run_"), ("chase", "chase_")):
            if key.startswith(_pref):
                i = int(key[len(_pref):])
                seq = self.figs.get(_grp) or []
                if 0 <= i < len(seq):
                    return seq[i]
                return None
        m = {"beg": self.figs["beg"][0], "beg_1": self.figs["beg"][1],
             "hold": self.figs["hold"][0], "pounce": self.figs["pounce"][0],
             "push": self.figs["push"][0], "sleep": self.sprites["sleep"],
             "startle": self.faces["startle"], "belly": self.faces["belly_0"]}
        return m.get(key)

    @staticmethod
    def _fit_scale(im, ref):
        """按基准帧的内容高度把装扮帧缩一下：脚底、左右中心都不动。

        只用于不带帽子的装扮：帽尖天生较高，按高度缩放会缩小整只狗。
        """
        b1, b2 = alpha_box(im), alpha_box(ref)
        if not b1 or not b2:
            return im
        h1, h2 = b1[3] - b1[1], b2[3] - b2[1]
        if h1 <= 0 or h2 <= 0 or abs(h1 - h2) <= max(2, h2 * 0.012):
            return im
        k = h2 / float(h1)
        n = im.resize((max(1, round(im.width * k)), max(1, round(im.height * k))),
                      Image.LANCZOS)
        bb = alpha_box(n)
        if not bb:
            return im
        out = Image.new("RGBA", im.size, (0, 0, 0, 0))
        dx = (b1[0] + b1[2]) / 2.0 - (bb[0] + bb[2]) / 2.0
        dy = b1[3] - bb[3]
        out.alpha_composite(n, (int(round(dx)), int(round(dy))))
        return out

    def _act_seq(self, name, face=1):
        """装扮版某一组动作的整组帧（run/chase 4 帧、turn/beg 2 帧），缺一张就返回 None。"""
        kind = self._outfit_kind()
        keys = OUTFIT_SEQS.get(name)
        if not kind or not keys:
            return None
        d = self.outfit_act.get(kind, {})
        frames = [d.get(k) for k in keys]
        if any(f is None for f in frames):
            return None
        if face < 0:
            ck = (kind, name, "flip")
            if ck not in self._act_flip_cache:
                self._act_flip_cache[ck] = [f.transpose(Image.FLIP_LEFT_RIGHT)
                                            for f in frames]
            return self._act_flip_cache[ck]
        return frames

    def _act_run(self, face=1):
        """装扮版跑动 4 帧循环（含翻面），没穿返回 None。"""
        return self._act_seq("run", face)

    # 喘气张嘴已移到 bichon.ambient.pant_alpha()：连续 alpha 而不是 0/1 换帧，
    # 由 _sit_body() 把 open 帧淡入到当前坐姿上，四套装扮共用同一条曲线。

    # ------------------------------------------------------------ 头顶的小牌子 / 气泡
    PAD = 6                                   # 底图外留的边，放过投影

    def _stretch_mid(self, im, w, h, f0=0.34, f1=0.66):
        """先按目标高度等比缩放，再只把中间一段横向拉伸：
        木框的粗细、圆角、铆钉都保持原样，只有牌面被拉宽。"""
        base = im.resize((max(1, round(im.width * h / im.height)), h), Image.LANCZOS)
        if base.width >= w:
            return base.resize((w, h), Image.LANCZOS)
        x0 = max(1, int(base.width * f0))
        x1 = max(x0 + 1, int(base.width * f1))
        mw = max(1, w - (base.width - (x1 - x0)))
        mid = base.crop((x0, 0, x1, h)).resize((mw, h), Image.BILINEAR)
        out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        out.alpha_composite(base.crop((0, 0, x0, h)), (0, 0))
        out.alpha_composite(mid, (x0, 0))
        out.alpha_composite(base.crop((x1, 0, base.width, h)), (x0 + mw, 0))
        return out

    def _shadow_for(self, im, blur, alpha, dx=0, dy=3):
        """给不规则图形加一层淡投影；返回的图内容整体向右下偏移 PAD。"""
        pad = self.PAD
        a = im.getchannel("A").filter(ImageFilter.GaussianBlur(blur))
        dark = Image.new("RGBA", im.size, (56, 46, 40, 255))
        dark.putalpha(a.point(lambda v: int(v * alpha)))
        out = Image.new("RGBA", (im.width + pad * 2, im.height + pad * 2), (0, 0, 0, 0))
        out.alpha_composite(dark, (pad + dx, pad + dy))
        out.alpha_composite(im, (pad, pad))
        return out

    def _board_art(self, w, h):
        """木牌底图（缓存）：按高度缩放 + 中间拉伸 + 投影，内容从 (PAD, PAD) 开始。"""
        key = ("board", w, h)
        hit = self._skin_cache.get(key)
        if hit:
            return hit
        face = self._stretch_mid(self.skin_board, w, h, 0.36, 0.64)
        art = self._shadow_for(face, 3.2, 0.30, 1, 4)
        self._skin_cache[key] = art
        return art

    def _bubble_parts(self):
        """量出气泡的"身子"和"尾巴"：身子保留完整圆角，尾巴只取中间那一小截。"""
        if getattr(self, "_bub_parts", None):
            return self._bub_parts
        im = self.skin_bubble
        # 底图自带一层很淡的投影，量尺寸时要忽略它，否则尾巴找不到
        solid = im.getchannel("A").point(lambda v: 255 if v > 110 else 0)
        bb = solid.getbbox()
        rows = []
        for y in range(bb[1], bb[3]):
            xs = solid.crop((0, y, im.width, y + 1)).getbbox()
            rows.append((y, xs if xs else None))
        full = max((r[1][2] - r[1][0]) for r in rows if r[1])
        cut = bb[3]
        for y, xs in reversed(rows):              # 从底往上找"突然收窄"处 = 尾巴根部
            if not xs or (xs[2] - xs[0]) < full * 0.55:
                cut = y
            else:
                break
        cut = max(bb[1] + 10, cut)
        band = [r[1] for r in rows if r[0] >= cut and r[1]]
        if band:
            tx0 = min(b[0] for b in band)
            tx1 = max(b[2] for b in band)
        else:
            tx0, tx1 = bb[0], bb[2]
        body = im.crop((bb[0], bb[1], bb[2], bb[3]))
        tail = im.crop((tx0, cut, tx1, bb[3]))
        self._bub_parts = (body, tail)
        return self._bub_parts

    def _bubble_art(self, w, h, tail_h=11):
        key = ("bubble", w, h, tail_h)
        hit = self._skin_cache.get(key)
        if hit:
            return hit
        body, tail = self._bubble_parts()
        face = self._stretch_mid(body, w, h, 0.30, 0.70)
        tw = max(8, round(tail.width * (tail_h + 3) / max(1, tail.height)))
        t2 = tail.resize((min(tw, w // 2), tail_h + 3), Image.LANCZOS)
        art = Image.new("RGBA", (w, h + tail_h), (0, 0, 0, 0))
        art.alpha_composite(face, (0, 0))
        art.alpha_composite(t2, ((w - t2.width) // 2, h - 5))   # 尾巴根部压在身子上，接缝看不出来
        art = self._shadow_for(art, 2.4, 0.22, 0, 3)
        self._skin_cache[key] = art
        return art

    def _text_w(self, txt, font):
        if not txt:
            return 0
        b = font.getbbox(txt)
        return b[2] - b[0]

    def _wrap(self, txt, maxw, font):
        lines, cur = [], ""
        for ch in txt:
            if self._text_w(cur + ch, font) > maxw and cur:
                lines.append(cur)
                cur = ch
            else:
                cur += ch
        if cur:
            lines.append(cur)
        return lines[:2]

    def _draw_board(self, canvas, text, cx, head_top, now, sub=None, icon=None, prog=None,
                    tone=None):
        """头顶举的小木牌：木纹底图 + 小图标 + 主副标题 + 底部进度条。"""
        big = len(text) == 5 and text[2] == ":"
        f_main = FONT_NUM if big else FONT_CN_B
        tw = self._text_w(text, f_main)
        sw = self._text_w(sub, FONT_CN_S) if sub else 0
        ico = self.ico.get(icon) if icon else None
        ico_w = 24 if ico else 0
        inner = max(tw, sw) + (ico_w + 8 if ico else 0)
        w = int(max(150, min(252, inner + 56)))
        h = 78 if sub else 60
        art = self._board_art(w, h).copy()
        pad = self.PAD
        # 晃动：绕"杆子接在牌子上的那一点"轻轻转，才像举着而不是贴上去
        sway = math.sin(now * 1.7) * 0.85
        if abs(sway) > 0.12:
            art = art.rotate(sway, resample=Image.BICUBIC,
                             center=(pad + w / 2.0, pad + h - 1))
        px = round(cx - art.width / 2.0)
        py = round(head_top - h - 34 + math.sin(now * 1.9) * 1.6)
        # 不插杆：牌子像"举在头顶的小立牌"，下面收一个木色小尖角指向脑袋
        d = ImageDraw.Draw(canvas)
        sx = round(cx)
        tip_y = py + h - 6
        d.polygon([(sx - 7, tip_y - 6), (sx + 7, tip_y - 6), (sx, tip_y + 8)],
                  fill=(150, 118, 82, 255))
        d.polygon([(sx - 4, tip_y - 5), (sx + 4, tip_y - 5), (sx, tip_y + 4)],
                  fill=(196, 162, 118, 255))
        paste_rgba(canvas, art, (px, py))
        # 面板内可写字的范围（让开木框）
        m = round(w * 0.075)
        left = px + pad + m
        right = px + pad + w - m
        cy = py + pad + (h * 0.38 if sub else h * 0.50)
        ccx = (left + right) / 2.0
        if ico:
            iw = max(1, round(ico.width * 26.0 / max(1, ico.height)))
            iy = py + pad + (h - 28) / 2.0 - (7 if sub else 0)
            paste_rgba(canvas, ico.resize((iw, 26), Image.LANCZOS), (round(left), round(iy)))
            left += iw + 8
            ccx = (left + right) / 2.0
        d = ImageDraw.Draw(canvas)
        d.text((ccx + 1, cy + 1), text, font=f_main, fill=(206, 192, 178, 210), anchor="mm")
        d.text((ccx, cy), text, font=f_main, fill=tone or (74, 62, 56, 255), anchor="mm")
        if sub:
            d.text((ccx, py + pad + h * 0.68), sub, font=FONT_CN_S,
                   fill=(152, 140, 130, 255), anchor="mm")
        if prog is not None:
            bx0 = px + pad + m + 4
            bx1 = px + pad + w - m - 4
            by = py + pad + h - 17
            bw = max(6, bx1 - bx0)
            d.rounded_rectangle([bx0, by, bx1, by + 5], 2.5, fill=(236, 227, 214, 235))
            fw = max(3, bw * max(0.0, min(1.0, prog)))
            d.rounded_rectangle([bx0, by, bx0 + fw, by + 5], 2.5,
                                fill=tone or (226, 118, 104, 255))

    def _draw_bubble(self, canvas, text, cx, head_top, now, sub=None, tail_h=12, tick=False):
        """头顶气泡：美术底图 + 自动折行 + 一句小提示，出现时轻轻弹一下。"""
        f = FONT_CN_BB if len(text) <= 10 else FONT_CN_B
        lines = self._wrap(text, 156 - (22 if tick else 0), f)
        tw = max(self._text_w(s, f) for s in lines) if lines else 0
        sw = self._text_w(sub, FONT_CN_T) if sub else 0
        extra = 22 if tick else 0                     # 左边留一个手绘对勾的位置
        w = int(max(90, min(224, max(tw + extra, sw + extra) + 36)))
        content_h = 21 * len(lines) + (14 if sub else 0)
        h = int(max(36, content_h + 20))
        art = self._bubble_art(w, h, tail_h)
        pad = self.PAD
        img = art.copy()
        dd = ImageDraw.Draw(img)
        x0 = pad + w / 2.0 + extra / 2.0
        top = pad + (h - content_h) / 2.0
        if tick:                                      # 手绘对勾（字体里不一定有这个字，干脆画）
            cxx, cyy = pad + 15, pad + h / 2.0 - (2 if sub else 0)
            dd.ellipse([cxx - 9, cyy - 9, cxx + 9, cyy + 9], fill=(96, 168, 116, 255))
            dd.line([(cxx - 4.2, cyy + 0.2), (cxx - 0.8, cyy + 3.8)], fill=(255, 255, 255, 255), width=2)
            dd.line([(cxx - 0.8, cyy + 3.8), (cxx + 4.4, cyy - 3.4)], fill=(255, 255, 255, 255), width=2)
        for i, s in enumerate(lines):
            cy2 = top + 10 + 21 * i
            dd.text((x0 + 1, cy2 + 1), s, font=f, fill=(198, 188, 180, 150), anchor="mm")
            dd.text((x0, cy2), s, font=f, fill=(84, 76, 72, 255), anchor="mm")
        if sub:
            dd.text((x0, top + 21 * len(lines) + 8), sub, font=FONT_CN_T,
                    fill=(168, 156, 148, 255), anchor="mm")
        # 弹入：0.16s 内 0.86 → 1；末尾 0.45s 淡出
        if getattr(self, "_bub_text", None) != (text, sub, tick):
            self._bub_text, self._bub_t0 = (text, sub, tick), now
        k = min(1.0, (now - self._bub_t0) / 0.16)
        if k < 1.0:
            s2 = 0.86 + 0.14 * (1 - (1 - k) ** 2)
            img = img.resize((max(1, round(img.width * s2)), max(1, round(img.height * s2))),
                             Image.BILINEAR)
        alpha = 1.0
        if self.bubble and self.bubble.get("text") == text:
            left = self.bubble["until"] - now
            if left < 0.5:
                alpha = max(0.0, left / 0.5)
        elif self.unlock_toast and self.unlock_toast.get("text") == text:
            left = self.unlock_toast["until"] - now
            if left < 0.5:
                alpha = max(0.0, left / 0.5)
        if alpha < 0.999:
            img = fade(img, alpha)
        px = round(cx - img.width / 2.0)
        py = round(head_top - img.height + 8)
        self._bubble_rect = (px, py, px + img.width, py + img.height)   # 点气泡 = 办完
        paste_rgba(canvas, img, (px, py))

    def _draw_cable(self, canvas, now):
        """低电量：嘴里叼着充电线垂到桌上，右边一块电池小牌。"""
        mx, my = DOG_CENTER + 14, 302
        SS = 3
        im = Image.new("RGBA", (BASE_W * SS, BASE_H * SS), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        pts = []
        for i in range(29):
            k = i / 28.0
            px = mx + 54 * k ** 1.35 + math.sin(k * 3.2) * 6
            py = my + 44 * k ** 1.85 + math.sin(k * 7.0 + now * 1.6) * 1.6
            pts.append((px * SS, py * SS))
        d.line(pts, fill=(58, 58, 64, 110), width=9 * SS, joint="curve")
        d.line(pts, fill=(74, 74, 82, 255), width=7 * SS, joint="curve")
        d.line(pts, fill=(194, 194, 202, 255), width=3 * SS, joint="curve")
        ex, ey = pts[-1][0] / SS, pts[-1][1] / SS
        d.rounded_rectangle([(ex - 9) * SS, (ey - 10) * SS, (ex + 11) * SS, (ey + 9) * SS],
                            3 * SS, fill=(246, 246, 250, 255), outline=(74, 70, 70, 255),
                            width=2 * SS)
        for sx in (-4, 4):
            d.line([((ex + sx) * SS, (ey - 10) * SS), ((ex + sx) * SS, (ey - 15) * SS)],
                   fill=(150, 150, 158, 255), width=2 * SS)
        im = im.resize((BASE_W, BASE_H), Image.LANCZOS)
        paste_rgba(canvas, im, (0, 0))
        self._draw_battery(canvas, int((self.battery_low or {}).get("pct", 10)), now)

    def _draw_battery(self, canvas, pct, now):
        """白色小卡片：电池图标 + 百分比 + 一句"叼着线等你"。"""
        SS = 4
        w, h = 108, 46
        im = Image.new("RGBA", (w * SS, h * SS), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        W, H = w * SS, h * SS
        d.rounded_rectangle([2 * SS, 2 * SS, W - 2 * SS, H - 2 * SS], 12 * SS,
                            fill=(255, 255, 255, 250), outline=(228, 218, 208, 255),
                            width=2 * SS)
        bx0, by0 = 11 * SS, 15 * SS
        bw, bh = 24 * SS, 15 * SS
        d.rounded_rectangle([bx0, by0, bx0 + bw, by0 + bh], 3 * SS, outline=(96, 90, 86, 255),
                            width=2 * SS)
        d.rounded_rectangle([bx0 + bw + SS, by0 + 4 * SS, bx0 + bw + 3 * SS, by0 + bh - 4 * SS],
                            1.5 * SS, fill=(96, 90, 86, 255))
        level = max(0.07, min(1.0, pct / 100.0))
        col = (222, 96, 92, 255) if pct < 20 else (240, 176, 84, 255)
        d.rounded_rectangle([bx0 + 3 * SS, by0 + 3 * SS,
                             bx0 + 3 * SS + (bw - 6 * SS) * level, by0 + bh - 3 * SS],
                            2 * SS, fill=col)
        im = im.resize((w, h), Image.LANCZOS)
        dd = ImageDraw.Draw(im)
        dd.text((42, 16), f"{pct}%", font=FONT_CN_B, fill=col, anchor="lm")
        dd.text((42, 33), "叼着线等你", font=FONT_CN_T, fill=(160, 148, 140, 255), anchor="lm")
        im = self._shadow_for(im, 2.2, 0.20, 0, 3)
        bob = math.sin(now * 2.0) * 1.2
        paste_rgba(canvas, im, (round(DOG_CENTER + 82), round(246 + bob)))

    def _draw_clock(self, canvas):
        """整点：头顶一块小怀表，指针就是当前时间，下面挂个数字时间。"""
        import datetime
        t = datetime.datetime.now()
        SS = 4
        w = h = 68
        im = Image.new("RGBA", (w * SS, h * SS), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        cx = cy = w * SS / 2.0 + 2 * SS
        R = w * SS * 0.38
        d.rounded_rectangle([cx - 3 * SS, 0, cx + 3 * SS, 7 * SS], 2 * SS,
                            fill=(226, 186, 108, 255), outline=(120, 96, 58, 255), width=SS)
        d.ellipse([cx - R - 2 * SS, cy - R - 2 * SS, cx + R + 2 * SS, cy + R + 2 * SS],
                  fill=(228, 188, 110, 255), outline=(120, 96, 58, 255), width=2 * SS)
        d.ellipse([cx - R + SS, cy - R + SS, cx + R - SS, cy + R - SS],
                  fill=(255, 252, 246, 255))
        for i in range(12):
            a = i * math.pi / 6
            r1 = R * (0.72 if i % 3 else 0.64)
            d.line([(cx + math.sin(a) * r1, cy - math.cos(a) * r1),
                    (cx + math.sin(a) * R * 0.84, cy - math.cos(a) * R * 0.84)],
                   fill=(152, 142, 134, 255), width=(2 if i % 3 == 0 else 1) * SS)
        am = (t.minute / 60.0) * 2 * math.pi
        ah = ((t.hour % 12) / 12.0 + t.minute / 720.0) * 2 * math.pi
        d.line([(cx, cy), (cx + math.sin(am) * R * 0.62, cy - math.cos(am) * R * 0.62)],
               fill=(84, 78, 74, 255), width=2 * SS)
        d.line([(cx, cy), (cx + math.sin(ah) * R * 0.42, cy - math.cos(ah) * R * 0.42)],
               fill=(84, 78, 74, 255), width=3 * SS)
        d.ellipse([cx - 2.4 * SS, cy - 2.4 * SS, cx + 2.4 * SS, cy + 2.4 * SS],
                  fill=(206, 148, 96, 255))
        im = im.resize((w, h), Image.LANCZOS)
        im = self._shadow_for(im, 2.4, 0.24, 0, 3)
        x = round(DOG_CENTER + 92)
        paste_rgba(canvas, im, (x, 186))
        d2 = ImageDraw.Draw(canvas)
        txt = time.strftime("%H:%M")
        box = FONT_CN_S.getbbox(txt)
        tw = box[2] - box[0]
        cxx = x + im.width / 2.0
        d2.rounded_rectangle([cxx - tw / 2 - 8, 252, cxx + tw / 2 + 8, 272], 9,
                             fill=(255, 255, 255, 234), outline=(232, 224, 214, 255), width=1)
        d2.text((cxx, 261), txt, font=FONT_CN_S, fill=(122, 110, 102, 255), anchor="mm")

    # ------------------------------------------------------------ 养成小逻辑
    def _todo_path(self):
        return self.cfg.get("todo_file") or os.path.join(APP_DIR, "todo.txt")

    @staticmethod
    def _todo_strip(s):
        """委托 bichon.todo，行为与旧版一致。"""
        return _todo.strip_prefix(s)

    def _load_todo(self):
        self.todo_items = _todo.parse(self._todo_path())
        self.todo_loaded_at = now_t()
        return self.todo_items

    def _done_todo(self, text):
        """把这一条划成 `- [x]` 并挪到文件末尾；原子写，失败可见。"""
        if not text:
            return False
        if not _todo.mark_done(self._todo_path(), text):
            _logutil.log(f"勾选待办失败：{text}", level="WARN", key="todo.done")
            return False
        self.cfg["todo_index"] = 0
        self._load_todo()
        return True

    def _next_todo(self):
        if not self.todo_items:
            self._load_todo()
        if not self.todo_items:
            return None
        idx = int(self.cfg.get("todo_index", 0)) % len(self.todo_items)
        return self.todo_items[idx]

    def _advance_todo(self):
        if not self.todo_items:
            return
        cur = self._next_todo()
        self._done_todo(cur)                       # 从 todo.txt 里划掉这一条
        # 先给一个"打勾"的反馈，过 1.1s 再翻到下一条，不要一闪就换掉
        self.bubble = {"text": "办完啦", "until": now_t() + 1.10, "kind": "tick"}
        self._todo_pending = now_t() + 1.10
        self.do_bark(320)

    def _add_todo_interactive(self):
        """右键"记一条待办"：tkinter 是可选增强，任何失败都降级成记事本编辑。"""
        path = self._todo_path()
        if not _todo.ensure_file(path):
            self.bubble = {"text": "建不了 todo.txt", "until": now_t() + 3.0, "kind": "info"}
            return
        text, reason = _todo_input.ask_text()
        if text is None:
            if reason in ("unavailable", "error", "timeout"):
                _logutil.log(f"待办输入框不可用（{reason}），降级为记事本编辑",
                             level="WARN", key="todo.input")
                try:
                    os.startfile(path)
                except Exception as exc:
                    _logutil.log_exception("打开待办清单失败", exc, key="todo.open")
                self.bubble = {"text": "在记事本里加一行，保存后点「重读一遍待办」",
                               "until": now_t() + 6.0, "kind": "info"}
            return
        if not _todo.append_todo(path, text):
            self.bubble = {"text": "写 todo.txt 失败", "until": now_t() + 3.0, "kind": "info"}
            return
        self.cfg["todo_on"] = True
        save_config(self.cfg)
        self.todo_loaded_at = 0.0
        self._load_todo()
        self.bubble = {"text": text, "until": now_t() + 9.0, "kind": "todo"}
        self.next_todo_pop = now_t() + 9.5
        self.do_bark(320)

    def _toast(self, text, secs=3.0):
        self.unlock_toast = {"text": text, "until": now_t() + secs}
        for _ in range(6):
            self._spawn_heart(now_t())

    def _check_unlock(self, now):
        rules = [("belly", self.pet_count, 20, "解锁彩蛋：翻肚皮"),
                 ("collar", self.pet_count, 100, "解锁：金项圈"),
                 ("star", self.ball_count, 50, "解锁：接球 50 达成")]
        for key, val, need, label in rules:
            if key not in self.unlocked and val >= need:
                self.unlocked.append(key)
                self.cfg["unlocked"] = self.unlocked
                save_config(self.cfg)
                self._toast(label, 3.4)
                self.do_bark(700)
                if key == "belly":
                    threading.Timer(1.6, lambda: self.do_belly()).start()

    def _pick_ambient(self, now):
        """候选池 / 停留时长 / 防连续重复都在 bichon.ambient 里，可单测。"""
        pool = _ambient.build_pool(self._daypart(), self.hunger, self.mood, self.energy)
        kind = _ambient.pick_kind(pool, self._last_ambient_kind)
        dur = _ambient.duration(kind)
        lean = 0.0
        if kind == "nuzzle":                      # 朝你那边挪一点点
            cx = (self.cursor[0] - self.win_x) / self.scale if self.scale else DOG_CENTER
            # 位移本身就是一次「动一下又回来」，容易加重来回感；从 ±16px 收到 ±6px
            lean = max(-6.0, min(6.0, (cx - DOG_CENTER) * 0.025))
        self._last_ambient_kind = kind
        self.ambient = {"kind": kind, "t0": now, "dur": dur, "lean": lean,
                        "alpha": 0.0, "progress": 0.0,
                        "fade_in": _ambient.FADE_IN, "fade_out": _ambient.FADE_OUT}
        # 双保险：万一 ambient 被外部事件（整点看表、开关、挂件）中途清掉，
        # next_ambient 也不能停在过期的旧值上，否则下一次 update 会立刻又起一个。
        self.next_ambient = now + dur + _ambient.next_gap()

    def _check_power(self, now):
        if now < self.next_power_check:
            return
        self.next_power_check = now + 30
        status = _win32.get_power_status()
        if status is None:
            self.battery_low = None
            return
        ac, flag, pct = status
        if flag & 128 or pct > 100:
            self.battery_low = None           # 没有电池 / 读不到
            return
        if pct <= 20 and ac != 1:
            self.battery_low = {"pct": pct}
        else:
            self.battery_low = None

    def do_belly(self):
        """彩蛋：翻身露肚皮。"""
        if self.belly or self.fetch or self.stroll or self.push:
            return
        self.sleeping = False
        self.belly = {"t0": now_t()}
        self.play("bark")
        for _ in range(5):
            self._spawn_heart(now_t())

    def do_pomodoro(self, minutes):
        now = now_t()
        if minutes <= 0:
            was = self.tomato
            self.tomato = None
            self.tomato_done_until = 0.0
            if was:
                secs = max(0, int(now - was.get("start", now)))
                if secs >= 60:
                    self.bubble = {"text": f"番茄钟关掉了（已专注 {secs // 60} 分钟）",
                                   "until": now + 4.0, "kind": "info"}
                else:
                    self.bubble = {"text": "番茄钟关掉了", "until": now + 3.0, "kind": "info"}
            else:
                self.bubble = {"text": "番茄钟关掉了", "until": now + 3.0, "kind": "info"}
            return
        minutes = max(1, min(180, int(minutes)))
        self.tomato = {"end": now + minutes * 60, "total": minutes * 60, "start": now}
        self.tomato_done_until = 0.0
        self.cfg["pomodoro_minutes"] = minutes
        self.bubble = {"text": f"开始专注 {minutes} 分钟", "until": now + 4.0, "kind": "info"}
        save_config(self.cfg)

    def _pomo_label(self):
        """委托 bichon.pomodoro；文案与旧版逐字一致，时间计算可单测。"""
        return _pomodoro.label(int(self.cfg.get("pomodoro_minutes", 25) or 25),
                               self.tomato, self.tomato_done_until, now_t())

    def toggle_pomodoro(self):
        """开关：在跑（或刚完成还没收牌）就关，否则按上次选的分钟数开。"""
        on = bool(self.tomato) or now_t() < self.tomato_done_until
        self.do_pomodoro(0 if on else int(self.cfg.get("pomodoro_minutes", 25) or 25))

    def do_remind(self):
        """久坐提醒：举牌 + 起来晃一圈。"""
        self.bubble = {"text": "起来动一动~", "until": now_t() + 9.0, "kind": "remind"}
        if not (self.fetch or self.stroll or self.push):
            self.do_stroll()

    def _paw_home(self, i):
        key = "F" if i == 0 else "J"
        return KEY_RECTS[key][0] + KEY_W / 2, KEY_RECTS[key][1] + KEY_H * 0.55

    def _paws_update(self, now):
        """两只爪子：打字时按到键上，松手回待机位；没打字时最近那只跟着光标走。"""
        cx = (self.cursor[0] - self.win_x) / self.scale if self.scale else DOG_CENTER
        cy = (self.cursor[1] - self.win_y) / self.scale if self.scale else 0
        busy = self.fetch is not None or self.stroll is not None
        hover = (not busy and not self.sleeping
                 and BOARD_X - 24 < cx < BOARD_X + BOARD_W + 24
                 and cy < BOARD_Y + BOARD_H)
        for i, p in enumerate(self.paws):
            if p["until"] > now:                       # 正在按这个键，别抢
                pass
            elif hover and (cx < BOARD_CX) == (i == 0):
                p["tx"] = min(max(cx, BOARD_X + 12), BOARD_X + BOARD_W - 12)
                p["ty"] = self._paw_home(i)[1]
            else:
                p["tx"], p["ty"] = self._paw_home(i)
            k = 0.50 if p["until"] > now else 0.20
            p["x"] += (p["tx"] - p["x"]) * k
            p["y"] += (p["ty"] - p["y"]) * k

    def _draw_paws(self, canvas, now):
        for i, p in enumerate(self.paws):
            paw = self.paw if i == 0 else self.paw_flip
            press = 2 if p["until"] > now else 0
            paste_rgba(canvas, fade(paw, self.kb_alpha),
                       (round(p["x"]) - paw.width // 2 + 3,
                        round(p["y"]) - paw.height + 20 + press))

    def _draw_keycaps(self, canvas, now):
        if self.kb_alpha <= 0.0:                  # 键盘收走了，飘字一起清掉
            return
        for k in self.keycaps:
            age = now - k["t0"]
            if age > 0.75:
                continue
            p = age / 0.75
            rise = 42 * (1 - (1 - p) ** 2)
            alpha = int(255 * (1 - p) ** 1.6 * self.kb_alpha)
            im = Image.new("RGBA", (30, 30), (0, 0, 0, 0))
            d = ImageDraw.Draw(im)
            d.rounded_rectangle([2, 2, 27, 27], 6, fill=(255, 255, 255, alpha),
                                outline=(120, 112, 112, alpha), width=2)
            d.text((15, 15), k["ch"],
                   font=FONT_SMALL if len(k["ch"]) == 1 else FONT_KEY_S,
                   fill=(90, 84, 84, alpha), anchor="mm")
            paste_rgba(canvas, im, (round(k["x"]) - 15, round(k["y"] - 18 - rise)))

    def _motion(self, now):
        """当前身体动作（位移/跑动/朝向/腾空）和球的状态。"""
        base = {"dx": DOG_CENTER, "fig": None, "face": 1, "jump": 0.0, "bob": 0.0,
                "front": False}
        if self.fetch:
            return self._play_track(now)
        if self.stroll:
            return self._stroll_track(now), None
        return base, None

    def _play_track(self, now):
        """玩球：球滚进来 → 狗后退半步兴奋乞求 → 追球 → 前扑压住 → 叼起来 → 晃两下
        → 松口让球滚走 → 跑回原位叫一声。

        每个动作都用专门的帧，不再借用跑步的 run_* 循环：
        兴奋 beg_0/1、冲刺 chase_0..3、前扑 pounce_0、叼住 hold_0（球已经画在嘴里）。
        """
        t = now - self.fetch["t0"]
        floor = self.FLOOR_Y
        T_BEG, T_TURN, T_CHASE, T_POUNCE, T_BITE, T_HOLD, T_DROP, T_OUT, T_BACK = \
            0.85, 2.05, 2.31, 2.81, 3.11, 3.51, 4.66, 5.06, 6.06
        X_BEG, X_CHASE, X_POUNCE, X_HOLD = 240, 276, 276, 330
        T_HOME = T_BACK + 1.10          # 跑回去到位
        T_SIT = T_HOME + 0.26           # 转身坐下（turn 帧倒着用）
        m = {"dx": DOG_CENTER, "fig": None, "face": 1, "jump": 0.0, "bob": 0.0,
             "front": False}
        b = {"x": 372, "y": floor, "rot": -372 * 2.2, "scale": 1.0,
             "paw": None, "hold": False, "dust": 0.0, "show": True}
        if t < T_BEG:                                  # 球被扔进来：抛物线 → 弹两下 → 滚停
            p = max(0.0, min(1.0, t / T_BEG))
            if p < 0.45:                               # 空中飞来
                q = max(0.0, p / 0.45)
                b["x"] = 560 + (428 - 560) * q
                b["y"] = 110 + (floor - 110) * q ** 1.45
            elif p < 0.62:                             # 第一下弹起
                q = (p - 0.45) / 0.17
                b["x"] = 428 + (398 - 428) * q
                b["y"] = floor - abs(math.sin(q * math.pi)) * 36
            elif p < 0.76:                             # 第二下弹起
                q = (p - 0.62) / 0.14
                b["x"] = 398 + (380 - 398) * q
                b["y"] = floor - abs(math.sin(q * math.pi)) * 12
            else:                                      # 滚到狗爪前停住
                q = (p - 0.76) / 0.24
                b["x"] = 380 + (366 - 380) * q
                b["y"] = floor
            b["rot"] = -b["x"] * 3.0
        elif t < T_TURN:                               # 退到键盘后面，抬爪催你扔
            m.update(fig="beg", dx=DOG_CENTER,
                     bob=-abs(math.sin((t - T_BEG) * math.pi * 2.2)) * 3.0)
            b["rot"] = -b["x"] * 2.2
        elif t < T_CHASE:                              # 起身转身：正面 → 侧身压低（两帧）
            p = (t - T_TURN) / (T_CHASE - T_TURN)
            m.update(fig="turn", front=True, dx=DOG_CENTER,
                     frame=0 if p < 0.5 else 1,
                     jump=-18.0 * (1 - p))             # 从键盘后面的高度平滑升到键盘前
            b["rot"] = -b["x"] * 2.2
        elif t < T_POUNCE:                             # 追球：一段冲刺（一整套扑袭动作）
            p = (t - T_CHASE) / (T_POUNCE - T_CHASE)
            m.update(fig="chase", front=True,
                     dx=X_BEG + (X_CHASE - X_BEG) * ease_io(p),
                     frame=int((t - T_CHASE) * 8.0) % CHASE_FRAMES)
            b["x"] = 366
            b["rot"] = -b["x"] * 3.0
        elif t < T_BITE:                               # 前扑压住球
            p = (t - T_POUNCE) / (T_BITE - T_POUNCE)
            m.update(fig="pounce", front=True, dx=X_POUNCE,
                     bob=-2.5 * math.sin(p * math.pi))
            b["x"] = 366
            b["dust"] = 0.9 * (1 - p)
        elif t < T_HOLD:                               # 叼起来，往后一坐站直
            p = (t - T_BITE) / (T_HOLD - T_BITE)
            m.update(fig="hold", front=True,
                     dx=X_POUNCE + (X_HOLD - X_POUNCE) * ease_io(p))
            b["show"] = False                          # 球已经画在嘴里了
            if not self.fetch.get("counted"):          # 接住一次，记一笔
                self.fetch["counted"] = True
                self.ball_count += 1
                self.mood = clampf(self.mood + 0.05)
                self.cfg["ball_count"] = self.ball_count
                self._check_unlock(now)
        elif t < T_DROP:                               # 叼着得意地晃两下
            p = t - T_HOLD
            m.update(fig="hold", front=True, dx=X_HOLD + math.sin(p * 3.0) * 4,
                     bob=math.sin(p * 3.0) * 2.0)
            b["show"] = False
        elif t < T_OUT:                                # 松口，球从嘴里掉地上
            p = max(0.0, min(1.0, (t - T_DROP) / (T_OUT - T_DROP)))
            b["x"] = X_HOLD + 22 + 8 * p               # 嘴在身体中心偏右 22px
            b["y"] = (self.RUN_BOTTOM - self.foot["hold"] + 166) \
                + (floor - 322) * p ** 1.7 \
                - abs(math.sin(p * math.pi * 2)) * 10 * (1 - p)
            b["rot"] = -b["x"] * 2.2
            m.update(dx=X_HOLD, front=True)
        elif t < T_BACK:                               # 球往右滚出画面
            p = (t - T_OUT) / (T_BACK - T_OUT)
            b["x"] = 380 + 340 * p
            b["y"] = floor - abs(math.sin(p * math.pi * 2)) * 8 * (1 - p)
            b["rot"] = -b["x"] * 2.2
            m.update(dx=X_HOLD, front=True)
        elif t < T_HOME:                               # 跑回原位（同一个冲刺循环，反着跑）
            p = (t - T_BACK) / (T_HOME - T_BACK)
            b["show"] = False                          # 球已经滚出画面了
            m.update(fig="chase", face=-1, front=True,
                     dx=X_HOLD + (DOG_CENTER - X_HOLD) * ease_io(p))
        elif t < T_SIT:                                # 转身坐下：侧面 → 正面（站位一起滑下来）
            p = (t - T_HOME) / (T_SIT - T_HOME)
            b["show"] = False
            m.update(fig="turn", face=-1, front=True, dx=DOG_CENTER,
                     frame=1 if p < 0.42 else 0,
                     bottom=self._ground_lerp(p), jump=0.0)
        else:
            # 最后一格就是坐姿本身（turn 的正面格走坐姿出口），这里直接收工，
            # 动作结束直接接坐姿帧，不设静止收尾段。
            self.fetch = None
            self.do_bark(600)
            return m, None
        # 标记当前动作段：段与段之间叠化，段内硬切
        if t < T_TURN:
            m["phase"] = "beg"
        elif t < T_CHASE:
            m["phase"] = "turn"
        elif t < T_POUNCE:
            m["phase"] = "chase"
        elif t < T_BITE:
            m["phase"] = "pounce"
        elif t < T_HOLD:
            m["phase"] = "up"
        elif t < T_DROP:
            m["phase"] = "hold"
        elif t < T_OUT:
            m["phase"] = "drop"
        elif t < T_BACK:
            m["phase"] = "out"
        elif t < T_HOME:
            m["phase"] = "back"
        elif t < T_SIT:
            m["phase"] = "turnback"
        else:
            m["phase"] = "sit"
        return m, b

    def _stroll_track(self, now):
        """跑一圈：起身转身 → 往右跑、跳、往左跑、跳、跑回来、原地蹦两下 → 转身坐下。"""
        t = now - self.stroll["t0"]
        LEAD = 0.26                     # 头尾各留一段"起身/坐下"的转身，别硬切
        m = {"dx": DOG_CENTER, "fig": "run", "face": 1, "jump": 0.0, "bob": 0.0,
             "front": True}
        if t < LEAD:                                   # 正面 → 侧面（起身）
            p = t / LEAD
            m.update(fig="turn", front=True, dx=DOG_CENTER,
                     frame=0 if p < 0.5 else 1, jump=-18.0 * (1 - p))
            return m
        s = t - LEAD
        if s < 1.05:
            m.update(dx=DOG_CENTER + 108 * ease_io(s / 1.05))
        elif s < 1.47:
            p = (s - 1.05) / 0.42
            fr = 5 if p < 0.30 else (2 if p < 0.72 else 3)
            m.update(dx=348, jump=math.sin(p * math.pi) * 26, frame=fr)
        elif s < 4.03:
            m.update(dx=348 - 220 * ease_io((s - 1.47) / 2.14), face=-1)
        elif s < 4.43:
            p = (s - 4.03) / 0.40
            fr = 5 if p < 0.30 else (2 if p < 0.72 else 3)
            m.update(dx=128, face=-1, jump=math.sin(p * math.pi) * 24, frame=fr)
        elif s < 5.52:
            m.update(dx=128 + 112 * ease_io((s - 4.43) / 1.09))
        elif s < 6.02:
            m.update(dx=DOG_CENTER, jump=abs(math.sin((s - 5.52) * math.pi * 4)) * 12)
        elif s < 6.50:                                 # 侧面 → 正面：站位从"键盘前"平滑滑到坐姿线
            p = (s - 6.02) / 0.48
            m.update(fig="turn", front=True, dx=DOG_CENTER,
                     frame=1 if p < 0.42 else 0,
                     bottom=self._ground_lerp(p), jump=0.0)
        else:
            # 转身那格的正面帧就是坐姿本身，滑到线就直接收工：
            # 这一帧同样交给坐姿，否则会闪出一格跑步帧
            self.stroll = None
            m.update(fig=None, front=False, dx=DOG_CENTER, jump=0.0, bob=0.0)
            return m
        return m

    def _draw_ball(self, canvas, now):
        st = self.ball_pos
        if not st:
            return
        if st.get("show", True) is False:          # 被叼在嘴里时，球已经画在身上了
            return
        x, y, s, rot = st["x"], st["y"], st.get("scale", 1.0), st.get("rot", 0.0)
        if isinstance(x, complex) or isinstance(y, complex) or x != x or y != y:
            return                     # 数据坏了宁可这一帧不画球，也别把渲染循环带崩

        # 地面投影：球越高越淡越小
        h_off = max(0.0, self.FLOOR_Y - y)
        k = min(1.0, h_off / 200.0)
        sw = int(self.ball.width * (1.05 - 0.45 * k))
        sh = max(3, int(self.ball.height * 0.28 * (1.0 - 0.35 * k)))
        shadow = Image.new("RGBA", (sw, sh), (0, 0, 0, 0))
        ImageDraw.Draw(shadow).ellipse([0, 0, sw - 1, sh - 1], fill=(74, 64, 62, int(66 * (1 - 0.5 * k))))
        paste_rgba(canvas, shadow, (x - sw / 2, self.FLOOR_Y + 3))

        # 拍球时的一小团尘土
        if st.get("dust", 0) > 0.02:
            d = st["dust"]
            for i, (dx, dy) in enumerate([(-22, -2), (-8, -10), (10, -6)]):
                r = 3 + (1 - d) * 7
                dust = Image.new("RGBA", (int(r * 2) + 2, int(r * 2) + 2), (0, 0, 0, 0))
                ImageDraw.Draw(dust).ellipse([1, 1, r * 2, r * 2], fill=(198, 192, 190, int(150 * d)))
                paste_rgba(canvas, dust, (x + dx - r, self.FLOOR_Y + dy - r))

        ball = self.ball
        if s != 1.0:
            ball = ball.resize((max(1, round(ball.width * s)), max(1, round(ball.height * s)),), Image.LANCZOS)
        if abs(rot) > 1:
            ball = ball.rotate(rot % 360, resample=Image.BICUBIC)
        paste_rgba(canvas, ball, (round(x) - ball.width / 2, round(y) - ball.height / 2))

    def _draw_effects(self, canvas, now):
        t = now - self.start_time
        # 睡觉 Zzz
        if self.sleeping:
            for i in range(3):
                ph = (t * 0.7 + i * 0.33) % 1.0
                alpha = int(210 * (1 - ph))
                im = Image.new("RGBA", (30, 30), (0, 0, 0, 0))
                ImageDraw.Draw(im).text((14, 14), "z", font=FONT_CN,
                                        fill=(126, 138, 176, max(0, alpha)), anchor="mm")
                paste_rgba(canvas, im, (round(DOG_CENTER + 34 + i * 15), round(320 - ph * 30 - i * 5)))
        # 叫的时候冒“汪！”
        if now < self.bark_until:
            im = Image.new("RGBA", (64, 34), (0, 0, 0, 0))
            d = ImageDraw.Draw(im)
            d.rounded_rectangle([1, 1, 61, 27], 9, fill=(255, 255, 255, 246), outline=COL_OUTLINE, width=2)
            d.text((31, 14), "汪!", font=FONT_CN, fill=COL_TEXT, anchor="mm")
            paste_rgba(canvas, im, (DOG_CENTER + 96, 230))
        # 捣乱时头顶的汗滴
        if now < self.mischief_until:
            im = Image.new("RGBA", (20, 26), (0, 0, 0, 0))
            d = ImageDraw.Draw(im)
            d.polygon([(10, 1), (18, 18), (2, 18)], fill=(150, 200, 240, 230), outline=COL_OUTLINE)
            paste_rgba(canvas, im, (DOG_CENTER + 40, 190))
        # 推窗口发力时，爪子两侧蹭出的小气痕（只在身体外面，不糊脸）
        if self.push:
            pt = now - self.push["t0"]
            for st in self.PUSH_SHOVES:
                age = pt - st
                if 0.0 <= age < 0.26:
                    k = age / 0.26
                    a2 = int(120 * (1 - k))
                    for sgn in (-1, 1):
                        cx2 = DOG_CENTER + sgn * (78 + 16 * k)
                        cy2 = 352 - 10 * k
                        im = Image.new("RGBA", (14, 14), (0, 0, 0, 0))
                        ImageDraw.Draw(im).line([(2, 7), (12, 7)], fill=(176, 172, 168, a2), width=2)
                        paste_rgba(canvas, im, (round(cx2 - 7), round(cy2 - 7)))

        head_cx = self.motion.get("dx", DOG_CENTER)
        # 摸头/打滚时飘的小爱心
        for h in self.hearts:
            age = now - h["t0"]
            if age < 0 or age > 2.2:
                continue
            k = age / 2.2
            x = h["x"] + h["vx"] * age + math.sin(age * 5.0 + h["x"]) * 4
            y = h["y"] + h["vy"] * age
            a = int(240 * (1 - k) ** 0.7)
            s = h["s"] * (0.55 + 0.55 * min(1.0, age * 4.0))
            _heart(canvas, x, y, s, a)
        # 番茄钟 / 提醒 / 到点的牌子
        board_text = board_sub = None
        board_icon = board_prog = board_tone = None
        if self.tomato:
            left = max(0, int(math.ceil(self.tomato["end"] - now)))
            total = max(1.0, float(self.tomato.get("total", 1500)))
            left = min(left, int(total))
            board_text = f"{left // 60:02d}:{left % 60:02d}"
            board_sub = "陪着你专注"
            board_icon, board_tone = "tomato", (198, 78, 70, 255)
            board_prog = min(1.0, max(0.0, 1.0 - left / total))
        elif now < self.tomato_done_until:
            board_text, board_sub = "完成啦！", "汪！歇一会儿"
            board_tone = (96, 158, 108, 255)
            board_prog = 1.0
        elif self.bubble and self.bubble.get("kind") == "remind":
            board_text, board_sub = "起来动一动", "喝口水吧"
            board_icon, board_tone = "glass", (86, 136, 176, 255)
            board_prog = min(1.0, (now - (self.bubble["until"] - 9.0)) / 9.0)
        if board_text:
            self._draw_board(canvas, board_text, head_cx, 146, now, board_sub,
                             icon=board_icon, prog=board_prog, tone=board_tone)
        elif self.bubble:
            kind = self.bubble.get("kind")
            sub = "点一下我 = 办完" if kind == "todo" else None
            self._draw_bubble(canvas, self.bubble["text"], head_cx, 146, now, sub=sub,
                              tick=(kind == "tick"))
        if self.unlock_toast:
            k2 = (now - (self.unlock_toast["until"] - 3.4)) / 3.4
            for i in range(7):                       # 头周围闪一圈星星
                ang = i * (2 * math.pi / 7) + k2 * 1.6
                r = 96 + 8 * math.sin(k2 * 6 + i)
                sx = head_cx + math.cos(ang) * r
                sy = 236 + math.sin(ang) * r * 0.55
                a = int(200 * max(0.0, 1 - abs(k2 - 0.4) * 1.6))
                if a > 8:
                    _star(canvas, sx, sy, 6 + 2 * math.sin(k2 * 8 + i), a)
            self._draw_bubble(canvas, self.unlock_toast["text"], head_cx, 146, now)
        # 低电量：叼充电线 + 电池
        if self.battery_low:
            self._draw_cable(canvas, now)
        # 整点：头顶小钟
        if getattr(self, "clock_until", 0.0) and now < self.clock_until:
            self._draw_clock(canvas)

    # ------------------------------------------------------------ 绘制到窗口
    def blit(self, img):
        buf, w, h = _render.premultiply_rgba(img)
        ctypes.memmove(self.dib_bits, buf, w * h * 4)
        size = wintypes.SIZE(w, h)
        src = wintypes.POINT(0, 0)
        blend = BLENDFUNCTION(AC_SRC_OVER, 0, 255, AC_SRC_ALPHA)
        ok = user32.UpdateLayeredWindow(self.hwnd, 0, ctypes.byref(self.win_pos_pt),
                                        ctypes.byref(size), self.mem_dc, ctypes.byref(src),
                                        0, ctypes.byref(blend), ULW_ALPHA)
        if not ok:
            _logutil.log_exception("UpdateLayeredWindow 失败",
                                   f"GetLastError={_last_error()}",
                                   key="render.ulw")
        # 命中测试用的 alpha
        self.alpha_small = _render.hit_test_alpha(img)

    # ------------------------------------------------------------ 交互动作
    def do_bark(self, ms=600):
        """汪一声：张嘴 + 上半身轻轻一顶。

        只是把 bark_until 点亮；渲染时"汪"优先于摸头余韵、哈欠、犯困这些表情。
        所以点了就有反应；叫完那些表情会自己接着演，不会被打断丢状态。
        """
        self.sleeping = False
        self.startle = None
        self.bark_until = now_t() + ms / 1000
        self.last_input = now_t()
        self.play("bark")

    def do_pet_manual(self):
        """菜单"摸摸头"：不依赖鼠标位置，直接播放一段闭眼满足的表情。"""
        if self.fetch or self.stroll or self.push or self.belly:
            return
        now = now_t()
        self.sleeping = False
        self.ambient = None
        self.bark_until = 0.0
        self.pet_count += 1                  # 手动摸也算摸了一次
        self.mood = clampf(self.mood + 0.035)
        self.cfg["pet_count"] = self.pet_count
        self._check_unlock(now)              # 先解锁（解锁会叫一声），再起手
        self.petting = {"t0": now, "last": now, "move": 0.0, "manual": True}
        self._pet_calm_until = now + 1.30
        self.next_heart = now + 0.12

    def do_fetch(self):
        if self.fetch:
            return
        self.sleeping = False
        self.stroll = None
        self.phase["chase"] = 0.0          # 从蹬地那一帧起步
        self.fetch = {"t0": now_t()}
        self.last_input = now_t()

    def do_stroll(self):
        """跑一圈：左右跑、跳两下。"""
        if self.stroll or self.fetch:
            return
        self.sleeping = False
        self.stroll = {"t0": now_t()}
        self.last_input = now_t()

    def do_mischief(self):
        """推一下离得最近的窗口：盯 → 抬爪顶住 → 一下一下推走 → 收爪装无辜。

        以前是瞬间把窗口搬走（SetWindowPos 一次跳 56px），看着像窗口自己闪了一下。
        现在拆成四段：
          0.00~0.55s  抬爪蓄力（beg_0/beg_1 交替，爪子一点点抬高）
          0.55~1.70s  顶住发力（push_0 那张双爪前伸的帧，身体随发力抖动）
          0.60~1.60s  窗口按三次方缓出逐帧移动（每 16ms 一格），不是瞬移
          1.70~2.10s  收爪回坐姿，冒汗滴、装无辜
        """
        if self.push or self.fetch or self.stroll:
            return
        self.sleeping = False
        targets = []
        pet_rect = (self.win_x, self.win_y)

        def cb(hwnd, _):
            if hwnd == self.hwnd or not user32.IsWindowVisible(hwnd):
                return True
            if user32.IsIconic(hwnd):
                return True
            if user32.IsZoomed(hwnd):          # 最大化的窗口推不动，跳过
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length == 0:
                return True
            rect = wintypes.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(rect))
            w = rect.right - rect.left
            h = rect.bottom - rect.top
            if w < 300 or h < 200 or w > 3000 or h > 2000:
                return True
            cls = ctypes.create_unicode_buffer(256)
            user32.GetClassNameW(hwnd, cls, 256)
            if cls.value in ("Progman", "WorkerW", "Shell_TrayWnd", "Windows.UI.Core.CoreWindow"):
                return True
            dx = rect.left - pet_rect[0]
            dy = rect.top - pet_rect[1]
            targets.append((dx * dx + dy * dy, hwnd, rect))
            return True

        user32.EnumWindows(ctypes.cast(WNDENUMPROC(cb), ctypes.c_void_p), 0)
        if not targets:
            self.do_bark()
            return

        _, hwnd, rect = min(targets, key=lambda x: x[0])
        # 往"远离狗"的方向推：窗口在狗左边就往左推，在上边就往上推
        sw, sh = _dpi.screen_size(_dpi.monitor_dpi())
        cx = (rect.left + rect.right) / 2
        cy = (rect.top + rect.bottom) / 2
        dog_cx = self.win_x + self.w / 2
        dog_cy = self.win_y + self.h / 2
        dist = 78 * self.scale
        sx = 1 if cx >= dog_cx else -1
        sy = 1 if cy >= dog_cy else -1
        nx = int(round(rect.left + sx * dist))
        ny = int(round(rect.top + sy * dist * 0.75))
        nx = max(-rect.right + rect.left + 40, min(nx, sw - 40))       # 别整块推出屏幕
        ny = max(0, min(ny, sh - 60))
        x0, y0 = rect.left, rect.top

        now = now_t()
        self.push = {"t0": now, "hwnd": hwnd, "x0": x0, "y0": y0, "x1": nx, "y1": ny}
        self.mischief_until = now + 2.35
        self.last_input = now
        self.push_count += 1
        self.cfg["push_count"] = self.push_count
        self.mood = clampf(self.mood + 0.02)
        threading.Thread(target=self._push_window,
                         args=(hwnd, x0, y0, nx, ny, 0.66, 0.20, 3), daemon=True).start()
        threading.Timer(1.80, lambda: self.do_bark(420)).start()

    def _push_window(self, hwnd, x0, y0, x1, y1, delay, dur, steps):
        """把外部窗口一格格推过去：每下 0.20s 缓出，下与下之间停一下。

        每 ~16ms 一次 SetWindowPos，节奏和狗的第三段发力对齐，所以看着是
        "顶一下、窗口挪一格"，而不是窗口自己滑走。
        """
        t0 = now_t()
        gap = 0.40                          # 与 PUSH_SHOVES 的间隔一致
        while True:
            el = now_t() - t0 - delay
            if el < 0:
                time.sleep(0.01)
                continue
            if el >= gap * (steps - 1) + dur + 0.06:
                try:
                    user32.SetWindowPos(hwnd, 0, x1, y1, 0, 0,
                                        SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE)
                except Exception:
                    pass
                return
            i = min(steps - 1, int(el / gap))
            k = (el - i * gap) / dur
            k = 0.0 if k < 0 else (1.0 if k > 1 else k)
            e = (i + (1 - (1 - k) ** 3)) / steps   # 已推完 i 格 + 这一格的进度
            if e > 1.0:
                e = 1.0
            try:
                user32.SetWindowPos(hwnd, 0, round(x0 + (x1 - x0) * e),
                                    round(y0 + (y1 - y0) * e), 0, 0,
                                    SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE)
            except Exception:
                return
            time.sleep(0.016)


_CALLBACK_FACTORY = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)
WNDENUMPROC = _CALLBACK_FACTORY(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


# ---------------------------------------------------------------- 窗口
class PetWindow(Pet):
    def __init__(self):
        super().__init__()
        self.win_x, self.win_y = self._initial_pos()
        self.win_pos_pt = wintypes.POINT(self.win_x, self.win_y)
        self._create_window()
        self._create_dib()
        # BUG 6：_create_window() 用的是 _zorder()，desktop 档它只返回
        # HWND_NOTOPMOST（普通层**顶部**）；而 _sync_fullscreen() 对
        # ALWAYS/DESKTOP 两档直接 return，启动时不会走 _set_mode()，
        # 于是 _apply_zorder() 里 NOTOPMOST + BOTTOM 的完整两步永远不执行。
        # 结果：选了「沉到桌面层」后重启，狗浮在普通窗口上方，要手动切一次
        # 档位才生效。这里补一次启动时的层级落位。
        self._apply_zorder()
        self.dragging = False
        self._drag_off = (0, 0)
        self._drag_from = None
        threading.Thread(target=self._loop, daemon=True).start()

    def _desktop_rect(self):
        """光标所在那块屏幕的可用区域 (左, 上, 右, 下)，已经把任务栏让出来。"""
        pt = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        hmon = user32.MonitorFromPoint(pt, 2)          # MONITOR_DEFAULTTONEAREST
        mi = MONITORINFO()
        mi.cbSize = ctypes.sizeof(MONITORINFO)
        if hmon and user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
            r = mi.rcWork
            # 任务栏常驻时工作区不一定缩，这里再让一次
            bar = AppBarData()
            bar.cbSize = ctypes.sizeof(AppBarData)
            if shell32.SHAppBarMessage(5, ctypes.byref(bar)) and bar.uEdge in (2, 3):
                if bar.uEdge == 3 and bar.rc.top > r.top:      # 底部任务栏
                    r.bottom = min(r.bottom, bar.rc.top)
                elif bar.uEdge == 2 and bar.rc.left > r.left:  # 右侧任务栏
                    r.right = min(r.right, bar.rc.left)
            return r.left, r.top, r.right, r.bottom
        sw, sh = _dpi.screen_size(_dpi.monitor_dpi())
        return 0, 0, sw or user32.GetSystemMetrics(0), sh or user32.GetSystemMetrics(1)

    def _desktop_edges(self):
        """可用的右下边界（当前这块屏）。"""
        l, t, r, b = self._desktop_rect()
        return r, b

    def _auto_pos(self):
        """右下角落点：跟着光标那块屏，让开任务栏；8px 是逻辑边距，按 DPI 放大。"""
        l, t, rx, ry = self._desktop_rect()
        margin = _dpi.scale_margin(8, _dpi.monitor_dpi())
        return int(rx - self.w - margin), int(ry - self.h - margin)

    def _initial_pos(self):
        """pos 为 [0, 0] 时自动贴到桌面右下角（让开任务栏）。"""
        rx, ry = self._desktop_edges()
        margin = _dpi.scale_margin(8, _dpi.monitor_dpi())
        x, y = self.cfg.get("pos", [0, 0])
        if not x and not y:                       # 默认：右下角
            return self._auto_pos()
        if not y or y <= 0:
            y = ry - self.h - margin
        if x <= 0:
            x = rx - self.w - margin
        x = min(max(0, x), rx - self.w)
        y = min(max(0, y), ry - 40)
        return int(x), int(y)

    def _save_pos(self):
        """还停在右下角的自动位就继续记 [0, 0]，免得改分辨率后跑偏。
        折叠挂件状态下窗口被临时挪到侧边，必须按**原位置**保存。"""
        if getattr(self, "_peeker_active", False):
            if not self._saved_pos:
                return
            x, y = self._saved_pos
        else:
            x, y = self.win_x, self.win_y
        ax, ay = self._auto_pos()
        if abs(x - ax) <= 2 and abs(y - ay) <= 2:
            self.cfg["pos"] = [0, 0]
        else:
            self.cfg["pos"] = [int(x), int(y)]

    def _create_window(self):
        hinst = HINST
        cls_name = "BichonPetWnd"
        self._wndproc = WNDPROC(self._on_message)
        wc = WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
        wc.style = 0
        wc.lpfnWndProc = self._wndproc
        wc.hInstance = hinst
        wc.lpszClassName = cls_name
        wc.hCursor = user32.LoadCursorW(None, ctypes.c_void_p(32512))  # IDC_ARROW
        if not user32.RegisterClassExW(ctypes.byref(wc)):
            err = _last_error()
            if err != 1410:  # 类已存在
                raise _win_error(err)
        self.hwnd = user32.CreateWindowExW(
            WS_EX_TOPMOST_FLAGS, cls_name, "比熊桌宠", WS_POPUP,
            self.win_x, self.win_y, self.w, self.h,
            0, 0, hinst, None)
        if not self.hwnd:
            raise _win_error(_last_error())
        user32.ShowWindow(self.hwnd, 5)  # SW_SHOW
        user32.SetWindowPos(self.hwnd, self._zorder(), self.win_x, self.win_y, self.w, self.h,
                            SWP_NOACTIVATE)

    def _create_dib(self):
        self.mem_dc = gdi32.CreateCompatibleDC(0)
        bmi = BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = self.w
        bmi.bmiHeader.biHeight = -self.h        # 负值 = 自上而下
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = BI_RGB
        bits = ctypes.c_void_p()
        self.dib = gdi32.CreateDIBSection(self.mem_dc, ctypes.byref(bmi), DIB_RGB_COLORS,
                                          ctypes.byref(bits), None, 0)
        if not self.dib or not getattr(bits, "value", 1):
            raise _win_error(_last_error())
        gdi32.SelectObject(self.mem_dc, self.dib)
        self.dib_bits = bits

    # ------------------------------------------------------------ 渲染循环
    def _render_state(self, now):
        """把帧率决策需要的状态抽成 dict，交给 bichon.render 的纯函数判断。
        一律 getattr 兜底，任何初始化阶段都不会因缺属性抛异常。"""
        g = getattr
        return {
            "dragging": g(self, "dragging", False),
            "petting": g(self, "petting"),
            "fetch": g(self, "fetch"), "stroll": g(self, "stroll"), "push": g(self, "push"),
            "belly": g(self, "belly"), "ambient": g(self, "ambient"),
            "tomato": g(self, "tomato"),
            "bubble": g(self, "bubble"), "unlock_toast": g(self, "unlock_toast"),
            "keycaps": g(self, "keycaps") or [], "hearts": g(self, "hearts") or [],
            "kb_alpha": g(self, "kb_alpha", 1.0), "sleeping": g(self, "sleeping", False),
            "clock_until": g(self, "clock_until", 0.0),
        }

    # ------------------------------------------------------------ 全屏四档策略
    def _fs_config(self):
        return (_fullscreen.normalize_mode(self.cfg.get("fullscreen_mode")),
                _fullscreen.normalize_edge(self.cfg.get("peeker_edge")))

    def _zorder(self):
        """desktop 档沉到普通层底部；其余档保持置顶。"""
        return (HWND_NOTOPMOST if self._fs_mode == _fullscreen.MODE_DESKTOP
                else HWND_TOPMOST)

    def _apply_zorder(self):
        # 注意：不能带 SWP_NOZORDER，否则 hWndInsertAfter 会被忽略、层级切不动
        flags = SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE
        try:
            if self._fs_mode == _fullscreen.MODE_DESKTOP:
                # HWND_NOTOPMOST 只把窗口从"置顶层"移回普通层**顶部**，
                # 还得再压一次 HWND_BOTTOM 才是真正的"沉到桌面层"。
                user32.SetWindowPos(self.hwnd, HWND_NOTOPMOST, 0, 0, 0, 0, flags)
                user32.SetWindowPos(self.hwnd, HWND_BOTTOM, 0, 0, 0, 0, flags)
            else:
                user32.SetWindowPos(self.hwnd, HWND_TOPMOST, 0, 0, 0, 0, flags)
        except Exception as exc:
            _logutil.log_exception("调整窗口层级失败", exc, key="fullscreen.zorder")

    def _set_hidden(self, hidden):
        try:
            user32.ShowWindow(self.hwnd, SW_HIDE if hidden else SW_SHOW)
            self._hidden_by_fullscreen = bool(hidden)
        except Exception as exc:
            _logutil.log_exception("切换全屏收起失败", exc, key="fullscreen.show")
            self._hidden_by_fullscreen = False

    def _peeker_rect(self):
        _, edge = self._fs_config()
        s = self.scale or 1.0
        r = _fullscreen.peeker_rect(BASE_W, BASE_H, edge)
        return tuple(round(v * s) for v in r)

    def _place_peeker(self):
        """把整个分层窗口挪到侧边；画布其余部分全透明 + 鼠标穿透。"""
        _, edge = self._fs_config()
        l, t, r, b = self._desktop_rect()
        x, y = _fullscreen.peeker_window_pos((l, t, r, b), self.w, self.h, edge)
        self.move_to(x, y)

    def _enter_peeker(self):
        if self._peeker_active:
            return
        self._saved_pos = (self.win_x, self.win_y)
        self._peeker_active = True
        self._peeker_expanded_until = 0.0
        self._peeker_expanded = False
        self.ambient = None
        self.next_ambient = now_t() + _ambient.next_gap()
        self.bubble = None
        self._place_peeker()

    def _exit_peeker(self):
        if not self._peeker_active:
            return
        self._peeker_active = False
        self._peeker_hover = False
        self._peeker_expanded_until = 0.0
        self._peeker_expanded = False
        if self._saved_pos:
            self.move_to(*self._saved_pos)
        self._saved_pos = None
        # 挂件期间 busy 一直压着节奏，退出时 next_ambient 可能早已过期；
        # 不推后就会在恢复的那一帧立刻蹦出一个表情。
        self.next_ambient = now_t() + _ambient.next_gap()

    def _peeker_minimized(self, now):
        return bool(self._peeker_active
                    and now >= getattr(self, "_peeker_expanded_until", 0.0))

    def _update_peeker_hover(self):
        """用键鼠采样线程的光标快照判 hover，完全不碰消息循环。"""
        if not self._peeker_active:
            self._peeker_hover = False
            return
        try:
            cur = _input_poll.get_sampler(list(VK_CHAR.keys())).cursor()
            self._peeker_hover = _fullscreen.hovering(
                cur, (self.win_x, self.win_y), self._peeker_rect())
        except Exception:
            self._peeker_hover = False

    def _compose_peeker(self):
        """折叠挂件：画布仍是 480×470，只在角落画一只小比熊。
        空白处 alpha=0，WM_NCHITTEST 自动让鼠标穿透到全屏应用。"""
        canvas = Image.new("RGBA", (BASE_W, BASE_H), (0, 0, 0, 0))
        x0, y0, x1, y1 = _fullscreen.peeker_rect(
            BASE_W, BASE_H, self._fs_config()[1])
        a = (_fullscreen.PEEKER_HOVER_ALPHA if self._peeker_hover
             else _fullscreen.PEEKER_DIM_ALPHA)
        d = ImageDraw.Draw(canvas)
        d.rounded_rectangle([x0, y0, x1, y1], radius=14,
                            fill=(246, 247, 249, a),
                            outline=(204, 208, 214, a), width=2)
        head = self.sprites["idle"]
        k = 40.0 / max(1, head.height)
        head = head.resize((max(1, round(head.width * k)), 40), Image.LANCZOS)
        paste_rgba(canvas, fade(head, a / 255.0),
                   (x0 + (x1 - x0 - head.width) // 2,
                    y0 + (y1 - y0 - head.height) // 2))
        if self.scale != 1.0:
            canvas = canvas.resize((self.w, self.h), Image.BILINEAR)
        return canvas

    def _set_mode(self, mode):
        """切换档位时把上一档可能留下的隐藏/折叠/z-order 一次性清干净。"""
        old = self._fs_mode
        self._fs_mode = mode
        self._fs_votes.reset(False)
        self._next_fs_check = 0.0
        if getattr(self, "_hidden_by_fullscreen", False):
            self._set_hidden(False)
        if self._peeker_active:
            self._exit_peeker()
        self._apply_zorder()
        if old != mode:
            _logutil.log("全屏策略切换：" + old + " -> " + mode,
                         level="INFO", key="fullscreen.mode")

    def _sync_fullscreen(self, now):
        """四档策略分发；检测异常一律当作"没有全屏"。"""
        mode, _edge = self._fs_config()
        if mode != self._fs_mode:
            self._set_mode(mode)
        if mode in (_fullscreen.MODE_ALWAYS, _fullscreen.MODE_DESKTOP):
            return                              # 这两档不需要检测前台窗口
        if now < getattr(self, "_next_fs_check", 0.0):
            return
        self._next_fs_check = now + 1.0
        try:
            observed = _fullscreen.foreground_is_fullscreen()
        except Exception as exc:
            _logutil.log_exception("全屏检测失败", exc, key="fullscreen.check")
            observed = False
        stable, changed = self._fs_votes.update(observed)
        if not changed:
            return
        if stable:
            if mode == _fullscreen.MODE_HIDDEN:
                self._set_hidden(True)
            else:
                self._enter_peeker()
        else:
            if mode == _fullscreen.MODE_HIDDEN:
                self._set_hidden(False)
                self.bubble = {"text": "我回来啦", "until": now + 3.0, "kind": "info"}
            else:
                self._exit_peeker()

    def _loop(self):
        """update 始终 30Hz（保持所有时间驱动逻辑的步长不变），
        最贵的 compose + UpdateLayeredWindow 在空闲/睡着时降频。"""
        last_blit = 0.0
        consecutive_failures = 0
        while not self.exiting:
            t0 = now_t()
            try:
                now = now_t()
                self.poll_input()
                self.update(now)
                fps = _render.choose_fps(
                    self._render_state(now), now,
                    idle_fps=int(self.cfg.get("idle_fps", 20)),
                    sleep_fps=int(self.cfg.get("sleep_fps", 8)))
                self._sync_fullscreen(now)
                self._update_peeker_hover()
                minimized = self._peeker_minimized(now)
                if self._peeker_expanded and minimized:
                    # 展开计时到点：把窗口挪回侧边再画挂件
                    self._place_peeker()
                    self._peeker_expanded = False
                if minimized:
                    fps = min(fps, int(self.cfg.get("sleep_fps", 8)))
                if _render.should_render(now, last_blit, fps):
                    if self._hidden_by_fullscreen:
                        # 完全隐藏档：窗口已 SW_HIDE，合成/上传全是白费。
                        # 只推进 last_blit，恢复显示后的第一帧会立刻重画。
                        last_blit = now
                    elif minimized:
                        # 挂件画布本身就是完整画面，**不再先跑一遍 compose()**。
                        # _motion() 按绝对时间纯计算，展开时下一帧自然接上，
                        # 不需要靠丢弃一次完整渲染来"推进状态机"。
                        img = self._compose_peeker()
                        self.blit(img)
                        last_blit = now
                    else:
                        img = self.compose(now)
                        self.blit(img)
                        last_blit = now
                consecutive_failures = 0
            except Exception:
                consecutive_failures += 1
                _logutil.log_exception("渲染帧异常",
                                       traceback.format_exc(), key="render.frame")
                if consecutive_failures == 10:
                    self.bubble = {"text": "渲染出了点问题，详情见 pet.log",
                                   "until": now_t() + 5.0, "kind": "info"}
            dt = now_t() - t0
            time.sleep(max(0.0, 1 / 30.0 - dt))

    # ------------------------------------------------------------ 消息处理
    def _on_message(self, hwnd, msg, wparam, lparam):
        try:
            if msg == WM_APP_SHOW:
                # 第二次启动：把已有实例置前并叫一声，而不是静默退出
                user32.SetForegroundWindow(hwnd)
                self.do_bark(500)
                return 0
            if msg == WM_NCHITTEST:
                x = ctypes.c_short(lparam & 0xFFFF).value
                y = ctypes.c_short((lparam >> 16) & 0xFFFF).value
                pt = wintypes.POINT(x, y)
                user32.ScreenToClient(hwnd, ctypes.byref(pt))
                if self.alpha_small is not None:
                    sx, sy = pt.x // 4, pt.y // 4
                    sh, sw = self.alpha_small.shape
                    if 0 <= sy < sh and 0 <= sx < sw:
                        if self.alpha_small[sy, sx] < 40:
                            return HTTRANSPARENT
                return HTCLIENT
            if msg == WM_LBUTTONDOWN:
                self.dragging = True
                self._drag_from = (self.win_x, self.win_y)
                pt = wintypes.POINT()
                user32.GetCursorPos(ctypes.byref(pt))
                self._drag_off = (pt.x - self.win_x, pt.y - self.win_y)
                user32.SetCapture(hwnd)
                return 0
            if msg == WM_MOUSEMOVE:
                if self.dragging:
                    pt = wintypes.POINT()
                    user32.GetCursorPos(ctypes.byref(pt))
                    nx = pt.x - self._drag_off[0]
                    ny = pt.y - self._drag_off[1]
                    self.move_to(nx, ny)
                return 0
            if msg == WM_LBUTTONUP:
                if self.dragging:
                    self.dragging = False
                    user32.ReleaseCapture()
                    moved = (abs(self.win_x - self._drag_from[0]) + abs(self.win_y - self._drag_from[1]))
                    if moved < 6:
                        pt = wintypes.POINT()
                        user32.GetCursorPos(ctypes.byref(pt))
                        bx = (pt.x - self.win_x) / (self.scale or 1.0)
                        by = (pt.y - self.win_y) / (self.scale or 1.0)
                        r = getattr(self, "_bubble_rect", None)
                        on_bubble = bool(r) and r[0] <= bx <= r[2] and r[1] <= by <= r[3]
                        if self._peeker_active and self._peeker_minimized(now_t()):
                            # 只有**收起状态**下点挂件才是"展开"请求。展开的 4 秒里
                            # _peeker_active 仍为 True，若不加 minimized 判断，点狗身、
                            # 拖动、点待办气泡都会掉进这个分支：交互全失效，拖完还会
                            # 被 move_to(_saved_pos) 硬拉回去跳一下。
                            # 必须把窗口从侧边挪回原位：否则 compose() 会把整只
                            # 480px 宽的狗画在贴着屏幕边缘的位置，被裁掉一半。
                            if self._saved_pos:
                                self.move_to(*self._saved_pos)
                            self._peeker_expanded = True
                            self._peeker_expanded_until = now_t() + 4.0
                            self.bubble = {"text": "摸完啦，我缩回去咯",
                                           "until": now_t() + 3.0, "kind": "info"}
                            self.do_bark(300)
                            return 0
                        if on_bubble and self.bubble and self.bubble.get("kind") == "todo":
                            self._advance_todo()       # 点气泡：这条当办完了
                        elif on_bubble and self.bubble:
                            self.do_bark()              # 点气泡也只是叫一声，不打断内容
                        else:
                            self.do_bark()
                return 0
            if msg == WM_RBUTTONUP:
                self._popup_menu()
                return 0
            if msg == WM_CLOSE:
                self.quit()
                return 0
            if msg == WM_DESTROY:
                self.exiting = True
                user32.PostQuitMessage(0)
                return 0
        except Exception:
            _logutil.log_exception("窗口消息处理异常",
                                   traceback.format_exc(), key="wnd.proc")
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def move_to(self, x, y):
        self.win_x, self.win_y = int(x), int(y)
        self.win_pos_pt = wintypes.POINT(self.win_x, self.win_y)
        user32.SetWindowPos(self.hwnd, self._zorder(), self.win_x, self.win_y, 0, 0,
                            SWP_NOSIZE | SWP_NOACTIVATE | SWP_NOZORDER)

    # ------------------------------------------------------------ 右键菜单
    def _popup_menu(self):
        """四组子菜单；命令 id 与旧版完全一致，_menu_action 不用改。"""
        hmenu = user32.CreatePopupMenu()
        state = {
            "cfg": self.cfg,
            "pomo_label": self._pomo_label(),
            "accessory": self.accessory,
            "pet_count": self.pet_count,
            "ball_count": self.ball_count,
            "push_count": self.push_count,
        }
        try:
            for group in _menu.build_items(state):
                sub = user32.CreatePopupMenu()
                for item in group.items:
                    if item.command is None:
                        user32.AppendMenuW(sub, MF_SEPARATOR, 0, None)
                    else:
                        user32.AppendMenuW(sub, MF_STRING, item.command, item.text)
                user32.AppendMenuW(hmenu, MF_POPUP | MF_STRING,
                                   _as_uintptr(sub), group.label)
            pt = wintypes.POINT()
            user32.GetCursorPos(ctypes.byref(pt))
            user32.SetForegroundWindow(self.hwnd)
            cmd = user32.TrackPopupMenu(
                hmenu, TPM_RETURNCMD | TPM_RIGHTBUTTON | TPM_NONOTIFY,
                pt.x, pt.y, 0, self.hwnd, None)
            user32.PostMessageW(self.hwnd, WM_NULL, 0, 0)
            if cmd:
                self._menu_action(cmd)
        finally:
            # DestroyMenu 会递归销毁子菜单，只销毁顶层句柄即可
            user32.DestroyMenu(hmenu)

    def _menu_action(self, cmd):
        if cmd == 1001:
            self.do_bark(700)
        elif cmd == 1005:
            self.do_pet_manual()
        elif cmd == 1002:
            self.do_fetch()
        elif cmd == 1004:
            self.do_stroll()
        elif cmd == 1003:
            self.do_mischief()
        elif cmd == 1010:
            self.cfg["show_keyboard"] = not self.cfg.get("show_keyboard", True)
        elif cmd == 1011:
            self.cfg["sound_key"] = not self.cfg.get("sound_key", True)
        elif cmd == 1012:
            self.cfg["sound_bark"] = not self.cfg.get("sound_bark", True)
        elif cmd == 1013:
            self.cfg["autostart"] = not self.cfg.get("autostart", False)
            set_autostart(self.cfg["autostart"])
        elif cmd == 1060:
            self.toggle_pomodoro()
        elif cmd in (1061, 1062, 1063):
            self.do_pomodoro({1061: 15, 1062: 25, 1063: 45}[cmd])
        elif cmd == 1014:
            self.cfg["remind_on"] = not self.cfg.get("remind_on", False)
            self.remind_next = 0.0
            if self.cfg["remind_on"]:
                gap = max(5, int(self.cfg.get("remind_minutes", 45))) * 60
                self.remind_next = now_t() + gap
                self.bubble = {"text": f"每 {int(self.cfg.get('remind_minutes', 45))} 分钟提醒你起来",
                               "until": now_t() + 4.0, "kind": "info"}
        elif cmd == 1015:
            self.cfg["todo_on"] = not self.cfg.get("todo_on", False)
            self.todo_loaded_at = 0.0
            self.next_todo_pop = 0.0
            if self.cfg["todo_on"]:
                n = len(self._load_todo())
                self.bubble = {"text": f"读到 {n} 条待办" if n else "todo.txt 还空着",
                               "until": now_t() + 4.0, "kind": "info"}
        elif cmd == 1017:
            path = self._todo_path()
            try:
                if not os.path.exists(path):
                    with open(path, "w", encoding="utf-8") as f:
                        f.write("# 一行一条，`- [ ] 内容` 或直接写内容；办完会自己划成 `- [x]`\n")
                os.startfile(path)
            except Exception:
                log("打开待办失败\n" + traceback.format_exc())
                self.bubble = {"text": "打不开 todo.txt", "until": now_t() + 3.0, "kind": "info"}
        elif cmd == 1018:
            self.todo_loaded_at = 0.0
            self.next_todo_pop = 0.0
            n = len(self._load_todo())
            self.bubble = {"text": f"重读了 {n} 条待办" if n else "todo.txt 还空着",
                           "until": now_t() + 3.0, "kind": "info"}
        elif cmd == 1019:
            self._add_todo_interactive()
        elif cmd == 1016:
            on = not self.cfg.get("battery_on", True)
            self.cfg["battery_on"] = on
            self.cfg["clock_on"] = on
            if not on:
                self.battery_low = None
        elif cmd == 1070:
            order = ["auto", "none", "hat", "scarf", "vest", "collar"]
            cur = self.accessory if self.accessory in order else "auto"
            self.wear(order[(order.index(cur) + 1) % len(order)])
        elif cmd == 1071:
            tips = (f"摸头 {self.pet_count} 次 · 接球 {self.ball_count} 个 · "
                    f"推窗 {self.push_count} 次")
            self.bubble = {"text": tips, "until": now_t() + 6.0, "kind": "info"}
            self.unlock_toast = {"text": tips[:16], "until": now_t() + 4.0}
        elif cmd in (1020, 1021, 1022):
            self.set_scale({1020: 1.0, 1021: 0.8, 1022: 0.7}[cmd])
        elif cmd == 1030:
            self.move_to(*self._auto_pos())
        elif cmd == 1040:
            self.quit()
        elif cmd == _menu.ID_OUTLINE:
            self.cfg["outline_on"] = not self.cfg.get("outline_on", False)
            tip = "描边已开启，重启后生效" if self.cfg["outline_on"] else "描边已关闭，重启后生效"
            self.bubble = {"text": tip, "until": now_t() + 4.0, "kind": "info"}
        elif cmd in (_menu.ID_FS_ALWAYS, _menu.ID_FS_PEEKER,
                     _menu.ID_FS_HIDDEN, _menu.ID_FS_DESKTOP):
            self.cfg["fullscreen_mode"] = {
                _menu.ID_FS_ALWAYS: _fullscreen.MODE_ALWAYS,
                _menu.ID_FS_PEEKER: _fullscreen.MODE_PEEKER,
                _menu.ID_FS_HIDDEN: _fullscreen.MODE_HIDDEN,
                _menu.ID_FS_DESKTOP: _fullscreen.MODE_DESKTOP,
            }[cmd]
            self._sync_fullscreen(now_t())
            self.bubble = {"text": "全屏时：" + _fullscreen.MODE_LABELS[self.cfg["fullscreen_mode"]],
                           "until": now_t() + 3.5, "kind": "info"}
        elif cmd == _menu.ID_FS_EDGE:
            _, edge = self._fs_config()
            self.cfg["peeker_edge"] = "left" if edge == "right" else "right"
            if self._peeker_active:
                self._place_peeker()
            self.bubble = {"text": "挂件贴" + ("左边" if self.cfg["peeker_edge"] == "left" else "右边"),
                           "until": now_t() + 3.0, "kind": "info"}
        elif cmd == _menu.ID_AMBIENT:
            self.cfg["ambient_enabled"] = not self.cfg.get("ambient_enabled", True)
            self.ambient = None
            self.next_ambient = now_t() + _ambient.next_gap()
            self.bubble = {"text": ("待机小动作已开启" if self.cfg["ambient_enabled"]
                                    else "安静模式：不再演待机小动作"),
                           "until": now_t() + 3.5, "kind": "info"}
        self._save_pos()
        save_config(self.cfg)

    def set_scale(self, scale):
        self.scale = scale
        self.cfg["scale"] = scale
        self.w, self.h = self._window_size()
        # 重建 DIB
        gdi32.DeleteObject(self.dib)
        self._create_dib()
        user32.SetWindowPos(self.hwnd, self._zorder(), self.win_x, self.win_y, self.w, self.h,
                            SWP_NOACTIVATE)
        if (getattr(self, "_peeker_active", False)
                and not getattr(self, "_peeker_expanded", False)):
            self._place_peeker()
        # desktop 档：上面那次 SetWindowPos 用的是 _zorder()（NOTOPMOST），
        # 会把窗口从普通层**底部**抬回顶部，破坏"沉到桌面层"的语义。
        # _apply_zorder() 里才有 NOTOPMOST + BOTTOM 的完整两步，这里补一次。
        if self._fs_mode == _fullscreen.MODE_DESKTOP:
            self._apply_zorder()
        save_config(self.cfg)

    def quit(self):
        self.exiting = True
        self._save_pos()
        self.cfg["last_seen"] = time.time()
        self.cfg["mood"] = self.mood
        self.cfg["energy"] = self.energy
        self.cfg["hunger"] = self.hunger
        self.cfg["pet_count"] = self.pet_count
        self.cfg["ball_count"] = self.ball_count
        self.cfg["push_count"] = self.push_count
        self.cfg["unlocked"] = self.unlocked
        save_config(self.cfg)
        user32.DestroyWindow(self.hwnd)


def set_autostart(on):
    import winreg
    key = r"Software\Microsoft\Windows\CurrentVersion\Run"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key, 0, winreg.KEY_SET_VALUE) as k:
            if on:
                exe = sys.executable
                if getattr(sys, "frozen", False):      # 打包成 exe 时，exe 自己就是入口
                    cmd = f'"{exe}"'
                else:
                    if exe.lower().endswith("python.exe"):
                        exe = exe[:-4] + "w.exe"
                    cmd = f'"{exe}" "{os.path.abspath(__file__)}"'
                winreg.SetValueEx(k, "BichonPet", 0, winreg.REG_SZ, cmd)
            else:
                try:
                    winreg.DeleteValue(k, "BichonPet")
                except FileNotFoundError:
                    pass
    except Exception:
        _logutil.log_exception("设置开机自启失败",
                               traceback.format_exc(), key="autostart")


def demo_script(pet):
    """--demo 调试用：自动演示各个动作，方便截图核对。"""
    time.sleep(2)
    pet.do_bark(900)
    time.sleep(1.6)
    pet.do_stroll()
    time.sleep(6.7)
    pet.do_fetch()
    time.sleep(8.0)
    pet.sleeping = True


def demo_mischief(pet):
    """--demo2 调试用：只触发一次“推窗口”。"""
    time.sleep(2)
    pet.do_mischief()


def demo_petting(pet):
    """--demo3 调试用：摸头 → 彩蛋翻肚皮 → 打哈欠 → 犯困。"""
    time.sleep(2.2)
    pet.petting = {"t0": now_t(), "last": now_t(), "move": 0.0}
    for _ in range(3):
        pet._spawn_heart(now_t())
        time.sleep(0.35)
    time.sleep(2.0)
    pet.petting = None
    time.sleep(0.6)
    pet.do_belly()
    time.sleep(3.8)
    for kind, secs in (("yawn", 2.6), ("sleepy", 3.6)):
        pet.ambient = {"kind": kind, "t0": now_t(),
                       "dur": _ambient.duration(kind), "lean": 0.0,
                       "alpha": 0.0, "progress": 0.0}
        time.sleep(secs)


def demo_boards(pet):
    """--demo4 调试用：番茄钟牌子 → 到点 → 待办气泡 → 换装扮。"""
    time.sleep(2.0)
    pet.do_pomodoro(25)
    time.sleep(4.0)
    pet.tomato["end"] = now_t() + 1.2
    time.sleep(3.0)
    for acc in ("hat", "scarf", "vest"):
        pet.wear(acc)
        time.sleep(2.6)
    pet.wear("auto")
    pet.bubble = {"text": "把 README 补完", "until": now_t() + 8.0, "kind": "todo"}


def demo_dress_act(pet):
    """--demo5 调试用：穿着装扮把跑/扔球/翻肚/叫一声/推窗/睡觉全演一遍。"""
    time.sleep(2.0)
    pet.wear("hat")
    time.sleep(1.8)
    pet.do_stroll()                       # 戴着帽子跑圈
    time.sleep(6.7)
    pet.do_fetch()                        # 戴着帽子扔球、追球、叼回来
    time.sleep(9.2)
    pet.do_belly()                        # 翻肚皮
    time.sleep(4.0)
    pet.wear("collar")                    # 换成金项圈，看骨头牌和叫声
    time.sleep(1.8)
    pet.do_bark(800)                      # 叫一声
    time.sleep(1.6)
    pet.do_mischief()                     # 推窗口
    time.sleep(6.0)
    pet.sleeping = True                   # 趴着睡（围巾还在）


def main():
    _logutil.log(f"启动 BichonPet v{APP_VERSION}，DPI 模式："
                 + _win32.set_dpi_awareness(),
                 level="INFO", key="app.start")
    if _win32.MISSING_SYMBOLS:
        _logutil.log("系统缺少可选 Win32 符号（已自动降级）："
                     + "; ".join(_win32.MISSING_SYMBOLS),
                     level="WARN", key="win32.missing")
    # 单实例：已有一个时不再静默退出，而是把它唤起并叫一声
    _win32._bind(_win32.kernel32, "CreateMutexW")(
        None, False, "BichonPetSingleInstance")
    if _last_error() == ERROR_ALREADY_EXISTS:
        _win32.wake_existing_window()
        return
    pet = PetWindow()
    if CONFIG_STATUS.get("repaired"):
        pet.bubble = {"text": CONFIG_STATUS["message"],
                      "until": now_t() + 6.0, "kind": "info"}
    if CONFIG_STATUS.get("migrated"):
        _logutil.log("已从旧位置迁移：" + "、".join(CONFIG_STATUS["migrated"]),
                     level="INFO", key="app.migrate")
    if pet.days_away >= 2:
        def _greet():
            time.sleep(2.4)
            pet.bubble = {"text": f"{pet.days_away} 天没见啦，想你！",
                          "until": now_t() + 6.0, "kind": "info"}
            pet.mood = clampf(pet.mood + 0.2)
            pet.play("bark")
            for i in range(10):
                threading.Timer(0.16 * i, lambda: pet._spawn_heart(now_t())).start()
            threading.Timer(1.8, lambda: pet.do_stroll()).start()
        threading.Thread(target=_greet, daemon=True).start()
    if "--demo" in sys.argv:
        threading.Thread(target=demo_script, args=(pet,), daemon=True).start()
    if "--demo2" in sys.argv:
        threading.Thread(target=demo_mischief, args=(pet,), daemon=True).start()
    if "--demo3" in sys.argv:
        threading.Thread(target=demo_petting, args=(pet,), daemon=True).start()
    if "--demo4" in sys.argv:
        threading.Thread(target=demo_boards, args=(pet,), daemon=True).start()
    if "--demo5" in sys.argv:
        threading.Thread(target=demo_dress_act, args=(pet,), daemon=True).start()
    msg = wintypes.MSG()
    while user32.GetMessageW(ctypes.byref(msg), 0, 0, 0) > 0:
        user32.TranslateMessage(ctypes.byref(msg))
        user32.DispatchMessageW(ctypes.byref(msg))
    log("exit")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        _logutil.log_exception("启动失败", traceback.format_exc(), key="app.fatal")
        # pythonw.exe 没有控制台，尽量用系统消息框把失败告诉用户
        try:
            _win32.user32.MessageBoxW(0, "比熊桌宠启动失败，详情见 pet.log",
                                      "比熊桌宠", 0x10)
        except Exception:
            pass
        raise







