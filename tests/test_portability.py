# -*- coding: utf-8 -*-
"""可移植性：仓库推到 GitHub 后，CI 必须能在干净的 Windows runner 上跑通。"""
from __future__ import annotations

import pathlib


def test_no_sandbox_absolute_paths():
    """任何 .py / .yml / .ini / .md 里都不能出现沙盒绝对路径。"""
    # 拼接构造，避免本文件自身被下面的扫描命中
    needle = "/data" + "/workspace"
    bad = []
    for pattern in ("*.py", "bichon/*.py", "tests/*.py", "tools/*.py",
                    ".github/workflows/*.yml", "*.ini", "*.md", "docs/*.md"):
        for p in pathlib.Path(".").glob(pattern):
            if needle in p.read_text(encoding="utf-8"):
                bad.append(str(p))
    assert not bad, f"这些文件带了沙盒绝对路径，推到 CI 会失败：{bad}"


def test_ci_runs_pytest_from_repo_root():
    build = pathlib.Path(".github/workflows/build.yml").read_text(encoding="utf-8")
    assert "pytest -q" in build
    assert 'tags: ["v*"]' in build, "v3 tag 不会触发打包"
    assert "softprops/action-gh-release" in build, "tag 推送后不会自动建 Release"
    ini = pathlib.Path("pytest.ini").read_text(encoding="utf-8")
    assert "testpaths = tests" in ini


def test_tests_do_not_depend_on_local_snapshot_files():
    """测试只能依赖仓库内文件；历史基线用内嵌片段，不读外部快照。"""
    # 名字同样拼接构造，避免本文件自己命中自己
    names = ["raw" + "_pet.py", "raw_" + "README.md",
             "commits." + "json", "tree." + "json"]
    for p in pathlib.Path("tests").glob("*.py"):
        text = p.read_text(encoding="utf-8")
        for name in names:
            assert name not in text, f"{p.name} 仍依赖外部快照 {name}"
