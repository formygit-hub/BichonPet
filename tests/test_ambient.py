# -*- coding: utf-8 -*-
"""待机小动作：节奏三个旋钮、渐变曲线、单帧渲染（无重影）、防连续重复。

用户实机反馈（v3.1.3）："这样就不需要之前的渐变了啊，发现你改了渐变之后
会有重影，要么去渐变要么消除重影"。判定标准因此从「相邻帧差小」改成
**任何时刻画布上只有一张完整的狗帧** —— 两张姿态/尺寸/位置不同的整帧图
按 alpha 叠加，中间态必然同时看见两只半透明狗，这是 cross-fade 的固有属性，
换 alpha_composite / Image.blend 都消不掉。
"""
from __future__ import annotations

import ast
import inspect
import random
import textwrap

import pytest

from bichon import ambient as A

# 三代节奏基准，防止哪天又被"优化"回去
LEGACY = {"yawn": 1.5, "sleepy": 2.6, "lick": 1.0, "nuzzle": 1.8, "stare": 3.2}
V31 = {"yawn": 2.6, "sleepy": 3.6, "lick": 2.2, "nuzzle": 3.0, "stare": 3.8}
OUTFITS = ("hat", "scarf", "vest", "collar")


# ---------------------------------------------------------------- 节奏
def test_phase_is_continuous_and_monotonic():
    dur = A.duration("yawn")
    step = 0.05
    samples = [A.phase(0.0, dur, t) for t in
               [i * step for i in range(0, int(dur / step) + 3)]]
    assert samples[0][0] == "enter" and samples[0][1] == 0.0
    assert samples[-1][0] == "ended" and samples[-1][1] == 0.0
    alphas = [s[1] for s in samples]
    assert all(0.0 <= a <= 1.0 for a in alphas)
    for prev, cur in zip(alphas, alphas[1:]):
        assert abs(cur - prev) < 0.05, f"alpha 跳变 {prev:.3f} -> {cur:.3f}"
    assert max(abs(b - a) for a, b in zip(alphas, alphas[1:])) < 0.05
    assert [s[1] for s in samples if s[0] == "enter"] == sorted(
        [s[1] for s in samples if s[0] == "enter"])
    assert [s[1] for s in samples if s[0] == "exit"] == sorted(
        [s[1] for s in samples if s[0] == "exit"], reverse=True)
    assert any(s[0] == "hold" and s[1] == 1.0 for s in samples)


def test_phase_before_and_ended():
    assert A.phase(10.0, 3.0, 9.0)[0] == "before"
    assert A.phase(10.0, 3.0, 13.0001) == ("ended", 0.0, 1.0)


def test_phase_clamps_fade_to_available_duration():
    ph, alpha, _ = A.phase(0.0, 0.4, 0.2,
                           fade_in=A.FADE_IN, fade_out=A.FADE_OUT)
    assert ph in ("hold", "exit") and 0.0 <= alpha <= 1.0
    assert A.hold_seconds("lick") >= 0.0


def test_durations_are_longer_than_both_previous_versions():
    assert set(A.KINDS) == set(LEGACY) == set(V31)
    for kind in A.KINDS:
        assert A.duration(kind) > V31[kind] > LEGACY[kind], f"{kind} 没拉长"
    assert min(A.DURATIONS.values()) >= 6.0
    assert max(A.DURATIONS.values()) <= 10.0


def test_hold_is_long_enough_to_read_as_a_state():
    """最关键的一条：每个表情完全稳定的停留都 >= 2 秒。"""
    for kind in A.KINDS:
        assert A.hold_seconds(kind) >= 2.0, \
            f"{kind} 稳定停留只有 {A.hold_seconds(kind):.2f}s"
    assert A.hold_seconds("lick") == pytest.approx(2.5, abs=1e-9)
    assert A.hold_seconds("stare") == pytest.approx(5.5, abs=1e-9)


def test_fades_are_slow_and_exit_is_slower_than_enter():
    assert A.FADE_IN >= 1.2 and A.FADE_OUT >= 1.5
    assert A.FADE_OUT >= A.FADE_IN
    dur = A.duration("lick")
    assert A.phase(0.0, dur, 0.5)[0] == "enter"
    assert A.phase(0.0, dur, 0.5)[1] < 0.5


