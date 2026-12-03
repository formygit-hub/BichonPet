# -*- coding: utf-8 -*-
"""键鼠采样：与渲染帧解耦的独立线程。

仍然只用 GetAsyncKeyState / GetCursorPos 轮询，不装全局钩子、不读剪贴板、
不记录按键历史。区别是采样提到 120Hz，并用『边沿事件队列』把两次渲染之间
按下又松开的短按键保留下来，解决 30fps 渲染循环漏键的问题。
"""
from __future__ import annotations

import ctypes
import threading
import time
from collections import deque
from ctypes import wintypes

from . import logging_util
from . import win32_api as W

_SAMPLE_INTERVAL = 1.0 / 120.0
_MAX_PENDING = 256


class InputSampler:
    def __init__(self, vkeys: list[int], interval: float = _SAMPLE_INTERVAL):
        self._vkeys = tuple(int(v) for v in vkeys)
        self._interval = max(0.001, float(interval))
        self._lock = threading.Lock()
        self._pressed: set[int] = set()
        self._new_keys: deque[int] = deque(maxlen=_MAX_PENDING)
        self._cursor: tuple[int, int] = (0, 0)
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()

    def start(self) -> None:
        if not W.IS_WINDOWS or self._thread is not None:
            return
        self._thread = threading.Thread(target=self._run, name="BichonInput",
                                        daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=0.5)
            self._thread = None

    def _run(self) -> None:
        try:
            while not self._stop.is_set():
                pressed: set[int] = set()
                read_failed = False
                for vk in self._vkeys:
                    try:
                        if W.user32.GetAsyncKeyState(vk) & 0x8000:
                            pressed.add(vk)
                    except Exception as exc:
                        logging_util.log_exception("读取按键状态失败", exc,
                                                   key="input.key")
                        read_failed = True
                        break
                pt = wintypes.POINT()
                try:
                    W.user32.GetCursorPos(ctypes.byref(pt))
                    cursor = (int(pt.x), int(pt.y))
                except Exception:
                    cursor = self._cursor
                with self._lock:
                    self._cursor = cursor
                    if not read_failed:
                        # 只提交**完整**的一轮采样。半截 pressed 会让本轮误判
                        # "松开"、下一轮误判"新按下"，凭空重复触发一次按键。
                        fresh = pressed - self._pressed
                        self._pressed = pressed
                        self._new_keys.extend(fresh)
                time.sleep(self._interval)
        except Exception as exc:
            logging_util.log_exception("输入采样线程异常", exc, key="input.thread")

    def drain_new_keys(self) -> set[int]:
        """取出自上次调用以来新按下的键（消费型）。"""
        with self._lock:
            out = set(self._new_keys)
            self._new_keys.clear()
        return out

    def pressed_keys(self) -> set[int]:
        with self._lock:
            return set(self._pressed)

    def cursor(self) -> tuple[int, int]:
        with self._lock:
            return self._cursor


_SINGLETON: InputSampler | None = None
_SINGLETON_LOCK = threading.Lock()


def get_sampler(vkeys: list[int] | None = None) -> InputSampler:
    """懒启动的进程内单例；首次调用时启动采样线程。"""
    global _SINGLETON
    with _SINGLETON_LOCK:
        if _SINGLETON is None:
            _SINGLETON = InputSampler(vkeys or [])
            _SINGLETON.start()
        return _SINGLETON
