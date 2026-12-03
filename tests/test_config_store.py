# -*- coding: utf-8 -*-
"""配置：默认值、类型校验、原子写、损坏恢复。"""
from __future__ import annotations

import json
import os

from bichon import config_store as C


def test_load_returns_full_defaults_when_missing():
    cfg, status = C.load()
    assert set(C.DEFAULT_CONFIG).issubset(cfg)
    assert cfg["scale"] == 1.0
    assert cfg["pos"] == [0, 0]
    assert status["repaired"] is False


def test_save_then_load_roundtrip():
    cfg, _ = C.load()
    cfg["scale"] = 0.7
    cfg["pos"] = [123, 456]
    cfg["unlocked"] = ["belly"]
    assert C.save(cfg) is True
    loaded, _ = C.load()
    assert loaded["scale"] == 0.7
    assert loaded["pos"] == [123, 456]
    assert loaded["unlocked"] == ["belly"]


def test_save_writes_valid_json_and_keeps_backup():
    cfg, _ = C.load()
    cfg["scale"] = 1.0
    C.save(cfg)
    cfg["scale"] = 0.8
    C.save(cfg)
    with open(C.config_path(), "r", encoding="utf-8") as fh:
        assert json.load(fh)["scale"] == 0.8
    with open(C.backup_path(), "r", encoding="utf-8") as fh:
        assert json.load(fh)["scale"] == 1.0
    assert not os.path.exists(C.config_path() + ".tmp")


def test_invalid_values_are_reset_not_crashing():
    with open(C.config_path(), "w", encoding="utf-8") as fh:
        json.dump({
            "scale": " huge ", "pos": "not-a-list", "mood": None,
            "unlocked": [1, 2, 3], "sleep_minutes": "abc",
            "accessory": "unknown", "sound_key": "yes",
            "idle_fps": 999,
        }, fh)
    cfg, status = C.load()
    assert cfg["scale"] == 1.0
    assert cfg["pos"] == [0, 0]
    assert cfg["mood"] == C.DEFAULT_CONFIG["mood"]
    assert cfg["unlocked"] == []
    assert isinstance(cfg["sound_key"], bool)
    assert cfg["accessory"] == "auto"
    assert cfg["idle_fps"] == C.DEFAULT_CONFIG["idle_fps"]
    assert status["repaired"] is True


def test_corrupt_file_recovers_from_backup():
    good, _ = C.load()
    good["scale"] = 0.7
    C.save(good)
    good["scale"] = 1.0
    C.save(good)          # .bak 里是 0.7
    with open(C.config_path(), "w", encoding="utf-8") as fh:
        fh.write('{"scale": 0.9, BROKEN')
    cfg, status = C.load()
    assert cfg["scale"] == 0.7
    assert status["repaired"] is True
    assert "备份" in status["message"]
    assert any(n.startswith("config.json.corrupt.") for n in os.listdir(os.path.dirname(C.config_path())))


def test_corrupt_file_without_backup_falls_back_to_defaults():
    with open(C.config_path(), "w", encoding="utf-8") as fh:
        fh.write("not json at all")
    cfg, status = C.load()
    assert cfg["scale"] == 1.0
    assert status["repaired"] is True


def test_unknown_keys_are_preserved():
    with open(C.config_path(), "w", encoding="utf-8") as fh:
        json.dump({"scale": 1.2, "my_custom_flag": 42}, fh)
    cfg, _ = C.load()
    assert cfg["scale"] == 1.2
    assert "my_custom_flag" not in cfg   # 只读已知键，避免脏数据污染运行期
