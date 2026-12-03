# -*- coding: utf-8 -*-
"""对外版本号统一为 v3：单一来源、文档口径、tag 名称一致性。"""
from __future__ import annotations

import re


def test_package_version_is_3():
    import bichon

    assert bichon.__version__ == "3"
    assert "__version__" in bichon.__all__


def test_pet_exposes_version_and_logs_it():
    """pet.py 必须引用包的单一版本来源，且真的用起来（不是死常量）。"""
    import pet

    assert pet.APP_VERSION == "3"
    src = open("pet.py", encoding="utf-8").read()
    assert "from bichon import __version__ as APP_VERSION" in src
    assert 'f"启动 BichonPet v{APP_VERSION}' in src


def test_changelog_has_single_v3_release_heading():
    """顶部只能有一条对外发布标题 v3；补丁号全部降级进折叠区。"""
    text = open("CHANGELOG.md", encoding="utf-8").read()
    primary = re.findall(r"(?m)^## (v[^\s（]+)", text)
    assert primary[0] == "v3", f"第一条发布版本应为 v3，实际 {primary[0]}"
    assert "v3.1.5" not in primary and "v3.0" not in primary, \
        "对外发布列表里不该出现补丁号"
    assert re.search(r"(?m)^## v3（工程化改造）", text)
    assert text.count("<details>") == 1 and text.count("</details>") == 1
    assert not re.search(r"(?m)^## v3\.[0-9]", text), "折叠区补丁标题没降级为 ###"
    # 上游历史保持原样
    for old in ("## v2.2", "## v2.1", "## v2.0", "## v1.0"):
        assert old in text


def test_docs_do_not_advertise_patch_versions():
    """README / VERIFY / CONTRIBUTING 对外只讲 v3 与 v2 基线。"""
    for name in ("README.md", "VERIFY.md", "CONTRIBUTING.md"):
        text = open(name, encoding="utf-8").read()
        leaked = re.findall(r"v3\.[0-9]+(?:\.[0-9]+)?", text)
        assert not leaked, f"{name} 仍对外宣称补丁版本：{leaked}"


def test_release_tag_is_v3():
    """CI 的 tag 规则兼容 v3；发布说明里写明 tag 名。"""
    text = open("CHANGELOG.md", encoding="utf-8").read()
    assert "tag `v3`" in text
    build = open(".github/workflows/build.yml", encoding="utf-8").read()
    assert 'tags: ["v*"]' in build, "v3 tag 不会触发打包"
