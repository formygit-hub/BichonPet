# -*- coding: utf-8 -*-
"""字体加载：候选列表 + 多级兜底，保证任何环境都不会让 import 阶段崩溃。

旧版在模块顶层硬编码 C:\\Windows\\Fonts\\*.ttf，系统盘不在 C、精简系统或
字体缺失时会在 pythonw.exe 下变成『双击没反应』。这里逐级回退，最终用
Pillow 内置字体，绝不抛异常。
"""
from __future__ import annotations

import glob
import os
import sys

from PIL import ImageFont

_REPORT: list[str] = []


def _windows_fonts_dir() -> str:
    windir = os.environ.get("WINDIR") or os.environ.get("SystemRoot") or r"C:\Windows"
    return os.path.join(windir, "Fonts")


def font_candidates(bold: bool = False, latin: bool = False) -> list[str]:
    """按优先级返回字体文件路径候选（不保证存在）。"""
    out: list[str] = []
    if sys.platform == "win32":
        fd = _windows_fonts_dir()
        cn_bold = ["msyhbd.ttc", "msyh.ttc", "simhei.ttf", "simsun.ttc"]
        cn_plain = ["msyh.ttc", "msyhbd.ttc", "simhei.ttf", "simsun.ttc"]
        en_bold = ["arialbd.ttf", "seguisb.ttf", "arial.ttf", "segoeui.ttf"]
        en_plain = ["arial.ttf", "segoeui.ttf", "arialbd.ttf"]
        names = (en_bold if bold else en_plain) if latin else (cn_bold if bold else cn_plain)
        out += [os.path.join(fd, n) for n in names]
        # 有些精简系统把字体放在别处，扫一下常见位置
        out += glob.glob(os.path.join(fd, "*yahei*.tt*"))
    else:
        out += [
            "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
            "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold
            else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf",
        ]
    return out


def load_font(size: int, bold: bool = False, latin: bool = False) -> ImageFont.FreeTypeFont:
    """永远返回一个可用的字体对象。"""
    for path in font_candidates(bold, latin):
        try:
            if os.path.isfile(path) or not os.path.dirname(path):
                font = ImageFont.truetype(path, size)
                _REPORT.append(f"ok  {size:>2} {'bold' if bold else 'regular':<7} {path}")
                return font
        except (OSError, ValueError):
            continue
    try:
        font = ImageFont.load_default(size=size)  # Pillow >= 10
    except TypeError:
        font = ImageFont.load_default()           # 老版本 Pillow
    _REPORT.append(f"fallback {size:>2} -> builtin default")
    return font


def font_report() -> list[str]:
    return list(_REPORT)


# 保持旧版模块级名字不变，pet.py 里的绘制代码一行都不用改。
FONT_SMALL = load_font(11, bold=True, latin=True)
FONT_KEY = load_font(10, bold=True, latin=True)
FONT_KEY_S = load_font(8, bold=True, latin=True)
FONT_CN = load_font(15)
FONT_CN_S = load_font(12)
FONT_CN_B = load_font(15, bold=True)
FONT_CN_BB = load_font(16, bold=True)
FONT_CN_T = load_font(10)
FONT_NUM = load_font(21, bold=True, latin=True)
