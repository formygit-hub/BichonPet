# -*- coding: utf-8 -*-
"""菜单：分组、命令 id 唯一、与 _menu_action 的处理集合完全对齐。"""
from __future__ import annotations

from bichon import menu as M


def test_five_groups():
    groups = M.build_items({})
    assert [g.label for g in groups] == [
        "互动", "小工具", "装扮与成就", "设置", "全屏时…"]
    assert all(len(g.items) > 0 for g in groups)


def test_every_handled_id_present_and_unique():
    groups = M.build_items({})
    ids = M.all_commands(groups)
    assert len(ids) == len(set(ids)), "菜单里出现重复命令 id"
    assert set(ids) == set(M.HANDLED_IDS), "菜单项与 _menu_action 分支不一致"


def test_dynamic_labels():
    groups = M.build_items({
        "cfg": {"show_keyboard": True, "remind_on": False, "outline_on": True},
        "pomo_label": "番茄钟：关（还剩 00:30）",
        "accessory": "collar", "pet_count": 3, "ball_count": 2, "push_count": 1,
    })
    texts = [it.text for g in groups for it in g.items]
    assert "√ 显示键盘" in texts
    assert "  久坐/喝水提醒" in texts
    assert "√ 浅色壁纸描边" in texts
    assert "装扮 · 金项圈（再点换下一套）" in texts
    assert any("摸头 3" in t for t in texts)
    assert "番茄钟：关（还剩 00:30）" in texts


def test_separators_have_no_command():
    groups = M.build_items({})
    seps = [it for g in groups for it in g.items if it.command is None]
    assert len(seps) >= 3
    assert all(it.text == "" for it in seps)


def test_accessory_label_fallback():
    assert M.accessory_label("hat") == "生日帽"
    assert M.accessory_label("nonsense") == "自动（按节日）"