def test_full_cycle_is_minutes_apart():
    assert A.MIN_GAP > 55.0 and A.MAX_GAP > 55.0
    assert A.MIN_GAP + min(A.DURATIONS.values()) >= 80.0
    rng = random.Random(42)
    for _ in range(50):
        assert A.MIN_GAP <= A.next_gap(rng) <= A.MAX_GAP


def test_build_pool_by_daypart():
    assert "lick" in A.build_pool("afternoon", 0.1, 0.5, 0.8)
    assert "sleepy" in A.build_pool("night", 0.1, 0.5, 0.8)
    assert "yawn" in A.build_pool("morning", 0.1, 0.5, 0.8)
    assert "stare" in A.build_pool("noon", 0.9, 0.5, 0.8)
    assert "nuzzle" in A.build_pool("noon", 0.1, 0.9, 0.8)
    assert A.build_pool("???", 0.1, 0.5, 0.8)


def test_pick_kind_never_repeats_last_one():
    rng = random.Random(7)
    pool = ["yawn", "yawn", "lick"]
    for _ in range(100):
        assert A.pick_kind(pool, "yawn", rng) == "lick"
    assert A.pick_kind(["lick", "lick"], "lick", rng) == "lick"
    assert A.pick_kind([], None, rng) == "lick"
    assert A.pick_kind(["yawn"], None, rng) == "yawn"


def test_should_start_all_conditions():
    assert A.should_start(10.0, 9.0, True, False, False) is True
    assert A.should_start(8.0, 9.0, True, False, False) is False
    assert A.should_start(10.0, 9.0, False, False, False) is False
    assert A.should_start(10.0, 9.0, True, True, False) is False
    assert A.should_start(10.0, 9.0, True, False, True) is False


def test_stretch_is_continuous_and_returns_to_identity():
    assert A.stretch(0.0) == pytest.approx((1.0, 1.0))
    assert A.stretch(1.0) == pytest.approx((1.0, 1.0))
    w, h = A.stretch(0.5)
    assert w < 1.0 < h
    prev = A.stretch(0.0)[1]
    for i in range(1, 101):
        cur = A.stretch(i / 100.0)[1]
        assert abs(cur - prev) < 0.01, "形变不能跳变"
        prev = cur


def test_morph_is_bounded_and_acts_on_one_frame():
    """v3.1.3：alpha 只驱动单帧形变，不再是两帧的混合系数。"""
    assert A.morph(1.0) == pytest.approx((1.0, 0.0))
    sc, sink = A.morph(0.0)
    assert 0.9 < sc < 1.0 and sink > 0.0
    prev = A.morph(0.0)[0]
    for i in range(1, 101):
        cur = A.morph(i / 100.0)[0]
        assert cur >= prev - 1e-9 and abs(cur - prev) < 0.01
        prev = cur
    assert A.morph(-1.0) == A.morph(0.0) and A.morph(2.0) == A.morph(1.0)


def test_pant_alpha_is_continuous_and_slower_than_legacy():
    """装扮专属的喘气张嘴：原版 6.4 秒一次、0.4 秒的 0/1 硬切。"""
    assert A.PANT_PERIOD > 6.4 * 2
    assert A.PANT_DURATION > 0.4 * 4
    step = 0.05
    vals = [A.pant_alpha(i * step)
            for i in range(0, int(A.PANT_PERIOD / step) + 1)]
    assert all(0.0 <= v <= 1.0 for v in vals)
    assert max(abs(b - a) for a, b in zip(vals, vals[1:])) < 0.15
    assert any(v == 0.0 for v in vals) and any(v == 1.0 for v in vals)
    assert sum(1 for v in vals if v > 0.01) < len(vals) * 0.25


# ---------------------------------------------------------------- 无重影
def _render_path_source():
    """取渲染相关四个方法的源码，供静态断言用。"""
    import pet
    names = ("_sit_body", "_body_raw", "_ambient_expr", "_finish_expr")
    out = {}
    for n in names:
        fn = getattr(pet.Pet, n, None)
        assert fn is not None, f"缺方法 {n}"
        out[n] = textwrap.dedent(inspect.getsource(fn))
    return out


