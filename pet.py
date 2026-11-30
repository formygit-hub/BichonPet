# -*- coding: utf-8 -*-
"""比熊桌宠：你敲键盘，它也跟着敲。Windows 单狗版键鼠同步桌宠。

纯 Python + Pillow 实现：Win32 分层窗口（逐像素透明 + 置顶 + 空白处穿透），
30fps 渲染线程，GetAsyncKeyState / GetCursorPos 轮询键鼠，无第三方 GUI 依赖。
"""
import ctypes
import json
import math
import os
import random
import sys
import threading
import time
import traceback
from ctypes import wintypes

import numpy as np

def now_t():
    """动画的时间基准：走 monotonic，系统对时/睡眠唤醒都不会把动作打乱。"""
    return time.monotonic()
import winsound
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

# ---------------------------------------------------------------- 基础路径与配置
# 源码运行：素材、配置都在脚本旁边；
# 单文件 exe（PyInstaller onefile）：素材被打包进临时解包目录，配置/日志必须写在 exe 旁边。
if getattr(sys, "frozen", False):
    APP_DIR = os.path.dirname(os.path.abspath(sys.executable))
    RES_DIR = getattr(sys, "_MEIPASS", APP_DIR)
else:
    APP_DIR = os.path.dirname(os.path.abspath(__file__))
    RES_DIR = APP_DIR
ASSETS = os.path.join(RES_DIR, "assets")
SOUNDS = os.path.join(RES_DIR, "sounds")
CONFIG_PATH = os.path.join(APP_DIR, "config.json")
LOG_PATH = os.path.join(APP_DIR, "pet.log")

DEFAULT_CONFIG = {
    "scale": 1.0,
    "sound_key": True,
    "sound_bark": True,
    "show_keyboard": True,
    "sleep_minutes": 2,
    "pos": [0, 0],           # [0, 0] 表示自动贴工作区右下角
    "autostart": False,
}


def load_config():
    cfg = dict(DEFAULT_CONFIG)
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            cfg.update(json.load(f))
    except Exception:
        pass
    return cfg


def save_config(cfg):
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


CFG = load_config()


def log(msg):
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(time.strftime("[%H:%M:%S] ") + str(msg) + "\n")
    except Exception:
        pass


# ---------------------------------------------------------------- Win32 常量
WS_POPUP = 0x80000000
WS_EX_LAYERED = 0x00080000
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_TOPMOST = 0x00000008
WS_EX_TRANSPARENT = 0x00000020
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TOPMOST_FLAGS = WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_TOPMOST | WS_EX_NOACTIVATE

HWND_TOPMOST = wintypes.HWND(-1)
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010

ULW_ALPHA = 0x00000002
AC_SRC_OVER = 0x00
AC_SRC_ALPHA = 0x01
BI_RGB = 0x00000000
DIB_RGB_COLORS = 0
SRCCOPY = 0x00CC0020

HTTRANSPARENT = -1
HTCLIENT = 1

WM_DESTROY = 0x0002
WM_CLOSE = 0x0010
WM_NCHITTEST = 0x0084
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_MOUSEMOVE = 0x0200
WM_RBUTTONUP = 0x0205
WM_NULL = 0x0000
WM_APP = 0x8000

VK_LBUTTON = 0x01
VK_RBUTTON = 0x02

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)

LRESULT = ctypes.c_longlong
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
        ("hIconSm", wintypes.HICON),
    ]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", ctypes.c_long),
        ("biHeight", ctypes.c_long),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", ctypes.c_long),
        ("biYPelsPerMeter", ctypes.c_long),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [
        ("BlendOp", ctypes.c_ubyte),
        ("BlendFlags", ctypes.c_ubyte),
        ("SourceConstantAlpha", ctypes.c_ubyte),
        ("AlphaFormat", ctypes.c_ubyte),
    ]


