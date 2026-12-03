# -*- coding: utf-8 -*-
"""日志限流与字体兜底。"""
from __future__ import annotations

import os

from bichon import fonts as F
from bichon import logging_util as L


def test_log_throttles_repeated_errors(tmp_path):
    path = str(tmp_path / "pet.log")
    L.configure(path)
    assert L.log("boom", level="ERROR", key="frame") is True
    assert L.log("boom", level="ERROR", key="frame") is False
    assert L.log("boom", level="ERROR", key="frame") is False
    assert L.log("other", level="ERROR", key="other") is True
    content = open(path, encoding="utf-8").read()
    assert content.count("boom") == 1
    assert "other" in content


def test_log_truncates_long_traceback(tmp_path):
    path = str(tmp_path / "pet.log")
    L.configure(path)
    L.log("x" * 9000, level="ERROR", key="long")
    assert os.path.getsize(path) < 5000
    assert "truncated" in open(path, encoding="utf-8").read()


def test_recent_errors_only_returns_errors(tmp_path):
    L.configure(str(tmp_path / "pet.log"))
    L.log("info line", level="INFO", key="i")
    L.log_exception("ctx", ValueError("bad"), key="e")
    errs = L.recent_errors()
    assert len(errs) == 1 and "ctx" in errs[0]


def test_log_exception_accepts_string_and_exception(tmp_path):
    L.configure(str(tmp_path / "pet.log"))
    assert L.log_exception("a", "traceback text", key="a") is True
    assert L.log_exception("b", RuntimeError("boom"), key="b") is True


def test_font_candidates_and_load_never_raise():
    assert F.font_candidates()
    assert F.font_candidates(bold=True, latin=True)
    for size in (8, 11, 21):
        font = F.load_font(size)
        assert hasattr(font, "getbbox")
        assert font.getbbox("A")
    assert F.font_report()


def test_module_level_fonts_are_usable():
    for name in ("FONT_SMALL", "FONT_KEY", "FONT_KEY_S", "FONT_CN", "FONT_CN_S",
                 "FONT_CN_B", "FONT_CN_BB", "FONT_CN_T", "FONT_NUM"):
        font = getattr(F, name)
        assert hasattr(font, "getbbox"), name
