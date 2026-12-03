# -*- coding: utf-8 -*-
"""DPI：缩放系数、边距换算、异常输入容错。"""
from __future__ import annotations

from bichon import dpi as D


def test_scale_from_dpi():
    assert D.scale_from_dpi(96) == 1.0
    assert D.scale_from_dpi(192) == 2.0
    assert D.scale_from_dpi(144) == 1.5
    assert D.scale_from_dpi(0) == 1.0
    assert D.scale_from_dpi("oops") == 1.0
    assert D.scale_from_dpi(100000) == 1.0


def test_roundtrip():
    assert D.logical_to_physical(8, 2.0) == 16
    assert D.physical_to_logical(16, 2.0) == 8
    assert D.physical_to_logical(16, 0) == 16


def test_scale_margin():
    assert D.scale_margin(8, 96) == 8
    assert D.scale_margin(8, 192) == 16
    assert D.scale_margin(8, 0) == 8