def test_render_path_never_blends_two_frames():
    """硬证据：四条渲染路径里没有任何两帧混合调用。

    v3.1 用过 alpha_composite(底图, fade(表情,a))，v3.1.2 换成
    Image.blend(under, over, a)，两者都会叠出重影。去掉之后这些词
    不应该再出现在渲染方法里（fade 仍允许用于键盘/气泡等其它图层）。
    """
    for name, src in _render_path_source().items():
        tree = ast.parse(src)
        # 只查真实调用节点；注释里提到历史实现不算
        bad = []
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            fn = node.func
            if isinstance(fn, ast.Attribute) and fn.attr in ("blend", "alpha_composite"):
                bad.append((getattr(fn.value, "id", "?"), fn.attr, node.lineno))
        assert not bad, f"{name} 仍在两帧混合：{bad}"


def _frames_for(p, kind, shift=0.0, step=0.15):
    """返回 (画布数组序列, 每帧 body 尺寸, 每帧 phase)。"""
    import numpy as np
    from PIL import Image

    import pet

    now = pet.now_t()
    dur = A.duration(kind)
    p.start_time = now - 20.0 - shift
    p.motion = {"dx": 240.0, "fig": None, "front": False, "jump": 0.0,
                "bob": 0.0, "bottom": None, "settle": None, "face": 1, "frame": None}
    p.sleeping = False
    p.fetch = p.stroll = p.push = p.belly = p.petting = None
    p.ball_pos = None
    p.look = 0
    p.bark_until = 0.0
    imgs, sizes, phases = [], [], []
    for i in range(0, int(dur / step) + 4):
        t = now + i * step
        ph, alpha, prog = A.phase(now, dur, t)
        p.ambient = {"kind": kind, "t0": now, "dur": dur, "lean": 0.0,
                     "alpha": alpha, "progress": prog}
        body, bx, by = p._body_raw(t)
        sizes.append(body.size)
        phases.append(ph)
        canvas = Image.new("RGBA", (480, 470), (0, 0, 0, 0))
        pet.paste_rgba(canvas, body, (round(bx), round(by)))
        imgs.append(np.asarray(canvas, dtype=np.int16))
    return imgs, sizes, phases


@pytest.mark.parametrize("acc", [None, *OUTFITS])
def test_every_outfit_single_frame_only(acc):
    """四套装扮 + 裸狗 × 5 种表情：任意时刻只有一张完整的狗帧。

    三条断言合起来证明「没有重影」：
      ① body 尺寸永远不是 480×470 整画布（混合版会铺满画布再 blend）；
      ② hold 稳定段内相邻帧差很小（只有单帧内部的轻微形变/呼吸）；
      ③ 整段里的大跳变次数 <= 2（进出各一次），不是「来回闪」。
    """
    import pet

    p = pet.Pet()
    p.accessory = acc or "none"
    assert p._outfit_kind() == acc, "没切到目标装扮，测试就白跑了"

    for kind in A.KINDS:
        # yawn 特意挪进喘气窗口（t≈33.5），确保覆盖装扮张嘴路径
        imgs, sizes, phases = _frames_for(p, kind,
                                          shift=13.5 if kind == "yawn" else 0.0)
        assert (480, 470) not in sizes, \
            f"{acc or '裸狗'}/{kind} 返回了整画布，说明仍在两帧混合"
        import numpy as np
        diffs = [float(np.abs(imgs[i + 1] - imgs[i]).mean())
                 for i in range(len(imgs) - 1)]
        hold_diffs = [d for d, ph in zip(diffs, phases[:-1]) if ph == "hold"]
        assert hold_diffs and max(hold_diffs) < 2.5, \
            f"{acc or '裸狗'}/{kind} 稳定段还在动：{max(hold_diffs):.2f}"
        big = sum(1 for d in diffs if d > 4.0)
        assert big <= 2, \
            f"{acc or '裸狗'}/{kind} 出现 {big} 次大跳变，像来回闪"


def test_no_ghosting_alpha_profile():
    """重影的像素级特征：两张半透明整帧叠加会让「中等 alpha」像素暴增。

    单帧直显时，中等 alpha 只来自素材抗锯齿边缘和旋转，数量稳定；
    cross-fade 中间态会让重叠区域整片变成中间值。
    """
    import numpy as np

    import pet

    for acc in (None, "vest"):
        p = pet.Pet()
        p.accessory = acc or "none"
        imgs, _sizes, _phases = _frames_for(p, "yawn", step=0.1)
        mid_ratios = []
        for arr in imgs:
            a = arr[:, :, 3]
            mid = np.count_nonzero((a > 40) & (a < 210))
            solid = np.count_nonzero(a >= 210)
            mid_ratios.append(mid / max(1, solid))
        # 单帧渲染：中等 alpha 相对实心像素的比例不应该出现成倍膨胀
        assert max(mid_ratios) < min(mid_ratios) * 3.0 + 0.05, \
            f"{acc or '裸狗'} 出现疑似双影的 alpha 膨胀：{max(mid_ratios):.3f}"


