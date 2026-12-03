# -*- coding: utf-8 -*-
"""全屏四档策略：枚举/迁移、按显示器检测、迟滞、挂件几何、菜单单选。"""
from __future__ import annotations

import json

from bichon import config_store as C
from bichon import fullscreen as F
from bichon import menu as M


def test_modes_and_labels():
    assert F.MODES == ("always", "peeker", "hidden", "desktop")
    assert F.DEFAULT_MODE == "peeker"
    assert set(F.MODE_LABELS) == set(F.MODES)
    assert F.normalize_mode("nonsense") == "peeker"
    assert F.normalize_edge("nonsense") == "right"
    assert F.normalize_edge("left") == "left"


def test_migrate_legacy_bool():
    assert F.migrate(True, None) == "peeker"
    assert F.migrate(False, None) == "always"
    assert F.migrate(True, "hidden") == "hidden"     # 新字段优先
    assert F.migrate(None, None) == "peeker"


def test_config_load_migrates_legacy_bool(tmp_path, monkeypatch):
    p = tmp_path / "config.json"
    p.write_text(json.dumps({"auto_hide_fullscreen": False, "scale": 0.8}),
                 encoding="utf-8")
    cfg, status = C.load(str(p))
    assert cfg["fullscreen_mode"] == "always"
    assert cfg["scale"] == 0.8
    assert status["migrated_mode"] == "always"


def test_config_load_keeps_explicit_mode(tmp_path):
    p = tmp_path / "config.json"
    p.write_text(json.dumps({"auto_hide_fullscreen": True,
                             "fullscreen_mode": "desktop"}), encoding="utf-8")
    cfg, _ = C.load(str(p))
    assert cfg["fullscreen_mode"] == "desktop"


def test_config_rejects_invalid_mode_and_edge(tmp_path):
    p = tmp_path / "config.json"
    p.write_text(json.dumps({"fullscreen_mode": "peek", "peeker_edge": "top"}),
                 encoding="utf-8")
    cfg, status = C.load(str(p))
    assert cfg["fullscreen_mode"] == "peeker"
    assert cfg["peeker_edge"] == "right"
    assert status["repaired"] is True


def test_covers_screen_uses_monitor_origin():
    # 副屏在负坐标：旧实现拿 (0,0,w,h) 比会误判
    secondary = (-1920, 0, 0, 1080)
    assert F.covers_screen((-1920, 0, 0, 1080), secondary) is True
    assert F.covers_screen((-1918, 0, 0, 1080), secondary) is True   # 2px 容差内
    assert F.covers_screen((-1917, 0, 0, 1080), secondary) is False  # 超出容差
    assert F.covers_screen((0, 0, 1920, 1080), secondary) is False   # 主屏窗口不算副屏全屏
    # 兼容旧的两元组 (宽, 高)
    assert F.covers_screen((0, 0, 1920, 1080), (1920, 1080)) is True
    assert F.covers_screen((0, 0, 1900, 1080), (1920, 1080)) is False
    assert F.covers_screen((0, 0, 100, 100), (0, 0)) is False


def test_votebox_enter_needs_two_votes_exit_is_fast():
    v = F.VoteBox(enter_votes=2, exit_votes=1)
    assert v.update(True) == (False, False)      # 第 1 票，先不动
    assert v.update(True) == (True, True)        # 第 2 票才切换
    assert v.update(True) == (True, False)
    assert v.update(False) == (False, True)      # 退出立刻恢复
    v.reset(True)
    assert v.value is True and v.update(True) == (True, False)


def test_votebox_ignores_single_flicker():
    v = F.VoteBox()
    assert v.update(True)[1] is False
    assert v.update(False) == (False, False)     # 一闪而过，不切换
    assert v.value is False


def test_peeker_rect_and_window_pos():
    r = F.peeker_rect(480, 470, "right")
    assert r[2] - r[0] == F.PEEKER_SIZE and r[3] - r[1] == F.PEEKER_SIZE
    assert r[2] > 400                          # 贴画布右缘
    left = F.peeker_rect(480, 470, "left")
    assert left[0] == F.PEEKER_MARGIN
    mon = (0, 0, 1920, 1080)
    xr, yr = F.peeker_window_pos(mon, 480, 470, "right")
    xl, _ = F.peeker_window_pos(mon, 480, 470, "left")
    assert xr == 1920 - 480 and xl == 0
    assert 0 <= yr <= 1080 - 470
    # 窗口右缘 + 画布内挂件右缘，正好贴屏幕右边
    assert xr + r[2] <= 1920 and xr + r[2] >= 1920 - 12


def test_hovering():
    rect = F.peeker_rect(480, 470, "right")
    wx, wy = 1440, 305
    cx = wx + (rect[0] + rect[2]) // 2
    cy = wy + (rect[1] + rect[3]) // 2
    assert F.hovering((cx, cy), (wx, wy), rect) is True
    assert F.hovering((0, 0), (wx, wy), rect) is False


def test_menu_has_radio_group_for_four_modes():
    groups = M.build_items({})
    fs = [g for g in groups if g.label == "全屏时…"]
    assert len(fs) == 1
    texts = [it.text for it in fs[0].items]
    assert any("● 折叠成侧边挂件" in t for t in texts)   # 默认档有单选标记
    assert sum(1 for t in texts if t.startswith("● ")) == 1
    assert sum(1 for t in texts if t.startswith("○ ")) == 3
    assert any("挂件贴" in t for t in texts)
    settings = [g for g in groups if g.label == "设置"][0]
    assert any("待机小动作" in it.text for it in settings.items)


def test_menu_marks_selected_mode():
    groups = M.build_items({"cfg": {"fullscreen_mode": "desktop"}})
    texts = [it.text for g in groups for it in g.items]
    assert "● 沉到桌面层" in texts
    assert "○ 折叠成侧边挂件" in texts
