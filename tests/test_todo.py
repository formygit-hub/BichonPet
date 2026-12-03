# -*- coding: utf-8 -*-
"""待办：前缀解析、勾选写回、原子写、追加。"""
from __future__ import annotations

from bichon import todo as T


def test_strip_prefix_variants():
    assert T.strip_prefix("- [ ] 买牛奶") == ("买牛奶", False)
    assert T.strip_prefix("- [x] 写 README") == ("写 README", True)
    assert T.strip_prefix("- [X] 跑一圈") == ("跑一圈", True)
    assert T.strip_prefix("* 充电") == ("充电", False)
    assert T.strip_prefix("[ ] 整理截图") == ("整理截图", False)
    assert T.strip_prefix("[x] 提交") == ("提交", True)
    assert T.strip_prefix("直接写一行") == ("直接写一行", False)


def test_parse_text_skips_comments_and_done():
    text = "# 说明\n- [ ] 甲\n- [x] 乙\n- [X] 丙\n\n* 丁\n"
    assert T.parse_text(text) == ["甲", "丁"]


def test_mark_done_moves_item_to_end(tmp_path):
    path = str(tmp_path / "todo.txt")
    T.atomic_write(path, "# 说明\n- [ ] 甲\n- [ ] 乙\n")
    assert T.mark_done(path, "甲") is True
    content = (tmp_path / "todo.txt").read_text(encoding="utf-8")
    assert "- [x] 甲" in content
    assert content.index("- [ ] 乙") < content.index("- [x] 甲")
    assert T.parse(path) == ["乙"]


def test_mark_done_missing_item_returns_false(tmp_path):
    path = str(tmp_path / "todo.txt")
    T.atomic_write(path, "- [ ] 甲\n")
    assert T.mark_done(path, "不存在") is False
    assert (tmp_path / "todo.txt").read_text(encoding="utf-8") == "- [ ] 甲\n"


def test_mark_done_never_leaves_temp_file(tmp_path):
    path = str(tmp_path / "todo.txt")
    T.atomic_write(path, "- [ ] 甲\n")
    T.mark_done(path, "甲")
    assert not (tmp_path / "todo.txt.tmp").exists()


def test_append_todo_creates_file_with_header(tmp_path):
    path = str(tmp_path / "new.txt")
    assert T.append_todo(path, "给狗买零食") is True
    content = (tmp_path / "new.txt").read_text(encoding="utf-8")
    assert content.startswith("#")
    assert "- [ ] 给狗买零食" in content
    assert T.parse(path) == ["给狗买零食"]


def test_append_todo_ignores_blank(tmp_path):
    path = str(tmp_path / "x.txt")
    assert T.append_todo(path, "   ") is False
    assert T.ensure_file(path) is True