class AppBarData(ctypes.Structure):
    """APPBARDATA，只用它问任务栏在屏幕哪一边占了多少（SHAppBarMessage）。"""
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("hWnd", wintypes.HWND),
        ("uCallbackMessage", wintypes.UINT),
        ("uEdge", wintypes.UINT),
        ("rc", wintypes.RECT),
        ("lParam", wintypes.LPARAM),
    ]


user32.CreateWindowExW.restype = wintypes.HWND
user32.CreateWindowExW.argtypes = [
    wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
]
user32.DefWindowProcW.restype = LRESULT
user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.UpdateLayeredWindow.restype = wintypes.BOOL
user32.UpdateLayeredWindow.argtypes = [
    wintypes.HWND, wintypes.HDC, ctypes.POINTER(wintypes.POINT), ctypes.POINTER(wintypes.SIZE),
    wintypes.HDC, ctypes.POINTER(wintypes.POINT), wintypes.DWORD, ctypes.POINTER(BLENDFUNCTION),
    wintypes.DWORD,
]
gdi32.CreateDIBSection.restype = wintypes.HBITMAP
gdi32.CreateDIBSection.argtypes = [
    wintypes.HDC, ctypes.POINTER(BITMAPINFO), wintypes.UINT,
    ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD,
]
# 句柄是 64 位指针，必须显式声明 restype，否则会被截断成 int
gdi32.CreateCompatibleDC.restype = wintypes.HDC
gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
gdi32.SelectObject.restype = wintypes.HANDLE
gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HANDLE]
gdi32.DeleteObject.argtypes = [wintypes.HANDLE]
user32.CreatePopupMenu.restype = wintypes.HMENU
user32.LoadCursorW.restype = wintypes.HANDLE
user32.LoadCursorW.argtypes = [wintypes.HINSTANCE, ctypes.c_void_p]
user32.TrackPopupMenu.restype = ctypes.c_int
user32.TrackPopupMenu.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int,
                                  ctypes.c_int, wintypes.HWND, ctypes.c_void_p]
user32.AppendMenuW.restype = wintypes.BOOL
user32.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR]
user32.SetWindowPos.restype = wintypes.BOOL
user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                ctypes.c_int, ctypes.c_int, wintypes.UINT]
user32.PostMessageW.restype = wintypes.BOOL
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.IsIconic.argtypes = [wintypes.HWND]
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.SetCapture.argtypes = [wintypes.HWND]
user32.ScreenToClient.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.EnumWindows.restype = wintypes.BOOL
user32.EnumWindows.argtypes = [ctypes.c_void_p, wintypes.LPARAM]
user32.GetSystemMetrics.restype = ctypes.c_int
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.GetModuleHandleW.restype = wintypes.HMODULE
kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
HINST = kernel32.GetModuleHandleW(None)

# ---------------------------------------------------------------- 画布布局
BASE_W, BASE_H = 480, 470
DOG_CENTER = 240
DOG_BOTTOM = 406
RUN_FRAMES = 6            # 跑动循环帧数（assets/run_0..5.png）
RUN_PX_PER_FRAME = 18     # 每走这么多像素换一帧：步幅拉长、腿倒得慢，脚踩地不打滑
CHASE_FRAMES = 4          # 追球冲刺帧数（assets/chase_0..3.png）
CHASE_PX_PER_FRAME = 13   # 追球时每走这么多像素换一帧

COL_OUTLINE = (74, 70, 70, 255)
COL_KEY = (255, 255, 255, 252)
COL_KEY_EDGE = (214, 217, 222, 255)
COL_KEY_LIT = (255, 236, 214, 255)
COL_BOARD = (246, 247, 249, 216)
COL_BOARD_EDGE = (204, 208, 214, 235)
COL_TEXT = (86, 80, 80, 255)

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

# 修饰键 / 编辑键 / 方向键 / 小键盘：以前按了完全没反应，现在一样出高亮和飘字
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