def test_pant_window_uses_single_open_frame():
    """装扮喘气窗口内是整帧 open，不是 idle+open 的混合。"""
    import numpy as np

    import pet

    p = pet.Pet()
    p.accessory = "vest"
    now = pet.now_t()
    m = {"dx": 240.0, "fig": None, "front": False, "jump": 0.0, "bob": 0.0,
         "bottom": None, "settle": None, "face": 1, "frame": None}
    p.ball_pos = None
    p.look = 0
    p.bark_until = 0.0
    base = p._dressed("vest", "idle")
    opened = p._dressed("vest", "open")

    # t=33.5 落在 pant 窗口内（c=(33.5+1.3)%18=16.8，窗口 15.6~18）
    p.start_time = now - 33.5
    body, _x, _y = p._sit_body(now, m)
    arr = np.asarray(body.convert("RGBA"), dtype=np.int16)
    # 与 idle / open 各自（缩放对齐后）比颜色距离：混合版会同时像两者，
    # 单帧版应明显更像 open。用平均通道差做粗判。
    def dist(im):
        b = np.asarray(im.convert("RGBA").resize(arr.shape[:2][::-1]),
                       dtype=np.int16)
        return float(np.abs(arr - b).mean())
    assert dist(opened) < dist(base), \
        "喘气窗口不像整帧 open，可能又叠回 idle 了"


def test_barking_bypasses_pant():
    """叫一声时仍是整帧张嘴，不受喘气窗口影响。"""
    import numpy as np

    import pet

    p = pet.Pet()
    p.accessory = "vest"
    now = pet.now_t()
    m = {"dx": 240.0, "fig": None, "front": False, "jump": 0.0, "bob": 0.0,
         "bottom": None, "settle": None, "face": 1, "frame": None}
    p.ball_pos = None
    p.look = 0
    p.bark_until = now + 5.0
    bodies = []
    for elapsed in (20.0, 33.5):
        p.start_time = now - elapsed
        body, _x, _y = p._sit_body(now, m)
        bodies.append(np.asarray(body).copy())
    assert np.array_equal(bodies[0], bodies[1]), "叫一声被喘气改掉了"


def test_clock_ambient_keeps_sitting_body():
    """整点看表不是表情，身体必须保持普通坐姿（怀表由 _draw_clock 单独画）。"""
    import numpy as np

    import pet

    p = pet.Pet()
    now = pet.now_t()
    p.start_time = now - 20.0
    p.motion = {"dx": 240.0, "fig": None, "front": False, "jump": 0.0,
                "bob": 0.0, "bottom": None, "settle": None, "face": 1, "frame": None}
    p.sleeping = False
    p.fetch = p.stroll = p.push = p.belly = p.petting = None
    p.ball_pos = None
    expected = p._sit_body(now, p.motion)
    p.ambient = {"kind": "clock", "t0": now, "dur": 6.0, "lean": 0.0,
                 "alpha": 1.0, "progress": 0.5}
    got = p._body_raw(now)
    assert got[1] == expected[1] and got[2] == expected[2]
    assert np.array_equal(np.asarray(got[0]), np.asarray(expected[0])), \
        "整点看表把坐姿换成了表情帧"


# ---------------------------------------------------------------- v3.1.4 自查回归
# 这些 bug 都是 v3.x 重构**自己引入**的，而且前面 100 项测试全没拦住 ——
# 因为测试都直接构造 p.ambient 调 _body_raw，从没跑过完整的 update() 循环。

