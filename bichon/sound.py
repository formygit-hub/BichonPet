# -*- coding: utf-8 -*-
"""音效播放：把平台相关的 winsound 收敛到一处，非 Windows 静默降级。"""
from __future__ import annotations

import os
import sys

from . import logging_util

_SND_FILENAME = 0x00020000
_SND_ASYNC = 0x0001
_SND_NODEFAULT = 0x0002


def play_wav(path: str) -> bool:
    """异步播放 wav；任何失败都只记一条限流日志，绝不影响动画线程。"""
    if sys.platform != "win32":
        return False
    if not path or not os.path.isfile(path):
        return False
    try:
        import winsound
        winsound.PlaySound(path, _SND_FILENAME | _SND_ASYNC | _SND_NODEFAULT)
        return True
    except Exception as exc:
        logging_util.log_exception("播放音效失败", exc, key="sound.play")
        return False
