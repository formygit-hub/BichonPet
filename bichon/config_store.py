# -*- coding: utf-8 -*-
"""配置持久化：原子写、备份、损坏恢复、类型校验。

设计原则：任何磁盘异常都不会让程序崩溃，也绝不会静默丢掉用户的设置。
所有写操作都先落临时文件再 os.replace，写前保留一份 .bak。
"""
from __future__ import annotations

import json
import os
import shutil
import time
from typing import Any

from . import paths

# 与旧版逐字一致的默认值；新增项一律带保守默认值，保证老配置平滑升级。
DEFAULT_CONFIG: dict[str, Any] = {
    "scale": 1.0,
    "sound_key": True,
    "sound_bark": True,
    "show_keyboard": True,
    "sleep_minutes": 2,
    "pos": [0, 0],           # [0, 0] 表示自动贴工作区右下角
    "autostart": False,
    # --- 互动/养成 ---
    "pet_count": 0,
    "ball_count": 0,
    "push_count": 0,
    "unlocked": [],
    "mood": 0.62,
    "energy": 0.78,
    "hunger": 0.22,
    "last_seen": 0,
    "birthday": "",
    "accessory": "auto",     # auto / none / hat / scarf / vest / collar
    # --- 小工具 ---
    "pomodoro_minutes": 25,
    "remind_on": False,
    "remind_minutes": 45,
    "todo_on": False,
    "todo_file": "",
    "todo_index": 0,
    "clock_on": True,
    "battery_on": True,
    # --- v3 新增（默认关闭/保守，保证升级后观感不变） ---
    "outline_on": False,          # 浅色壁纸描边
    "auto_hide_fullscreen": True,  # 【v3.0 遗留字段】仅用于升级迁移，运行时不再读
    "idle_fps": 20,               # 空闲时渲染上限
    "sleep_fps": 8,               # 睡着时渲染上限
    # --- v3.1：全屏四档策略 + 待机小动作 ---
    "fullscreen_mode": "peeker",  # always / peeker / hidden / desktop
    "peeker_edge": "right",       # 挂件贴 left / right
    "ambient_enabled": True,      # 关掉就是"安静模式"，完全不演待机小动作
}

_BOOL_KEYS = ("sound_key", "sound_bark", "show_keyboard", "autostart",
              "remind_on", "todo_on", "clock_on", "battery_on",
              "outline_on", "auto_hide_fullscreen", "ambient_enabled")
_INT_KEYS = ("sleep_minutes", "pet_count", "ball_count", "push_count",
             "pomodoro_minutes", "remind_minutes", "todo_index",
             "idle_fps", "sleep_fps")
_FLOAT_KEYS = ("mood", "energy", "hunger", "last_seen")
_STR_KEYS = ("birthday", "todo_file")
_ACCESSORIES = ("auto", "none", "hat", "scarf", "vest", "collar")


def config_path() -> str:
    return paths.data_path("config.json")


def backup_path() -> str:
    return config_path() + ".bak"