FONT_SMALL = ImageFont.truetype(r"C:\Windows\Fonts\arialbd.ttf", 11)
FONT_KEY = ImageFont.truetype(r"C:\Windows\Fonts\arialbd.ttf", 10)
FONT_KEY_S = ImageFont.truetype(r"C:\Windows\Fonts\arialbd.ttf", 8)
FONT_CN = ImageFont.truetype(r"C:\Windows\Fonts\msyh.ttc", 15)
FONT_CN_S = ImageFont.truetype(r"C:\Windows\Fonts\msyh.ttc", 12)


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


def load_sprite(name, height=None, crop=True):
    path = os.path.join(ASSETS, name + ".png")
    im = Image.open(path).convert("RGBA")
    # 先按透明通道裁掉四周留白，否则自带大画布的素材缩放后会变得很小
    if crop:
        box = im.getchannel("A").point(lambda v: 255 if v > 8 else 0).getbbox()
        if box and box != (0, 0, im.width, im.height):
            im = im.crop(box)
    if height:
        ratio = height / im.height
        im = im.resize((max(1, round(im.width * ratio)), height), Image.LANCZOS)
    return im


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
        try:
            winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
        except Exception:
            pass

    # ------------------------------------------------------------ 输入轮询
    def poll_input(self):
        now = now_t()
        # 键盘
        pressed = set()
        for vk in list(VK_CHAR.keys()):
            if user32.GetAsyncKeyState(vk) & 0x8000:
                pressed.add(vk)
        new_keys = pressed - self.keys_down
        self.keys_down = pressed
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

        # 鼠标
        pt = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        self.cursor = (pt.x, pt.y)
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

    # ------------------------------------------------------------ 每帧更新
    def update(self, now):
        # 键盘淡入（开场动画时）
        target = 1.0 if (self.cfg.get("show_keyboard", True) and not self.sleeping) else 0.0
        self.kb_alpha += (target - self.kb_alpha) * 0.30
        if target == 0.0 and self.kb_alpha < 0.12:
            self.kb_alpha = 0.0          # 收尾直接归零，不然会残留半透明影子
        if target == 1.0 and self.kb_alpha > 0.94:
            self.kb_alpha = 1.0

        # 视线朝向：把光标位置换算到窗口坐标系
        cx = self.cursor[0] - self.win_x
        dx = cx - DOG_CENTER * self.scale
        if self.sleeping:
            self.look = 0
        elif dx < -110 * self.scale:
            self.look = -1
        elif dx > 110 * self.scale:
            self.look = 1
        else:
            self.look = 0

        # 键帽飘字清理
        self.keycaps = [k for k in self.keycaps if now - k["t0"] < 0.75]
        # 推窗口动画收尾
        if self.push and now - self.push["t0"] > 2.20:
            self.push = None
        # 两只爪子朝目标滑
        self._paws_update(now)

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

    def _body_frame(self, now):
        t = now - self.start_time
        m = self.motion
        if t < 1.80:                                  # 从左边跑进来（大步幅快跑）
            p = min(1.0, t / 1.80)
            ease = 1 - (1 - p) ** 3
            dx = -90 + ease * (DOG_CENTER + 90)
            frames = self.run_frames
            body = frames[int((dx + 90) / 24) % len(frames)]
            return body, dx - body.width / 2, DOG_BOTTOM - self.run_foot
        if self.sleeping:
            body = self.sprites["sleep"]
            bx = DOG_CENTER - body.width / 2
            by = BASE_H - 8 - body.height + math.sin(t * 1.6) * 1.2
            return body, bx, by
        if self.push:
            pt = now - self.push["t0"]
            idle = self.sprites["idle"]
            pu = self.figs["push"][0]
            py = self.ground - self.foot["push"]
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
                    by = py + self.foot["push"] * (1 - h2 / pu.height) + press - 1.4 + tremble
                    return squashed, m["dx"] - w2 / 2, by
                return pu, px, by
            return idle, ix, iy                       # 3 收爪回坐姿，装无辜
        if m.get("fig"):
            name = m["fig"]
            frames = self.fig_flip[name] if m.get("face", 1) < 0 else self.figs[name]
            idx = m.get("frame")
            if idx is None:
                if name in self.phase:
                    idx = int(self.phase[name])       # 按走了多远换帧
                else:
                    idx = int(t * 4.0)                # 原地姿势（兴奋）按时间交替
            body = frames[idx % len(frames)]
            return (body, m["dx"] - body.width / 2,
                    self.fig_bottom[name] - self.foot[name] - m["jump"] - m["bob"])
        if self.ball_pos and self.ball_pos.get("hold"):
            body = self.sprites["bark"]            # 张嘴叼着球
        elif now < self.bark_until:
            body = self.sprites["bark"]
        elif self.ball_pos and abs(self.ball_pos["x"] - DOG_CENTER) > 26:
            # 球在场：头跟着球转
            body = self.sprites["look_right"] if self.ball_pos["x"] > DOG_CENTER else self.sprites["look_left"]
        elif self.look < 0:
            body = self.sprites["look_left"]
        elif self.look > 0:
            body = self.sprites["look_right"]
        else:
            body = self.sprites["idle"]
        bx = m["dx"] - body.width / 2
        by = DOG_BOTTOM - body.height
        # 呼吸：整体 1px 起伏
        by += math.sin(t * 2.2) * 1.0
        by -= m["jump"]
        if self.ball_pos:
            by += self.ball_pos.get("bob", 0.0)
        return body, bx, by

    def _paw_press(self, px, py, now):
        """打字：按左右分区，让对应那只爪子按到键上。"""
        i = 0 if px < BOARD_CX else 1
        p = self.paws[i]
        p["tx"], p["ty"] = px, py
        p["until"] = now + 0.16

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
        elif t < T_SIT:                                # 转身坐下：侧面 → 正面（turn 帧倒着走）
            p = (t - T_HOME) / (T_SIT - T_HOME)
            b["show"] = False
            m.update(fig="turn", face=-1, front=True, dx=DOG_CENTER,
                     frame=1 if p < 0.5 else 0,
                     jump=-18.0 * p)
        else:
            self.fetch = None
            self.do_bark(600)
            return m, None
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
        elif s < 6.28:                                 # 侧面 → 正面（坐下）
            p = (s - 6.02) / 0.26
            m.update(fig="turn", front=True, dx=DOG_CENTER,
                     frame=1 if p < 0.5 else 0, jump=-18.0 * p)
        else:
            self.stroll = None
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

    # ------------------------------------------------------------ 绘制到窗口
    def blit(self, img):
        arr = np.asarray(img, dtype=np.uint8)
        h, w = arr.shape[:2]
        a = arr[:, :, 3:4].astype(np.uint16)
        rgb = arr[:, :, :3].astype(np.uint16)
        premul = (rgb * a) // 255
        buf = np.empty((h, w, 4), dtype=np.uint8)
        buf[:, :, 0] = premul[:, :, 2]
        buf[:, :, 1] = premul[:, :, 1]
        buf[:, :, 2] = premul[:, :, 0]
        buf[:, :, 3] = arr[:, :, 3]
        ctypes.memmove(self.dib_bits, buf.tobytes(), h * w * 4)
        size = wintypes.SIZE(w, h)
        src = wintypes.POINT(0, 0)
        blend = BLENDFUNCTION(AC_SRC_OVER, 0, 255, AC_SRC_ALPHA)
        ok = user32.UpdateLayeredWindow(self.hwnd, 0, ctypes.byref(self.win_pos_pt),
                                        ctypes.byref(size), self.mem_dc, ctypes.byref(src),
                                        0, ctypes.byref(blend), ULW_ALPHA)
        if not ok and not getattr(self, "_ulw_warned", False):
            log(f"UpdateLayeredWindow 失败: {ctypes.get_last_error()}")
            self._ulw_warned = True
        # 命中测试用的 alpha
        step = 4
        self.alpha_small = arr[::step, ::step, 3]

    # ------------------------------------------------------------ 交互动作
    def do_bark(self, ms=600):
        self.sleeping = False
        self.bark_until = now_t() + ms / 1000
        self.last_input = now_t()
        self.play("bark")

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
        sw = user32.GetSystemMetrics(0)
        sh = user32.GetSystemMetrics(1)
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


WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


# ---------------------------------------------------------------- 窗口
class PetWindow(Pet):
    def __init__(self):
        super().__init__()
        self.win_x, self.win_y = self._initial_pos()
        self.win_pos_pt = wintypes.POINT(self.win_x, self.win_y)
        self._create_window()
        self._create_dib()
        self.dragging = False
        self._drag_off = (0, 0)
        self._drag_from = None
        threading.Thread(target=self._loop, daemon=True).start()

    def _desktop_edges(self):
        """可用的右下边界：先看工作区，再把任务栏让出来（任务栏常驻时工作区不一定缩）。"""
        sw, sh = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
        rx, ry = sw, sh
        wa = wintypes.RECT()
        if user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(wa), 0) and wa.right > 0:
            rx, ry = wa.right, wa.bottom
        bar = AppBarData()
        bar.cbSize = ctypes.sizeof(AppBarData)
        if shell32.SHAppBarMessage(5, ctypes.byref(bar)) and bar.uEdge in (2, 3):  # ABM_GETTASKBARPOS
            r = bar.rc
            if bar.uEdge == 3:                                  # 任务栏在底部
                ry = min(ry, r.top)
            else:                                               # 任务栏在右侧
                rx = min(rx, r.left)
        return rx, ry

    def _auto_pos(self):
        """右下角的落点：桌面上让开任务栏，留 8px 边距。"""
        rx, ry = self._desktop_edges()
        return int(rx - self.w - 8), int(ry - self.h - 8)

    def _initial_pos(self):
        """pos 为 [0, 0] 时自动贴到桌面右下角（让开任务栏）。"""
        rx, ry = self._desktop_edges()
        x, y = self.cfg.get("pos", [0, 0])
        if not x and not y:                       # 默认：右下角
            return self._auto_pos()
        if not y or y <= 0:
            y = ry - self.h - 8
        if x <= 0:
            x = rx - self.w - 8
        x = min(max(0, x), rx - self.w)
        y = min(max(0, y), ry - 40)
        return int(x), int(y)

    def _save_pos(self):
        """还停在右下角的自动位就继续记 [0, 0]，免得改分辨率后跑偏。"""
        ax, ay = self._auto_pos()
        if abs(self.win_x - ax) <= 2 and abs(self.win_y - ay) <= 2:
            self.cfg["pos"] = [0, 0]
        else:
            self.cfg["pos"] = [self.win_x, self.win_y]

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
            err = ctypes.get_last_error()
            if err != 1410:  # 类已存在
                raise ctypes.WinError(err)
        self.hwnd = user32.CreateWindowExW(
            WS_EX_TOPMOST_FLAGS, cls_name, "比熊桌宠", WS_POPUP,
            self.win_x, self.win_y, self.w, self.h,
            0, 0, hinst, None)
        if not self.hwnd:
            raise ctypes.WinError(ctypes.get_last_error())
        user32.ShowWindow(self.hwnd, 5)  # SW_SHOW
        user32.SetWindowPos(self.hwnd, HWND_TOPMOST, self.win_x, self.win_y, self.w, self.h,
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
        gdi32.SelectObject(self.mem_dc, self.dib)
        self.dib_bits = bits

    # ------------------------------------------------------------ 渲染循环
    def _loop(self):
        while not self.exiting:
            t0 = now_t()
            try:
                now = now_t()
                self.poll_input()
                self.update(now)
                img = self.compose(now)
                self.blit(img)
            except Exception:
                log(traceback.format_exc())
            dt = now_t() - t0
            time.sleep(max(0.0, 1 / 30.0 - dt))

    # ------------------------------------------------------------ 消息处理
    def _on_message(self, hwnd, msg, wparam, lparam):
        try:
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
            log(traceback.format_exc())
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def move_to(self, x, y):
        self.win_x, self.win_y = int(x), int(y)
        self.win_pos_pt = wintypes.POINT(self.win_x, self.win_y)
        user32.SetWindowPos(self.hwnd, HWND_TOPMOST, self.win_x, self.win_y, 0, 0,
                            SWP_NOSIZE | SWP_NOACTIVATE | SWP_NOZORDER)

    # ------------------------------------------------------------ 右键菜单
    def _popup_menu(self):
        hmenu = user32.CreatePopupMenu()
        items = [
            (1001, "叫一声"),
            (1002, "扔个球"),
            (1004, "跑一圈"),
            (1003, "推一下最近的窗口"),
            (0, None),
            (1010, ("√ " if self.cfg.get("show_keyboard") else "  ") + "显示键盘"),
            (1011, ("√ " if self.cfg.get("sound_key") else "  ") + "键盘音效"),
            (1012, ("√ " if self.cfg.get("sound_bark") else "  ") + "狗叫音效"),
            (1013, ("√ " if self.cfg.get("autostart") else "  ") + "开机自启"),
            (0, None),
            (1020, "大小 100%"),
            (1021, "大小 80%"),
            (1022, "大小 70%"),
            (1030, "贴回右下角"),
            (1040, "退出"),
        ]
        for mid, text in items:
            if mid == 0:
                user32.AppendMenuW(hmenu, 0x800, 0, None)
            else:
                user32.AppendMenuW(hmenu, 0, mid, text)
        pt = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        user32.SetForegroundWindow(self.hwnd)
        cmd = user32.TrackPopupMenu(hmenu, 0x0100 | 0x0002 | 0x0080, pt.x, pt.y, 0, self.hwnd, None)
        user32.PostMessageW(self.hwnd, WM_NULL, 0, 0)
        user32.DestroyMenu(hmenu)
        if cmd:
            self._menu_action(cmd)

    def _menu_action(self, cmd):
        if cmd == 1001:
            self.do_bark(700)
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
        elif cmd in (1020, 1021, 1022):
            self.set_scale({1020: 1.0, 1021: 0.8, 1022: 0.7}[cmd])
        elif cmd == 1030:
            self.move_to(*self._auto_pos())
        elif cmd == 1040:
            self.quit()
        self._save_pos()
        save_config(self.cfg)

    def set_scale(self, scale):
        self.scale = scale
        self.cfg["scale"] = scale
        self.w, self.h = self._window_size()
        # 重建 DIB
        gdi32.DeleteObject(self.dib)
        self._create_dib()
        user32.SetWindowPos(self.hwnd, HWND_TOPMOST, self.win_x, self.win_y, self.w, self.h,
                            SWP_NOACTIVATE)
        save_config(self.cfg)

    def quit(self):
        self.exiting = True
        self._save_pos()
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
        log(traceback.format_exc())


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


def main():
    ctypes.windll.user32.SetProcessDpiAwarenessContext(-4)
    # 单实例
    kernel32.CreateMutexW(None, False, "BichonPetSingleInstance")
    if ctypes.get_last_error() == 183:      # ERROR_ALREADY_EXISTS
        return
    pet = PetWindow()
    if "--demo" in sys.argv:
        threading.Thread(target=demo_script, args=(pet,), daemon=True).start()
    if "--demo2" in sys.argv:
        threading.Thread(target=demo_mischief, args=(pet,), daemon=True).start()
    msg = wintypes.MSG()
    while user32.GetMessageW(ctypes.byref(msg), 0, 0, 0) > 0:
        user32.TranslateMessage(ctypes.byref(msg))
        user32.DispatchMessageW(ctypes.byref(msg))
    log("exit")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        log(traceback.format_exc())
        raise






