# -*- coding: utf-8 -*-
"""右键菜单的静态结构与文案表。

命令 id 与旧版完全一致（_menu_action 一行都不用改），只是把 29 项平铺
拆成 4 个子菜单，并把文案抽成常量便于日后做多语言。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

# --- 互动 ---
ID_BARK = 1001
ID_PET = 1005
ID_FETCH = 1002
ID_STROLL = 1004
ID_PUSH = 1003
# --- 显示与声音 ---
ID_SHOW_KEYBOARD = 1010
ID_SOUND_KEY = 1011
ID_SOUND_BARK = 1012
ID_AUTOSTART = 1013
# --- 小工具 ---
ID_REMIND = 1014
ID_TODO_ON = 1015
ID_BATTERY_BOARD = 1016
ID_OPEN_TODO = 1017
ID_RELOAD_TODO = 1018
ID_ADD_TODO = 1019
# --- 缩放与位置 ---
ID_SCALE_100 = 1020
ID_SCALE_80 = 1021
ID_SCALE_70 = 1022
ID_RESET_POS = 1030
ID_QUIT = 1040
# --- 番茄钟 / 装扮 ---
ID_POMO_TOGGLE = 1060
ID_POMO_15 = 1061
ID_POMO_25 = 1062
ID_POMO_45 = 1063
ID_ACCESSORY = 1070
ID_ACHIEVEMENT = 1071
# --- v3 新增 ---
ID_OUTLINE = 1080
# --- v3.1：全屏四档策略 ---
ID_FS_ALWAYS = 1090
ID_FS_PEEKER = 1091
ID_FS_HIDDEN = 1092
ID_FS_DESKTOP = 1093
ID_FS_EDGE = 1094
ID_AMBIENT = 1095

SEPARATOR = None

HANDLED_IDS = frozenset({
    ID_BARK, ID_PET, ID_FETCH, ID_STROLL, ID_PUSH,
    ID_SHOW_KEYBOARD, ID_SOUND_KEY, ID_SOUND_BARK, ID_AUTOSTART,
    ID_REMIND, ID_TODO_ON, ID_BATTERY_BOARD, ID_OPEN_TODO,
    ID_RELOAD_TODO, ID_ADD_TODO, ID_SCALE_100, ID_SCALE_80,
    ID_SCALE_70, ID_RESET_POS, ID_QUIT, ID_POMO_TOGGLE,
    ID_POMO_15, ID_POMO_25, ID_POMO_45, ID_ACCESSORY,
    ID_ACHIEVEMENT, ID_OUTLINE,
    ID_FS_ALWAYS, ID_FS_PEEKER, ID_FS_HIDDEN, ID_FS_DESKTOP,
    ID_FS_EDGE, ID_AMBIENT,
})


@dataclass(frozen=True)
class MenuItem:
    command: int | None
    text: str


@dataclass(frozen=True)
class MenuGroup:
    label: str
    items: tuple[MenuItem, ...]


def checked(on: bool, text: str) -> str:
    return ("√ " if on else "  ") + text


def radio(on: bool, text: str) -> str:
    return ("● " if on else "○ ") + text


def accessory_label(kind: str) -> str:
    return {
        "auto": "自动（按节日）",
        "none": "不戴",
        "hat": "生日帽",
        "scarf": "圣诞围巾",
        "vest": "春节小马甲",
        "collar": "金项圈",
    }.get(kind or "auto", "自动（按节日）")


def build_items(state: dict[str, Any]) -> list[MenuGroup]:
    """根据当前状态生成 4 组菜单；state 缺字段时按默认处理。"""
    cfg = state.get("cfg") or {}
    acc = accessory_label(state.get("accessory", "auto"))
    counts = (f"小成就（摸头 {state.get('pet_count', 0)}·"
              f"接球 {state.get('ball_count', 0)}·"
              f"推窗 {state.get('push_count', 0)}）")

    def item(cmd: int | None, text: str) -> MenuItem:
        return MenuItem(cmd, text)

    interact = MenuGroup("互动", (
        item(ID_BARK, "叫一声"),
        item(ID_PET, "摸摸头"),
        item(ID_FETCH, "扔个球"),
        item(ID_STROLL, "跑一圈"),
        item(ID_PUSH, "推一下最近的窗口"),
    ))
    tools = MenuGroup("小工具", (
        item(ID_POMO_TOGGLE, state.get("pomo_label", "番茄钟：开 25 分钟")),
        item(ID_POMO_15, "番茄钟 15 分钟"),
        item(ID_POMO_25, "番茄钟 25 分钟"),
        item(ID_POMO_45, "番茄钟 45 分钟"),
        item(SEPARATOR, ""),
        item(ID_REMIND, checked(bool(cfg.get("remind_on")), "久坐/喝水提醒")),
        item(ID_TODO_ON, checked(bool(cfg.get("todo_on")), "头顶待办气泡")),
        item(ID_OPEN_TODO, "打开待办清单（记事本）"),
        item(ID_RELOAD_TODO, "重读一遍待办"),
        item(ID_ADD_TODO, "记一条待办…（写进 todo.txt）"),
        item(SEPARATOR, ""),
        item(ID_BATTERY_BOARD, checked(bool(cfg.get("battery_on", True)), "电量/整点小牌")),
    ))
    dress = MenuGroup("装扮与成就", (
        item(ID_ACCESSORY, f"装扮 · {acc}（再点换下一套）"),
        item(ID_ACHIEVEMENT, counts),
    ))
    settings = MenuGroup("设置", (
        item(ID_SHOW_KEYBOARD, checked(bool(cfg.get("show_keyboard", True)), "显示键盘")),
        item(ID_SOUND_KEY, checked(bool(cfg.get("sound_key", True)), "键盘音效")),
        item(ID_SOUND_BARK, checked(bool(cfg.get("sound_bark", True)), "狗叫音效")),
        item(ID_AUTOSTART, checked(bool(cfg.get("autostart")), "开机自启")),
        item(SEPARATOR, ""),
        item(ID_OUTLINE, checked(bool(cfg.get("outline_on")), "浅色壁纸描边")),
        item(ID_AMBIENT, checked(bool(cfg.get("ambient_enabled", True)), "待机小动作")),
        item(SEPARATOR, ""),
        item(ID_SCALE_100, "大小 100%"),
        item(ID_SCALE_80, "大小 80%"),
        item(ID_SCALE_70, "大小 70%"),
        item(ID_RESET_POS, "贴回右下角"),
        item(ID_QUIT, "退出"),
    ))
    from . import fullscreen as _fs
    mode = _fs.normalize_mode(cfg.get("fullscreen_mode", _fs.DEFAULT_MODE))
    edge = _fs.normalize_edge(cfg.get("peeker_edge", _fs.DEFAULT_EDGE))
    fullscreen = MenuGroup("全屏时…", (
        item(ID_FS_ALWAYS, radio(mode == _fs.MODE_ALWAYS, "始终显示")),
        item(ID_FS_PEEKER, radio(mode == _fs.MODE_PEEKER, "折叠成侧边挂件")),
        item(ID_FS_HIDDEN, radio(mode == _fs.MODE_HIDDEN, "完全隐藏")),
        item(ID_FS_DESKTOP, radio(mode == _fs.MODE_DESKTOP, "沉到桌面层")),
        item(SEPARATOR, ""),
        item(ID_FS_EDGE, "挂件贴" + ("左边" if edge == "left" else "右边") + "（点一下切换）"),
    ))
    return [interact, tools, dress, settings, fullscreen]


def all_commands(groups: list[MenuGroup]) -> list[int]:
    return [it.command for g in groups for it in g.items if it.command is not None]
