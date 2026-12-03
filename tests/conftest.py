# -*- coding: utf-8 -*-
"""测试隔离：把用户数据目录指到每个用例自己的临时目录，绝不碰真实配置。"""
from __future__ import annotations

import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.fixture(autouse=True)
def isolated_data(tmp_path, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()
    monkeypatch.setenv("BICHONPET_DATA_DIR", str(data))
    from bichon import logging_util
    logging_util.configure(str(data / "pet.log"))
    yield data
    logging_util.reset()
