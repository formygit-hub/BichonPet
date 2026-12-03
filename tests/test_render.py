# -*- coding: utf-8 -*-
"""渲染：预乘字节序、描边、空闲帧率决策。"""
from __future__ import annotations

from PIL import Image

from bichon import render as R


def test_premultiply_bgra_and_values():
    img = Image.new("RGBA", (1, 1), (100, 150, 200, 128))
    buf, w, h = R.premultiply_rgba(img)
    assert (w, h) == (1, 1)
    assert len(buf) == 4
    # B=200*128//255=100, G=150*128//255=75, R=100*128//255=50
    assert list(buf) == [100, 75, 50, 128]


def test_premultiply_full_alpha_keeps_channels():
    img = Image.new("RGBA", (2, 1), (10, 20, 30, 255))
    buf, w, h = R.premultiply_rgba(img)
    assert len(buf) == 8
    assert list(buf[:4]) == [30, 20, 10, 255]


def test_premultiply_transparent_is_zero_rgb():
    img = Image.new("RGBA", (1, 1), (200, 100, 50, 0))
    buf, _, _ = R.premultiply_rgba(img)
    assert list(buf) == [0, 0, 0, 0]


def test_hit_test_alpha_shape():
    img = Image.new("RGBA", (16, 8), (0, 0, 0, 255))
    a = R.hit_test_alpha(img, step=4)
    assert a.shape == (2, 4)


def test_add_outline_does_not_change_size_or_mode():
    img = Image.new("RGBA", (30, 30), (0, 0, 0, 0))
    img.putpixel((15, 15), (255, 255, 255, 255))
    out = R.add_outline(img, width=2)
    assert out.size == img.size and out.mode == "RGBA"
    assert out.getpixel((15, 15))[3] == 255


def test_is_busy_states():
    assert R.is_busy({"fetch": {"t0": 0}}, 1.0) is True
    assert R.is_busy({"bubble": {"until": 2.0}}, 1.0) is True
    assert R.is_busy({"kb_alpha": 0.5}, 1.0) is True
    assert R.is_busy({}, 1.0) is False
    assert R.is_busy({"bubble": {"until": 0.5}}, 1.0) is False


def test_choose_fps():
    assert R.choose_fps({"fetch": 1}, 0.0) == 30
    assert R.choose_fps({}, 0.0) == 20
    assert R.choose_fps({"sleeping": True}, 0.0) == 8
    assert R.choose_fps({}, 0.0, idle_fps=999, sleep_fps=999) == 30
    assert R.choose_fps({"sleeping": True}, 0.0, sleep_fps=0) == 1


def test_should_render():
    assert R.should_render(1.0, 0.0, 30) is True      # last_blit=0 表示首次，无条件渲染
    assert R.should_render(1.0, 0.5, 0) is False      # fps<=0 不渲染
    assert R.should_render(0.51, 0.5, 30) is False    # 才过 10ms，不到 33ms
    assert R.should_render(0.55, 0.5, 30) is True     # 过 50ms，放行
    assert R.should_render(0.55, 0.5, 20) is True     # 过 50ms，正好等于 1/20
    assert R.should_render(0.54, 0.5, 20) is False    # 40ms 还不到 50ms
