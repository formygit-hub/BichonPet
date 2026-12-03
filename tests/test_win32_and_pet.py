# -*- coding: utf-8 -*-
"""Win32 兼容层 + 整程序导入冒烟：确保纯逻辑在任何平台都能跑。"""
from __future__ import annotations

import pytest

from bichon import win32_api as W


def test_all_exported_names_exist():
    for name in W.__all__:
        assert hasattr(W, name), f"win32_api.__all__ 里的 {name} 不存在"


def test_constants():
    assert W.MF_POPUP == 0x10
    assert W.MF_SEPARATOR == 0x800
    assert W.WM_APP_SHOW == W.WM_APP + 1
    assert W.ERROR_ALREADY_EXISTS == 183
    assert W.SW_HIDE == 0 and W.SW_SHOW == 5


def test_structures_are_defined():
    import ctypes
    for cls in (W.WNDCLASSEXW, W.BITMAPINFOHEADER, W.BITMAPINFO,
                W.BLENDFUNCTION, W.AppBarData, W.SYSTEM_POWER_STATUS, W.MONITORINFO):
        assert issubclass(cls, ctypes.Structure)


@pytest.mark.skipif(W.IS_WINDOWS, reason="仅在非 Windows 上验证空桩")
def test_non_windows_stub():
    assert W.set_dpi_awareness() == "non-windows"
    assert W.screen_metrics() == (0, 0)
    assert W.get_dpi_for_monitor(None) == 96
    assert W.wake_existing_window() is False
    assert (W.user32.GetAsyncKeyState(65) & 0x8000) == 0


def test_import_pet_and_build_frame():
    """整程序在 Linux 上也能 import + 实例化 + 合成一帧（靠空桩与字体兜底）。"""
    import pet
    assert isinstance(pet.CFG, dict)
    for key in ("outline_on", "auto_hide_fullscreen", "idle_fps", "sleep_fps",
                "fullscreen_mode", "peeker_edge", "ambient_enabled"):
        assert key in pet.CFG
    assert pet.CONFIG_PATH.endswith("config.json")
    assert len(pet.KEY_RECTS) > 40 and len(pet.VK_CHAR) > 90

    p = pet.Pet()
    img = p.compose(pet.now_t())
    assert img.mode == "RGBA" and img.size == (480, 470)
    buf, w, h = pet._render.premultiply_rgba(img)
    assert len(buf) == w * h * 4


def test_render_state_and_menu_actions():
    import pet

    class Dummy(pet.Pet):
        _render_state = pet.PetWindow._render_state
        for _n in ("_fs_config", "_zorder", "_apply_zorder", "_set_hidden",
                   "_peeker_rect", "_place_peeker", "_enter_peeker",
                   "_exit_peeker", "_peeker_minimized", "_update_peeker_hover",
                   "_compose_peeker", "_set_mode", "_sync_fullscreen",
                   "_render_state", "_menu_action", "_auto_pos",
                   "_desktop_rect", "_desktop_edges", "_initial_pos",
                   "_save_pos", "set_scale", "move_to"):
            locals()[_n] = getattr(pet.PetWindow, _n)
        del _n

    p = Dummy()
    p.cfg = dict(pet.CFG)          # 隔离，避免污染模块级 CFG
    p.win_x = p.win_y = 0
    p.hwnd = 0
    now = pet.now_t()
    state = p._render_state(now)
    assert "dragging" in state and "sleeping" in state
    assert pet._render.choose_fps(state, now) in (8, 20, 30)

    p._sync_fullscreen(now)
    assert getattr(p, "_hidden_by_fullscreen", False) is False

    before = p.cfg["outline_on"]
    p._menu_action(pet._menu.ID_OUTLINE)
    assert p.cfg["outline_on"] is (not before)

    # 四档策略逐个切一遍，确认菜单 id 与配置值一一对应
    for cid, want in ((pet._menu.ID_FS_ALWAYS, "always"),
                      (pet._menu.ID_FS_PEEKER, "peeker"),
                      (pet._menu.ID_FS_HIDDEN, "hidden"),
                      (pet._menu.ID_FS_DESKTOP, "desktop")):
        p._menu_action(cid)
        assert p.cfg["fullscreen_mode"] == want
    assert p._zorder() is pet.HWND_NOTOPMOST

    edge = p.cfg["peeker_edge"]
    p._menu_action(pet._menu.ID_FS_EDGE)
    assert p.cfg["peeker_edge"] != edge

    before_ambient = p.cfg["ambient_enabled"]
    p._menu_action(pet._menu.ID_AMBIENT)
    assert p.cfg["ambient_enabled"] is (not before_ambient)

    # 挂件画面：只有角落一小块不透明，其余穿透
    img = p._compose_peeker()
    assert img.size == (480, 470) and img.mode == "RGBA"
    bbox = img.getchannel("A").getbbox()
    assert bbox is not None and (bbox[2] - bbox[0]) < 80 and (bbox[3] - bbox[1]) < 80


@pytest.mark.skipif(W.IS_WINDOWS, reason="Windows 上会启动真实键鼠采样线程")
def test_poll_input_with_stub():
    import pet

    class Dummy(pet.Pet):
        _auto_pos = pet.PetWindow._auto_pos
        _desktop_rect = pet.PetWindow._desktop_rect
        _desktop_edges = pet.PetWindow._desktop_edges
        move_to = lambda self, x, y: None

    p = Dummy()
    p.cfg = dict(pet.CFG)
    p.cfg["pos"] = [100, 100]      # 跳过"跟随光标换屏"分支
    p.win_x = p.win_y = 0
    p.poll_input()
    assert isinstance(p.keys_down, set)
    assert isinstance(p.cursor, tuple) and len(p.cursor) == 2
