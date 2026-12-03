# -*- coding: utf-8 -*-
"""v3：以 v2.2 基线（3336 行 / c7d755d）为对照，卡住 6 个 v3.x 引入的回归。

用户明确要求「不算 bug 的不用管」——本文件只覆盖真正的行为错误，不覆盖
设计取舍（120Hz 采样线程开销、单帧直显的切换点、pet.py 未拆分等）。
"""
from __future__ import annotations

import ast
import inspect
import textwrap

import pet

# v2.2 基线（commit c7d755d，pet.py L107 / L2953-2965）的真实片段，内嵌在此。
# 之前测试用 open(沙盒绝对路径) 读基线快照：本地能过，但推到
# GitHub 后 CI 在 windows-latest 上跑 pytest 必然 FileNotFoundError，连带
# build.yml 的 "Run tests before packaging" 失败、Release 发不出来。
# 内嵌后测试自包含、跨平台，且仍保留基线对照的意义。
V22_LOOP = """\
    def _loop(self):
        while not self.exiting:
            t0 = now_t()
            try:
                now = now_t()
                self.poll_input()
                self.update(now)
                img = self.compose(now)
                self.blit(img)
            except Exception:
                log(traceback.format_exc())
            dt = now_t() - t0
            time.sleep(max(0.0, 1 / 30.0 - dt))
"""
V22_WINDOW_FLAGS = ("WS_EX_TOPMOST_FLAGS = WS_EX_LAYERED | WS_EX_TOOLWINDOW "
                    "| WS_EX_TOPMOST | WS_EX_NOACTIVATE")


# ---------------------------------------------------------------- 源码辅助
def _src(obj) -> str:
    return textwrap.dedent(inspect.getsource(obj))


def _calls_in(tree: ast.AST, name: str) -> list[int]:
    return [n.lineno for n in ast.walk(tree)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
            and n.func.attr == name]


# ---------------------------------------------------------------- BUG 1
def test_click_during_peeker_expansion_uses_normal_interaction():
    """展开的 4 秒里 _peeker_active 仍 True，若不加 minimized 判断，
    点狗身 / 拖动 / 点待办气泡都会掉进「点挂件」分支，交互全失效。
    """
    src = _src(pet.PetWindow._on_message)
    assert "_peeker_active and self._peeker_minimized(now_t())" in src, \
        "点击分支没区分收起态与展开态"

    class D(pet.Pet):
        _peeker_minimized = pet.PetWindow._peeker_minimized

    p = D()
    now = pet.now_t()
    p._peeker_active = True
    p._peeker_expanded_until = now + 4.0
    assert p._peeker_minimized(now) is False, "展开期应判为「非收起」"
    assert p._peeker_minimized(now + 4.1) is True, "计时到点应回到收起态"


# ---------------------------------------------------------------- BUG 2 / 3
def test_loop_renders_peeker_once_and_skips_hidden():
    """v3.1 曾写成 `compose(now)` 丢弃一次再 `_compose_peeker()`，
    挂件每帧做两次完整合成；hidden 档窗口已 SW_HIDE 仍全套合成上传。
    v2.2 基线 _loop 每帧只 compose+blit 一次。
    """
    src = _src(pet.PetWindow._loop)
    tree = ast.parse(src)

    # 整个 _loop 里 compose 只能出现一次（正常分支）
    assert len(_calls_in(tree, "compose")) == 1, \
        "主循环仍在挂件分支里多做一次完整 compose"
    assert len(_calls_in(tree, "_compose_peeker")) == 1
    assert "_hidden_by_fullscreen" in src, "完全隐藏档没有跳过渲染"
    # hidden 分支里不能有 blit
    hidden_seg = src[src.index("if self._hidden_by_fullscreen:"):
                     src.index("elif minimized:")]
    assert "self.blit(" not in hidden_seg


def test_baseline_v22_loop_composes_once():
    """对照证据：v2.2 基线每帧只 compose + blit 各一次，没有挂件/隐藏分支。"""
    assert V22_LOOP.count("self.compose(now)") == 1
    assert V22_LOOP.count("self.blit(img)") == 1
    assert "_compose_peeker" not in V22_LOOP and "_hidden_by_fullscreen" not in V22_LOOP


# ---------------------------------------------------------------- BUG 4
def test_set_scale_does_not_move_expanded_peeker_to_edge():
    """展开状态下窗口在原位显示整只狗，改大小不该被 _place_peeker 塞回侧边。"""
    src = _src(pet.PetWindow.set_scale)
    assert 'not getattr(self, "_peeker_expanded", False)' in src


# ---------------------------------------------------------------- BUG 5
def test_failed_key_read_does_not_commit_half_state():
    """采样线程读某个键抛异常时，原实现 break 后仍提交半截 pressed：
    本轮误判「松开」、下一轮误判「新按下」，凭空多一次爪子按键 + 飘字 + 音效。
    """
    from bichon import input_poll

    class FakeUser32:
        def __init__(self):
            self.n = 0

        def GetAsyncKeyState(self, vk):
            self.n += 1
            if self.n == 2:                      # 第 2 个键读失败
                raise OSError("fake read failure")
            return 0x8000

        def GetCursorPos(self, ptref):
            # _run 传的是 ctypes.byref(pt)，要 cast 回 POINTER 再写
            import ctypes
            from bichon.win32_api import wintypes
            p = ctypes.cast(ptref, ctypes.POINTER(wintypes.POINT)).contents
            p.x, p.y = 111, 222
            return 1

    fake = FakeUser32()
    saved_user32 = input_poll.W.user32
    saved_sleep = input_poll.time.sleep
    input_poll.W.user32 = fake

    class StopLoop(Exception):
        pass

    def stop(*_a):
        raise StopLoop()

    input_poll.time.sleep = stop
    sampler = input_poll.InputSampler([65, 66, 67])
    sampler._pressed = {65, 66, 67}           # 三个键原本都按着
    try:
        try:
            sampler._run()                     # 跑一轮后被 stop 打断
        except StopLoop:
            pass
        # 失败轮不得改 _pressed，也不得产生新按键
        assert sampler._pressed == {65, 66, 67}, "半截状态被提交了"
        assert list(sampler._new_keys) == [], "凭空多出新按键"
        assert sampler._cursor == (111, 222), "光标快照也应照常更新"
    finally:
        input_poll.W.user32 = saved_user32
        input_poll.time.sleep = saved_sleep


# ---------------------------------------------------------------- BUG 6
def test_startup_applies_desktop_zorder():
    """选「沉到桌面层」后重启：_create_window 用的是 _zorder()（只到
    NOTOPMOST），而 _sync_fullscreen 对 ALWAYS/DESKTOP 直接 return，
    启动时不会走 _set_mode → _apply_zorder 的完整两步压底永远不执行。
    """
    src = _src(pet.PetWindow.__init__)
    assert "self._apply_zorder()" in src, "启动时没补层级落位"
    i_dib = src.index("self._create_dib()")
    assert src.index("self._apply_zorder()") > i_dib, \
        "层级落位必须发生在窗口与 DIB 创建之后"

    # 基线里根本没有这套层级逻辑（窗口标志固定写死 TOPMOST）
    baseline = V22_LOOP + "\n" + V22_WINDOW_FLAGS
    assert "_apply_zorder" not in baseline and "_zorder" not in baseline
    assert "WS_EX_TOPMOST" in V22_WINDOW_FLAGS
