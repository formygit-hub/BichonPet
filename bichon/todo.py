# -*- coding: utf-8 -*-
"""todo.txt 的纯逻辑：解析、勾选、追加。全部原子写，可脱离 Win32 单测。"""
from __future__ import annotations

import os

_HEADER = "# 一行一条，`- [ ] 内容` 或直接写内容；办完会自己划成 `- [x]`\n"
_PREFIXES = ("- [ ]", "- [x]", "- [X]", "* [ ]", "* [x]", "+ [ ]", "[ ]", "[x]", "[X]")
_DONE_MARKERS = ("- [x]", "- [X]", "* [x]", "[x]", "[X]", "+ [x]")


def strip_prefix(line: str) -> tuple[str, bool]:
    """剥掉常见待办前缀，返回 (内容, 是否已完成)。"""
    s = line.strip()
    for pre in _PREFIXES:
        if s.lower().startswith(pre.lower()):
            return s[len(pre):].strip(), ("x" in pre.lower())
    for pre in ("-", "*", "+"):
        if s.startswith(pre + " "):
            return s[len(pre):].strip(), False
    return s, False


def parse_text(text: str) -> list[str]:
    """返回还没完成的条目；注释与空行跳过。"""
    items: list[str] = []
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        body, done = strip_prefix(s)
        if s.startswith(_DONE_MARKERS):
            done = True
        if body and not done:
            items.append(body)
    return items


def parse(path: str) -> list[str]:
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return parse_text(fh.read())
    except (OSError, UnicodeError):
        return []


def atomic_write(path: str, text: str) -> bool:
    """临时文件 + os.replace；失败时原文件保持完整。"""
    tmp = path + ".tmp"
    try:
        parent = os.path.dirname(os.path.abspath(path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            try:
                os.fsync(fh.fileno())
            except OSError:
                pass
        os.replace(tmp, path)
        return True
    except OSError:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass
        return False


def ensure_file(path: str) -> bool:
    if os.path.exists(path):
        return True
    return atomic_write(path, _HEADER)


def mark_done(path: str, text: str) -> bool:
    """把第一条内容相同的未完成项划成 `- [x]`，并挪到文件末尾。"""
    if not text:
        return False
    try:
        with open(path, "r", encoding="utf-8") as fh:
            lines = fh.read().splitlines()
    except (OSError, UnicodeError):
        return False

    keep: list[str] = []
    hit = False
    for line in lines:
        s = line.strip()
        if not s or s.startswith("#"):
            keep.append(line)
            continue
        body, is_done = strip_prefix(s)
        if is_done:
            keep.append(line)
            continue
        if not hit and body == text:
            hit = True
            keep.append("- [x] " + body)
            continue
        keep.append(line)
    if not hit:
        return False

    active = [ln for ln in keep if not ln.strip().startswith("- [x] ")]
    done = [ln for ln in keep if ln.strip().startswith("- [x] ")]
    while active and not active[-1].strip():
        active.pop()
    out = active + ([""] + done if done else [])
    return atomic_write(path, "\n".join(out).rstrip() + "\n")


def append_todo(path: str, text: str) -> bool:
    text = (text or "").strip()
    if not text:
        return False
    if not ensure_file(path):
        return False
    try:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write("- [ ] " + text + "\n")
        return True
    except OSError:
        return False
