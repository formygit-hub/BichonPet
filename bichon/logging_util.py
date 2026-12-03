# -*- coding: utf-8 -*-
"""轻量日志：分级、限流、截断、可诊断。

渲染循环里若某帧持续抛错，旧版会以 30 条/秒灌满 pet.log 且用户毫无察觉。
这里对同类消息按 60 秒窗口限流，重复次数会累计并在下次放行时写清。
"""
from __future__ import annotations

import os
import sys
import threading
import time
from collections import deque

from . import paths

_LOCK = threading.Lock()
_THROTTLE_SECONDS = 60.0
_MAX_CHARS = 4000
_LOG_PATH: str | None = None
_LAST: dict[str, tuple[float, int]] = {}
_RECENT: deque[str] = deque(maxlen=50)


def configure(path: str | None = None) -> str:
    """指定日志文件；path=None 表示回到默认用户数据目录。"""
    global _LOG_PATH
    with _LOCK:
        _LOG_PATH = path
        _LAST.clear()
        _RECENT.clear()
    return log_path()


def log_path() -> str:
    return _LOG_PATH or paths.data_path("pet.log")


def normalize(msg: object) -> str:
    """把 traceback 压成稳定的 key：行号、内存地址、时间戳都替换掉。"""
    text = str(msg)
    keep: list[str] = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith("File ") or line.startswith("Traceback"):
            continue
        keep.append(line[:160])
    return "\n".join(keep)[:240] or "empty"


def log(msg: object, level: str = "INFO", key: str | None = None) -> bool:
    """写一条日志；返回是否真的落盘（被限流时返回 False）。"""
    text = str(msg)
    if len(text) > _MAX_CHARS:
        text = text[:_MAX_CHARS] + "\n... (truncated)"
    tag = (level or "INFO").upper()
    throttle_key = f"{tag}:{key or normalize(text)}"
    now = time.time()
    with _LOCK:
        last_ts, repeats = _LAST.get(throttle_key, (0.0, 0))
        if last_ts and now - last_ts < _THROTTLE_SECONDS:
            _LAST[throttle_key] = (last_ts, repeats + 1)
            return False
        suffix = f"（期间重复 {repeats} 次）" if repeats else ""
        _LAST[throttle_key] = (now, 0)
        line = f"{time.strftime('[%Y-%m-%d %H:%M:%S]')} [{tag}] {text}{suffix}\n"
        _RECENT.append(line.rstrip())
        path = log_path()
        try:
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
            with open(path, "a", encoding="utf-8") as fh:
                fh.write(line)
            return True
        except OSError:
            try:
                sys.stderr.write(line)
            except Exception:
                pass
            return False


def log_exception(context: str, exc: BaseException | str,
                  key: str | None = None) -> bool:
    """记录异常；traceback 由调用方用 traceback.format_exc() 传入亦可。"""
    detail = exc if isinstance(exc, str) else f"{type(exc).__name__}: {exc}"
    return log(f"{context}: {detail}", level="ERROR", key=key or context)


def recent_errors(n: int = 10) -> list[str]:
    with _LOCK:
        return [line for line in _RECENT if "[ERROR]" in line][-n:]


def reset() -> None:
    """仅供测试使用。"""
    with _LOCK:
        _LAST.clear()
        _RECENT.clear()
