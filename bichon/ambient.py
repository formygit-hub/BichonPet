# -*- coding: utf-8 -*-
"""待机小动作（哈欠 / 犯困 / 舔嘴 / 蹭 / 盯着）的节奏与淡入淡出。

原版问题：表情帧是**瞬间替换、瞬间恢复**，一次动作内部还夹着硬切
（yawn 在 0.95s 从哈欠帧切到伸懒腰、stare 在 1.2~1.8s 插一张舔嘴帧），
加上 lick 只有 1.0 秒，30fps 下人眼看到的就是「时不时闪一下」。

这里把生命周期显式化为 enter / hold / exit / ended 四段，动作内部只允许
连续形变，不允许换帧。

v3.1.3 **去掉了两帧交叉淡化**：v3.1/v3.1.1 曾把表情帧与坐姿帧按 alpha
混合，但两张整帧图的姿态、尺寸、位置都不同，中间态必然同时看见两只半透明
狗（重影）。现在 alpha 只驱动当前这一张帧的轻微缩放/下沉（见 morph()），
画布上任何时刻只有一只完整的狗。切换点是一次单帧内容替换，但被 6~9 秒
的稳定段和 1.5~2.7 分钟的间隔隔开，不会再读成"来回闪"。

v3.1.1 的节奏校准（用户实机反馈："触发别太频繁、持续时间长一些、
切换别太快"）：三个旋钮一起拧，目标是让表情从「冒一下就走的插入事件」
变成「它这个状态待了一阵」。判定标准是 **hold 段必须足够长**——
只有稳定停留超过约 2 秒，大脑才会把它归类为当前状态而不是一次打断；
光靠拉长间隔或把淡入淡出做顺，A→B→A 的来回感依然在。

本模块全是纯函数，可脱离 Win32 单测。
"""
from __future__ import annotations

import math
import random

# ① 持续时间长一些：整段 6~9 秒（原版 1.0~3.2 秒，v3.1 2.2~3.8 秒）。
#    扣掉慢进慢出后，完全稳定的 hold 段仍有 2.5~5.5 秒，人才读得成"状态"。
DURATIONS: dict[str, float] = {
    "yawn": 7.0,
    "sleepy": 8.5,
    "lick": 6.0,
    "nuzzle": 7.5,
    "stare": 9.0,
}
# ② 切换别太快：淡入 1.5 秒、淡出 2.0 秒（原版 0 秒，v3.1 0.45/0.60）。
#    淡出比淡入更慢，回主线那一下尤其不能"啪"地收掉。
FADE_IN = 1.5
FADE_OUT = 2.0
# ③ 触发别太频繁：从上次**结束**算起的空窗 75~150 秒
#    （原版 16~34 秒，v3.1 28~55 秒）。加上动作本身，约 1.5~2.7 分钟一次。
MIN_GAP = 75.0
MAX_GAP = 150.0

KINDS = tuple(DURATIONS)


def ease(p: float) -> float:
    """缓入缓出，和 pet.py 的 ease_io 一致。"""
    p = max(0.0, min(1.0, float(p)))
    return p * p * (3.0 - 2.0 * p)


def duration(kind: str) -> float:
    return DURATIONS.get(kind, DURATIONS["lick"])


def hold_seconds(kind: str,
                 fade_in: float = FADE_IN,
                 fade_out: float = FADE_OUT) -> float:
    """完全稳定（alpha=1）的停留时长。这是"不闪"的关键指标，单测会卡下限。"""
    dur = duration(kind)
    total = float(fade_in) + float(fade_out)
    if total > dur:
        k = dur / total
        fade_in *= k
        fade_out *= k
    return max(0.0, dur - fade_in - fade_out)


def phase(t0: float, dur: float, now: float,
          fade_in: float = FADE_IN,
          fade_out: float = FADE_OUT) -> tuple[str, float, float]:
    """返回 (阶段, 混合 alpha, 动作内部进度 0..1)。

    alpha 从 0 平滑升到 1，保持，再平滑落回 0；调用方用它把表情帧
    叠在坐姿帧上，于是进出都不再是突变。
    """
    dur = max(0.1, float(dur))
    fade_in = max(0.0, float(fade_in))
    fade_out = max(0.0, float(fade_out))
    # 极短的 dur（只出现在单测里）不能让淡入淡出互相重叠，按比例一起收缩
    total = fade_in + fade_out
    if total > dur:
        k = dur / total
        fade_in *= k
        fade_out *= k
    t = float(now) - float(t0)
    if t < 0.0:
        return "before", 0.0, 0.0
    if t < fade_in:
        return "enter", ease(t / fade_in) if fade_in else 1.0, min(1.0, t / dur)
    if t < dur - fade_out:
        return "hold", 1.0, min(1.0, t / dur)
    if t < dur:
        span = dur - (dur - fade_out)
        return "exit", 1.0 - ease((t - (dur - fade_out)) / span) if span else 0.0, \
            min(1.0, t / dur)
    return "ended", 0.0, 1.0


