# -*- coding: utf-8 -*-
"""路径解析：只读资源目录与可写用户数据目录严格分开。

历史上配置、日志、todo.txt 都写在程序同目录，一旦安装到 Program Files
就会因为无写权限而静默失效。现在统一放到用户数据目录，并提供旧文件迁移。
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile

APP_NAME = "BichonPet"
_ENV_OVERRIDE = "BICHONPET_DATA_DIR"
_LEGACY_USER_FILES = ("config.json", "config.json.bak", "todo.txt", "pet.log")


def user_data_dir() -> str:
    """返回可写的用户数据目录；创建失败时退到系统临时目录，绝不抛异常。"""
    override = os.environ.get(_ENV_OVERRIDE)
    if override:
        candidates = [os.path.abspath(override)]
    elif sys.platform == "win32":
        base = os.environ.get("APPDATA") or os.path.join(
            os.path.expanduser("~"), "AppData", "Roaming")
        candidates = [os.path.join(base, APP_NAME)]
    elif sys.platform == "darwin":
        candidates = [os.path.join(os.path.expanduser("~"), "Library",
                                   "Application Support", APP_NAME)]
    else:
        base = os.environ.get("XDG_DATA_HOME") or os.path.join(
            os.path.expanduser("~"), ".local", "share")
        candidates = [os.path.join(base, APP_NAME)]

    for path in candidates:
        try:
            os.makedirs(path, exist_ok=True)
            probe = os.path.join(path, ".write_test")
            with open(probe, "w", encoding="utf-8") as fh:
                fh.write("ok")
            os.remove(probe)
            return path
        except OSError:
            continue
    return os.path.join(tempfile.gettempdir(), APP_NAME)


def resource_dir() -> str:
    """只读资源（assets/ sounds/）所在目录；PyInstaller onefile 下是解包目录。"""
    if getattr(sys, "frozen", False):
        return getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(sys.executable)))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def legacy_dir() -> str:
    """旧版本写数据的位置（程序所在目录），仅用于一次性迁移。"""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def assets_dir() -> str:
    return os.path.join(resource_dir(), "assets")


def sounds_dir() -> str:
    return os.path.join(resource_dir(), "sounds")


def data_path(filename: str) -> str:
    return os.path.join(user_data_dir(), filename)


def migrate_legacy() -> list[str]:
    """把旧位置的用户文件迁到新目录，只在目标不存在时复制（不删除原件）。

    Returns:
        实际迁移出去的文件名列表，供启动提示使用。
    """
    moved: list[str] = []
    src_dir, dst_dir = legacy_dir(), user_data_dir()
    if os.path.abspath(src_dir) == os.path.abspath(dst_dir):
        return moved
    for name in _LEGACY_USER_FILES:
        src, dst = os.path.join(src_dir, name), os.path.join(dst_dir, name)
        if os.path.isfile(src) and not os.path.exists(dst):
            try:
                shutil.copy2(src, dst)
                moved.append(name)
            except OSError:
                continue
    return moved
