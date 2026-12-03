# -*- coding: utf-8 -*-
"""启动脚本回归：纯 ASCII、无 BOM、无 cmd 元字符陷阱、无变量展开笔误。

背景：中文 Windows 的 cmd 默认代码页是 GBK，UTF-8 中文 .bat 会被逐字误读成
「不是内部或外部命令」。纯 ASCII 在任何 ANSI 代码页下字节映射一致，可根治。
"""
from __future__ import annotations

import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
BAT = ROOT / "启动比熊.bat"


def _text() -> str:
    return BAT.read_bytes().decode("ascii")


def test_bat_is_ascii_and_has_no_bom():
    raw = BAT.read_bytes()
    assert raw, "启动脚本为空"
    assert all(b < 128 for b in raw), "启动脚本含非 ASCII 字节，会在 GBK cmd 下乱码"
    assert not raw.startswith(b"\xef\xbb\xbf"), "不要加 UTF-8 BOM，cmd 会把 BOM 当命令"


def test_line_endings_are_crlf():
    raw = BAT.read_bytes()
    assert b"\r\n" in raw, "批处理建议用 CRLF 行尾"
    assert b"\n" not in raw.replace(b"\r\n", b""), "存在孤立的 LF 行尾"


def test_no_variable_expansion_typo():
    text = _text()
    assert "%%APPDATA%%" not in text, "批处理文件里变量用单百分号，%% 只在 for 里用"
    assert "%APPDATA%\\BichonPet\\pet.log" in text


def test_no_codepage_switch():
    # chcp 65001 对已按 GBK 读入的批处理行不生效，反而制造更多混乱
    assert "chcp " not in _text().lower()


def test_rem_lines_have_no_cmd_metacharacters():
    for line in _text().splitlines():
        if line.strip().lower().startswith("rem "):
            for ch in (">", "|", "&", "^"):
                assert ch not in line, f"rem 行里的 {ch!r} 会被 cmd 当元字符: {line}"


def test_echo_lines_have_no_cmd_metacharacters():
    for line in _text().splitlines():
        s = line.strip()
        if s.lower().startswith("echo("):
            for ch in ("|", "&", "^"):
                assert ch not in s, f"echo 行里的 {ch!r} 会被 cmd 当分隔符: {s}"


def test_key_control_flow_present():
    text = _text()
    assert 'python.exe -c "import pet"' in text
    assert "if errorlevel 1 goto PRECHECK_FAIL" in text
    assert "pythonw.exe" in text and 'start "" pythonw.exe' in text
    assert "pause" in text
    for label in ("PRECHECK_FAIL", "NOPY", "NOPYW"):
        assert f":{label}" in text
    assert 'if exist "%TEMP%\\bichonpet_precheck.log" type' in text