def build_pool(part: str, hunger: float, mood: float, energy: float) -> list[str]:
    """按时段与状态组候选池；重复项代表权重。与原版分布一致。"""
    pool: list[str] = []
    if part == "morning":
        pool += ["yawn", "yawn", "lick"]
    elif part == "night":
        pool += ["sleepy", "sleepy", "yawn"]
    elif part == "noon":
        pool += ["sleepy", "lick"]
    else:
        pool += ["lick", "lick"]
    if hunger > 0.62:
        pool += ["stare", "stare", "lick"]
    if mood > 0.72 and energy > 0.4:
        pool += ["nuzzle"]
    if energy < 0.35:
        pool += ["sleepy", "sleepy"]
    return pool or ["lick"]


def pick_kind(pool: list[str], last_kind: str | None,
              rng: random.Random | None = None) -> str:
    """抽一个动作；**排除上一次的 kind**，避免连续两次同一个表情加重重复闪烁感。"""
    if not pool:
        return "lick"
    if last_kind and len(pool) > 1:
        reduced = [k for k in pool if k != last_kind]
        if reduced:
            pool = reduced
    return (rng or random).choice(pool)


def next_gap(rng: random.Random | None = None) -> float:
    return (rng or random).uniform(MIN_GAP, MAX_GAP)


def should_start(now: float, next_at: float, enabled: bool,
                 busy: bool, sleeping: bool) -> bool:
    """是否该起一个新动作。集中在一处，便于回归测试。"""
    return bool(enabled and not busy and not sleeping and now >= next_at)


# --- 装扮专属：坐姿的周期性"喘气张嘴" ---
# 原版 _pant_blip 是 6.4 秒一次、0.4 秒硬切到 open 帧再硬切回来，
# 只有**穿装扮**时才生效（裸狗分支不看它）。用户在装扮下看到的
# 「突然笑一下又马上切回盯着鼠标」，主要就是这一下，而不是 ambient 表情。
PANT_PERIOD = 18.0      # 每 18 秒一次（原 6.4 秒）
PANT_DURATION = 2.4     # 一次持续 2.4 秒（原 0.4 秒）
PANT_FADE = 0.8         # 淡入淡出各 0.8 秒，中间稳 0.8 秒


def pant_alpha(t: float) -> float:
    """装扮坐姿的张嘴窗口 0..1，18 秒一次、2.4 秒、淡入淡出各 0.8 秒。

    v3.1.3：不再用它把 open 帧混合到 idle 帧上（那会叠出"两个嘴"的重影）。
    调用方改为**整帧显示 open**，只用这个连续值驱动那一张帧的轻微缩放/下沉。
    纯函数，可单测。
    """
    c = (float(t) + 1.3) % PANT_PERIOD
    start = PANT_PERIOD - PANT_DURATION
    if c < start:
        return 0.0
    p = (c - start) / PANT_DURATION
    fade = min(0.45, PANT_FADE / PANT_DURATION)
    if p < fade:
        return ease(p / fade) if fade else 1.0
    if p > 1.0 - fade:
        return ease((1.0 - p) / fade) if fade else 1.0
    return 1.0


def morph(alpha: float) -> tuple[float, float]:
    """单帧内的进出缓动：返回 (缩放系数, 下沉像素)。

    v3.1.3 起**不再做两帧之间的透明度交叉混合**。表情帧与坐姿帧是两张
    姿态/尺寸/位置都不同的整帧图，按 alpha 叠加时中间态必然同时看见两只
    半透明狗 —— 这就是用户说的"重影"，是 cross-fade 的固有属性，换
    Image.blend 或 alpha_composite 都消不掉。

    现在 alpha 只作用于**当前这一张帧**：进出时略微缩小并下沉，稳定段回到
    原尺寸。画布上永远只有一只完整的狗，不可能出现双影；缓动感由形变承担。
    """
    a = max(0.0, min(1.0, float(alpha)))
    return 0.975 + 0.025 * a, 2.0 * (1.0 - a)


def stretch(progress: float, amount: float = 0.06) -> tuple[float, float]:
    """哈欠/伸懒腰的连续形变系数 (宽, 高)，整段一次起伏，不再分段换帧。

    sin(pi*p) 在 0 和 1 处都为 0，保证首尾与坐姿严丝合缝。
    """
    p = max(0.0, min(1.0, float(progress)))
    k = math.sin(math.pi * p)
    return 1.0 - 0.02 * k, 1.0 + amount * k