def _coerce(cfg: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """把明显错误的外部值纠正回默认值，避免后续 float()/索引/位运算崩溃。"""
    fixed: list[str] = []

    def reset(key: str) -> None:
        cfg[key] = DEFAULT_CONFIG[key]
        fixed.append(key)

    for key in _BOOL_KEYS:
        if not isinstance(cfg.get(key), bool):
            reset(key)
    for key in _INT_KEYS:
        v = cfg.get(key)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not (-10 ** 9 < v < 10 ** 9):
            reset(key)
        else:
            cfg[key] = int(v)
    for key in _FLOAT_KEYS:
        v = cfg.get(key)
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            reset(key)
        else:
            cfg[key] = float(v)
    for key in _STR_KEYS:
        if not isinstance(cfg.get(key), str):
            reset(key)

    scale = cfg.get("scale")
    if isinstance(scale, bool) or not isinstance(scale, (int, float)) or not 0.4 <= float(scale) <= 1.4:
        reset("scale")
    else:
        cfg["scale"] = float(scale)

    pos = cfg.get("pos")
    if (not isinstance(pos, (list, tuple)) or len(pos) != 2
            or any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in pos)):
        reset("pos")
    else:
        cfg["pos"] = [int(pos[0]), int(pos[1])]

    if (not isinstance(cfg.get("unlocked"), list)
            or any(not isinstance(v, str) for v in cfg["unlocked"])):
        reset("unlocked")
    if cfg.get("accessory") not in _ACCESSORIES:
        reset("accessory")
    if not 1 <= cfg.get("idle_fps", 20) <= 30:
        reset("idle_fps")
    if not 1 <= cfg.get("sleep_fps", 8) <= 30:
        reset("sleep_fps")
    from . import fullscreen as _fs
    if cfg.get("fullscreen_mode") not in _fs.MODES:
        reset("fullscreen_mode")
    if cfg.get("peeker_edge") not in _fs.EDGES:
        reset("peeker_edge")
    return cfg, fixed


def _read(path: str) -> dict[str, Any] | None:
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else None
    except (OSError, ValueError, UnicodeError):
        return None


def load(path: str | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    """读取配置，返回 (cfg, status)；status 描述是否发生了修复/回退。

    任何情况下返回的 cfg 都是 DEFAULT_CONFIG 的超集，可直接投入使用。
    """
    target = path or config_path()
    status: dict[str, Any] = {"repaired": False, "message": "", "migrated": []}
    status["migrated"] = paths.migrate_legacy()

    raw = _read(target)
    if raw is None and os.path.exists(target):
        # 文件在但读不出来：留一份证据，再从备份恢复
        stamp = time.strftime("%Y%m%d-%H%M%S")
        try:
            shutil.copy2(target, f"{target}.corrupt.{stamp}")
        except OSError:
            pass
        raw = _read(backup_path())
        if raw is not None:
            status.update(repaired=True, message="config.json 损坏，已从备份恢复")
        else:
            status.update(repaired=True, message="config.json 损坏且无备份，已恢复默认设置")
    elif raw is None and not os.path.exists(backup_path()):
        pass  # 首次启动，正常
    elif raw is None:
        raw = _read(backup_path())
        if raw is not None:
            status.update(repaired=True, message="config.json 缺失，已从备份恢复")

    cfg = dict(DEFAULT_CONFIG)
    for key, value in (raw or {}).items():
        if key in cfg:
            cfg[key] = value
    # v3.1：老配置只有 auto_hide_fullscreen 布尔值，第一次读到时映射成四档。
    # True -> peeker（原来的"收起"升级成折叠挂件），False -> always。
    if raw is not None and "fullscreen_mode" not in raw:
        from . import fullscreen as _fs
        cfg["fullscreen_mode"] = _fs.migrate(raw.get("auto_hide_fullscreen"), None)
        status["migrated_mode"] = cfg["fullscreen_mode"]
    cfg, fixed = _coerce(cfg)
    if fixed and not status["repaired"]:
        status.update(repaired=True,
                      message="配置里有不合法的值，已重置：" + "、".join(sorted(set(fixed))))
    return cfg, status


def save(cfg: dict[str, Any], path: str | None = None) -> bool:
    """原子写入；返回是否成功。失败时保留原文件与 .bak，不抛异常。"""
    target = path or config_path()
    tmp = target + ".tmp"
    try:
        os.makedirs(os.path.dirname(os.path.abspath(target)), exist_ok=True)
        if os.path.isfile(target):
            try:
                shutil.copy2(target, backup_path())
            except OSError:
                pass
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(cfg, fh, ensure_ascii=False, indent=2)
            fh.flush()
            try:
                os.fsync(fh.fileno())
            except OSError:
                pass
        os.replace(tmp, target)
        return True
    except (OSError, TypeError, ValueError) as exc:
        from . import logging_util
        logging_util.log(f"写配置失败: {exc}", level="ERROR", key="config.save")
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass
        return False
