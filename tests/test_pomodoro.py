# -*- coding: utf-8 -*-
"""番茄钟：整分钟开始、最后一秒显示、菜单文案三态。"""
from __future__ import annotations

from bichon import pomodoro as P


def test_start_seconds_clamps():
    assert P.start_seconds(25) == 1500
    assert P.start_seconds(0) == 60
    assert P.start_seconds(999) == 10800
    assert P.start_seconds("bad") == 1500


def test_format_remaining():
    assert P.format_remaining(65) == "01:05"
    assert P.format_remaining(1) == "00:01"
    assert P.format_remaining(0.4) == "00:01"   # 最后一秒不显示 00:00
    assert P.format_remaining(0) == "00:00"
    assert P.format_remaining(-5) == "00:00"


def test_label_running():
    assert P.label(25, {"end": 65.0}, 0.0, 0.0) == "番茄钟：关（还剩 01:05）"


def test_label_just_finished():
    assert P.label(25, None, 10.0, 1.0) == "番茄钟：关（刚完成）"


def test_label_idle():
    assert P.label(45, None, 0.0, 1.0) == "番茄钟：开 45 分钟"
    assert P.label(0, None, 0.0, 1.0) == "番茄钟：开 25 分钟"


def test_focus_minutes():
    assert P.focus_minutes(125) == 2
    assert P.focus_minutes(59) == 0