def test_update_loop_does_not_restart_ambient():
    """最严重的一条：v3.1 起 should_start() 前少了 `ambient is None` 守卫，
    且 _pick_ambient() 删掉了 next_ambient 赋值。结果每帧重抽并把 t0 重置成
    now，alpha 恒 0、永不 ended —— 表情在实机上**根本没演过**。
    """
    import pet

    p = pet.Pet()
    p.cfg = dict(pet.CFG)
    for key in ("clock_on", "battery_on", "todo_on", "remind_on"):
        p.cfg[key] = False
    p.cfg["ambient_enabled"] = True
    p.win_x = p.win_y = 100
    p._peeker_active = False

    t0 = pet.now_t()
    p.next_ambient = t0 - 1.0        # 已过期，应立刻触发一次
    starts, alphas = [], []
    for i in range(120):             # 12 秒 > 最长动作 9 秒
        now = t0 + i * 0.1
        prev_t0 = p.ambient["t0"] if p.ambient else None
        p.update(now)
        if p.ambient and p.ambient["t0"] != prev_t0:
            starts.append(p.ambient["kind"])
        if p.ambient:
            alphas.append(p.ambient["alpha"])

    assert len(starts) == 1, f"表情被重抽了 {len(starts)} 次（bug 复发）"
    assert max(alphas) == 1.0, "alpha 没升到稳定段"
    assert p.ambient is None, "动作没走完 ended"
    assert p.next_ambient > t0 + 11.9 + A.MIN_GAP * 0.8, \
        "ended 后没有把下一次推到空窗之外"


def test_pick_ambient_pushes_next_ambient():
    """双保险：触发时就把 next_ambient 推走，防止外部清空 ambient 后立刻重来。"""
    import pet

    p = pet.Pet()
    now = pet.now_t()
    p.next_ambient = now - 5.0
    p._pick_ambient(now)
    assert p.next_ambient > now + A.duration(p.ambient["kind"]) + A.MIN_GAP * 0.8


def test_clock_ambient_has_zero_fades():
    """整点看表是占位，不该被套上 1.5/2.0 秒的表情淡入淡出。"""
    src = open("pet.py", encoding="utf-8").read()
    i = src.index('"kind": "clock"')
    segment = src[i:i + 260]        # 字典是折行写的，取整段
    assert '"fade_in": 0.0' in segment and '"fade_out": 0.0' in segment


def test_finish_expr_resizes_once():
    """v3.1.3 曾连续两次 BILINEAR 缩放，累积模糊 + foot 双重缩放误差。"""
    import ast
    import inspect
    import textwrap

    import pet

    tree = ast.parse(textwrap.dedent(inspect.getsource(pet.Pet._finish_expr)))
    n = sum(1 for node in ast.walk(tree)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            and node.func.attr == "resize")
    assert n == 1, f"_finish_expr 里 resize 调用了 {n} 次"


def test_peeker_enter_exit_push_next_ambient():
    """挂件期间 busy 压着节奏，进出时不推后就会在恢复那一帧立刻蹦表情。"""
    import pet

    class Dummy(pet.Pet):
        for _n in ("_enter_peeker", "_exit_peeker"):
            locals()[_n] = getattr(pet.PetWindow, _n)
        # 这里只测节奏，贴边几何换成 no-op，免得依赖 Win32 显示器信息
        _place_peeker = lambda self: None
        move_to = lambda self, x, y: None
        del _n

    p = Dummy()
    p.cfg = dict(pet.CFG)
    p.win_x = p.win_y = 100
    now = pet.now_t()
    p.next_ambient = now - 100.0
    p._saved_pos = None

    p._enter_peeker()
    assert p.ambient is None
    assert p.next_ambient > now, "进入挂件没推后节奏"
    p._exit_peeker()
    assert p.next_ambient > now, "退出挂件没推后节奏"


def test_ambient_toggle_resets_next_ambient():
    """关掉再开启「待机小动作」，不该在开启那一帧立刻来一个表情。"""
    import pet

    class Dummy(pet.Pet):
        _menu_action = pet.PetWindow._menu_action
        for _n in ("_fs_config", "_zorder", "_apply_zorder", "_set_hidden",
                   "_peeker_rect", "_place_peeker", "_enter_peeker",
                   "_exit_peeker", "_peeker_minimized", "_update_peeker_hover",
                   "_compose_peeker", "_set_mode", "_sync_fullscreen",
                   "_auto_pos", "_desktop_rect", "_desktop_edges",
                   "_save_pos", "set_scale", "move_to"):
            locals()[_n] = getattr(pet.PetWindow, _n)
        del _n

    p = Dummy()
    p.cfg = dict(pet.CFG)
    p.win_x = p.win_y = 0
    p.hwnd = 0
    now = pet.now_t()
    p.next_ambient = now - 100.0
    p._menu_action(pet._menu.ID_AMBIENT)      # 开 -> 关
    p._menu_action(pet._menu.ID_AMBIENT)      # 关 -> 开
    assert p.cfg["ambient_enabled"] is True
    assert p.next_ambient > now, "重新开启后没推后节奏"
