# -*- coding: utf-8 -*-
"""无窗口逻辑自测：摸头灵敏度、装扮切换、牌子/气泡、各工具状态。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pet as P

OK, FAIL = [], []


def check(name, cond):
    (OK if cond else FAIL).append(name)
    print(("  ok   " if cond else "  FAIL ") + name)


def fresh():
    p = P.Pet()
    p.win_x = p.win_y = 0
    p.scale = 1.0
    p.start_time = P.now_t() - 5
    p.kb_alpha = 1.0
    p.cursor = (240, 190)
    return p


def pump(p, t0, secs, cursor_fn, step=0.033):
    n = int(secs / step)
    for i in range(n):
        p.cursor = cursor_fn(i * step)
        p.update(t0 + i * step)
    return t0 + n * step


# 1) 鼠标停在头上不动：不起手、不冒心
p = fresh()
t = P.now_t()
pump(p, t, 2.0, lambda s: (240, 190))
check("停着不动不触发摸头", p.petting is None and not p.hearts)

# 2) 先停在头上 0.4s，再慢慢蹭：这才该起手
p = fresh()
t = P.now_t()


def stroke(s):
    # 在头上来回蹭，每秒约 200px
    return (240 + 40 * __import__("math").sin(s * 5.0), 195)


t = pump(p, t, 0.40, lambda s: (240, 190))      # 先停稳
check("只停着还没动：不算摸头", p.petting is None)
pump(p, t, 1.1, stroke)
check("停稳后再蹭，摸头起手", p.petting is not None)
check("蹭的时候冒爱心", len(p.hearts) > 0)

# 2b) 一上来就快速划过（没有停留）：不触发
p = fresh()
t = P.now_t()
pump(p, t, 0.60, lambda s: (60 + 1200 * s, 190), step=0.016)
check("没先停留就快速划过，不触发", p.petting is None)

# 3) 手停住：0.5s 内收手
p = fresh()
t = P.now_t()
t = pump(p, t, 0.40, lambda s: (240, 190))
t = pump(p, t, 1.1, stroke)
t = pump(p, t, 0.8, lambda s: (240, 190))
check("停手就收", p.petting is None)
check("收手后有一段时间不计惊吓", p._pet_calm_until > P.now_t())

# 3b) 惊吓已整段移除：手怎么快划都不再"吓一跳"
p = fresh()
t = P.now_t()
pump(p, t, 0.40, lambda s: (240, 190))
t = pump(p, t, 1.1, stroke)


def away(s):
    return (240 + 2600 * s, 195)


pump(p, t, 0.25, away, step=0.033)
check("快速划走不惊吓（惊吓功能已移除）", p.startle is None)

# 4) 手快速路过（不停留）：不该触发摸头
p = fresh()
t = P.now_t()


def pass_by(s):
    return (240 - 180 + 1800 * s, 190)


pump(p, t, 0.20, pass_by, step=0.016)
check("快速划过不触发摸头", p.petting is None)

# 4b) 摸头灵敏度：停 0.15s 之后轻轻蹭几下就该起手
p = fresh()
t = P.now_t()
t = pump(p, t, 0.15, lambda s: (240, 190))
xx = 0.0
while p.petting is None and xx < 1.2:
    xx += 0.02
    p.cursor = (240 + (6 if int(xx * 50) % 2 else -6), 195)
    p.update(t + xx)
check("停 0.15s 后小步蹭就能摸上", p.petting is not None)

# 4c) 叫一声不会再被别的表情盖住 / 不会换尺寸
p = fresh()
p.accessory = "none"
now = P.now_t()
p.ambient = {"kind": "yawn", "t0": now, "dur": 1.5, "lean": 0.0}
p.bark_until = now + 0.7
p.update(now)
img, bx, by = p._body_frame(now)
check("叫一声盖过哈欠，用张嘴帧", img is p.sprites["bark"])
check("叫一声尺寸和坐姿一致（±3px）",
      abs(img.width - p.sprites["idle"].width) <= 3 and
      abs(img.height - p.sprites["idle"].height) <= 3)

# 4d) 菜单里的"摸摸头"能直接触发
p = fresh()
p.do_pet_manual()
check("菜单“摸摸头”直接起手", p.petting is not None and p.petting.get("manual"))

# 5) 停稳后蹭够一段算一次摸头
p = fresh()
p.pet_count = 0
p.unlocked = []
t = P.now_t()
start = t
xx = 0.0
for i in range(12):                              # 先停稳 0.4s
    p.cursor = (240, 190)
    p.update(t + i * 0.033)
xx = 0.40
while p.pet_count < 1 and xx < 6.0:
    xx += 0.033
    p.cursor = (240 + 60 * __import__("math").sin(xx * 6), 195)
    p.update(t + xx)
check("蹭够 ~420px 计一次摸头", p.pet_count == 1)

# 6) 装扮：切换即时生效，坐下时的帧就是整套形象图
p = fresh()
for name in ("hat", "scarf", "vest", "collar"):
    p.accessory = name
    check(f"装扮 {name} 有完整帧", p._outfit_kind() == name and
          all(p._dressed(name, r) is not None for r in ("idle", "open", "pet", "sleepy")))
p.accessory = "none"
check("不戴", p._outfit_kind() is None)

# 6b) 每套装扮都配齐 18 张动作帧
ACTS = ("run_0", "run_1", "run_2", "run_3",
        "chase_0", "chase_1", "chase_2", "chase_3",
        "turn_0", "turn_1", "beg", "beg_1",
        "hold", "pounce", "sleep", "startle", "belly", "push")
for name in ("hat", "scarf", "vest", "collar"):
    p.accessory = name
    miss = [a for a in ACTS if p._act(a) is None]
    check(f"装扮 {name} 动作帧齐全（缺 {len(miss)}）", not miss)
    check(f"装扮 {name} 有跑动 4 帧", p._act_run() is not None and len(p._act_run()) == 4)
    check(f"装扮 {name} 有翻面跑动", p._act_run(-1) is not None)
    # 丢球链路每一步的帧数都要和没穿装扮时一样
    for grp, base_n in (("chase", 4), ("turn", 2), ("beg", 2)):
        seq = p._act_seq(grp)
        check(f"装扮 {name} {grp} 帧数 = 没装扮（{len(seq or [])}/{base_n}）",
              seq is not None and len(seq) == base_n)
p.accessory = "none"
check("不穿时动作帧为空", p._act("sleep") is None and p._act_run() is None)
check("不穿时不抢动作帧", p._act_seq("chase") is None)

# 7) 摸头时穿的是装扮自己的帧
p = fresh()
p.accessory = "vest"
now = P.now_t()
# 让 wob=sin((now-t0)*7)*1.8 正好落在 0，返回的就是原帧（不被旋转裁边）
p.petting = {"t0": now - __import__("math").pi / 7.0, "last": now, "move": 100.0}
img, bx, by = p._body_frame(now)
check("摸头用装扮闭眼帧", img is p._dressed("vest", "pet"))

# 8) 穿着装扮做各种动作，用的都是装扮自己的帧
p = fresh()
p.accessory = "hat"
p.sleeping = True
now = P.now_t()
img, _, _ = p._body_frame(now)
check("趴睡用装扮的睡姿帧", img is p._act("sleep"))

p = fresh()
p.accessory = "scarf"
now = P.now_t()
p.motion["fig"] = "run"
p.phase["run"] = 1.0
img, _, _ = p._body_frame(now)
check("跑动用装扮的跑动帧", img is p._act("run_1"))

p = fresh()
p.accessory = "vest"
now = P.now_t()
p.motion["fig"] = "pounce"
p.motion["frame"] = 0
img, _, _ = p._body_frame(now)
check("前扑用装扮的前扑帧", img is p._act("pounce"))

p = fresh()
p.accessory = "collar"
now = P.now_t()
p.ball_pos = {"x": 240.0, "y": 380.0, "hold": True, "bob": 0.0}
img, _, _ = p._body_frame(now)
check("叼球用装扮的叼球帧", img is p._act("hold"))
p.ball_pos = None

p = fresh()
p.accessory = "hat"
now = P.now_t()
p.motion["fig"] = "turn"
p.motion["frame"] = 0
p.motion["bottom"] = p.ground
img, _, by = p._body_frame(now)
check("转身正面格走坐姿出口（不再是另一张图）", img.size == p._sit_frame()[0].size)
check("转身正面格贴地线和坐姿一致", abs((by + P.alpha_bottom(img)) - p.ground) <= 1.0)

# 8b) 跑圈收尾：最后一格必须就是坐姿（尺寸、脚线、左右都对得上）
for acc in ("none", "hat", "collar"):
    p = fresh()
    p.accessory = acc
    T = P.now_t() - 20.0
    p.start_time = T - 100.0             # 跳过"从左边跑进来"那段，才测得到收尾
    p.stroll = {"t0": T}
    last = None
    for i in range(1200):
        now = T + 6.40 + i * 0.001            # 扫过收尾那一段（含结束那一帧）
        p.motion, p.ball_pos = p._motion(now)
        im, bx, by = p._body_raw(now)
        last = (im.size, bx, by + P.alpha_bottom(im))
        if not p.stroll:
            break
    p.motion = {"dx": P.DOG_CENTER, "fig": None, "face": 1, "jump": 0.0, "bob": 0.0}
    p.ball_pos = None
    im, bx, by = p._body_raw(T + 7.2)
    idle = (im.size, bx, by + P.alpha_bottom(im))
    check(f"跑圈收尾最后一格 = 坐姿（{acc}）",
          last is not None and last[0] == idle[0]
          and abs(last[2] - idle[2]) <= 1.5 and abs(last[1] - idle[1]) <= 1.5)

# 9) 牌子 / 气泡能画出来（不抛异常、尺寸合理）
p = fresh()
canvas = P.Image.new("RGBA", (P.BASE_W, P.BASE_H), (0, 0, 0, 0))
p.tomato = {"end": now + 900, "total": 1500}
p._draw_effects(canvas, now)
check("番茄钟木牌画得出来", canvas.getchannel("A").getbbox() is not None)

canvas = P.Image.new("RGBA", (P.BASE_W, P.BASE_H), (0, 0, 0, 0))
p.tomato = None
p.bubble = {"text": "把 README 补完再说", "until": now + 8, "kind": "todo"}
p._draw_effects(canvas, now)
check("待办气泡画得出来", canvas.getchannel("A").getbbox() is not None)

# 10) 番茄钟到点
p = fresh()
_pomo_keep = p.cfg.get("pomodoro_minutes", 25)
p.do_pomodoro(1)
p.tomato["end"] = P.now_t() - 0.1
p.update(P.now_t())
check("番茄钟到点收尾", p.tomato is None and p.bubble is not None)
p.cfg["pomodoro_minutes"] = _pomo_keep      # 自检别把用户选的分钟数写坏
P.save_config(p.cfg)

# 10b) 番茄钟：菜单文字 / 关掉 / 首帧显示 / 完成态不误开
p = fresh()
p.cfg["pomodoro_minutes"] = 45
check("菜单按上次选的分钟数写", p._pomo_label() == "番茄钟：开 45 分钟")

p.do_pomodoro(45)
check("开 45 分钟就真跑 45 分钟", abs(p.tomato["total"] - 2700) < 1)
# 用番茄钟自己记录的 start，而不是再调一次 now_t()（中间夹着 save_config
# 落盘 IO，两次墙钟采样可能跨过 1~2 秒）。另外 end-start 是浮点减法，
# 结果可能是 2700.0000000000005，用 ceil 会变成 2701 —— 这里要的是
# "内部计时首帧是整分钟"，用 round 才对。
_left0 = int(round(p.tomato["end"] - p.tomato["start"]))
check("倒计时首帧是整分钟（45:00）", _left0 == 2700)
check("开着时菜单变“关”并报剩余", p._pomo_label().startswith("番茄钟：关（还剩 44:5") or p._pomo_label().startswith("番茄钟：关（还剩 45:0"))
p.toggle_pomodoro()
check("再点一次就关掉", p.tomato is None and p.tomato_done_until == 0.0)
check("关掉会冒一句提示", p.bubble is not None and "关" in p.bubble["text"])
check("关掉后菜单回到“开 45 分钟”", p._pomo_label() == "番茄钟：开 45 分钟")

p.tomato_done_until = P.now_t() + 8
p.toggle_pomodoro()
check("“刚完成”时点一下只收起牌子、不重开", p.tomato is None and p.tomato_done_until == 0.0)
p.cfg["pomodoro_minutes"] = _pomo_keep
P.save_config(p.cfg)

# 11) 待办：读 / 打勾回写 / 演完再翻下一条（用临时文件，不碰真 todo.txt）
import tempfile
_tf = os.path.join(tempfile.gettempdir(), "_pet_todo_selftest.txt")
with open(_tf, "w", encoding="utf-8") as f:
    f.write("# 我的待办\n- [ ] 买牛奶\n- [ ] 把 README 补完\n* 给花浇水\n- [x] 早就干完的\n")

p = fresh()
p.cfg["todo_file"] = _tf
p.cfg["todo_index"] = 0
p._load_todo()
check("待办只读出未完成的 3 条", p.todo_items == ["买牛奶", "把 README 补完", "给花浇水"])

p.cfg["todo_on"] = True
p.bubble = {"text": p._next_todo(), "until": P.now_t() + 9, "kind": "todo"}
p.next_todo_pop = P.now_t() + 9.5
p._advance_todo()
with open(_tf, "r", encoding="utf-8") as f:
    _txt = f.read()
_lines = [ln for ln in _txt.splitlines() if ln.strip()]
check("办完的那条写回成 [x] 并挪到末尾",
      _lines[-2:] == ["- [x] 买牛奶", "- [x] 早就干完的"])
check("注释和勾完的行都还在", "# 我的待办" in _txt and "- [x] 早就干完的" in _txt)
check("点完先演“办完啦”不立刻换条", p.bubble["text"] == "办完啦" and p._todo_pending > 0)
p.update(p._todo_pending + 0.05)
check("1.1 秒后翻到下一条", p.bubble is not None and p.bubble["text"] == "把 README 补完")
os.remove(_tf)

# 12) 多屏取屏幕工作区（非 Windows 上 Win32 走空桩，没有真实显示器可测）
if P._win32.IS_WINDOWS:
    r = P.PetWindow._desktop_rect(None)
    check("多屏工作区能取到", bool(r) and r[2] - r[0] > 100)
else:
    print("  skip 多屏工作区能取到（非 Windows 平台无真实显示器）")

# 13) 装扮跟随鼠标转头
_M = {"dx": P.DOG_CENTER, "fig": None, "face": 1, "jump": 0.0, "bob": 0.0}
for acc in ("hat", "scarf", "vest", "collar"):
    p = fresh()
    p.accessory = acc
    p.ball_pos = None
    p.bark_until = 0.0
    tt = p.start_time + 2.0                      # 避开"喘一下"那个时间窗
    p.look = 0
    front, _, _ = p._sit_body(tt, _M)
    p.look = -2
    left, lx, _ = p._sit_body(tt, _M)
    p.look = 2
    right, rx, _ = p._sit_body(tt, _M)
    check(f"装扮 {acc} 头跟着鼠标往左转", left is p.outfit_look[acc]["l"])
    check(f"装扮 {acc} 头跟着鼠标往右转", right is p.outfit_look[acc]["r"])
    check(f"装扮 {acc} 转头和正脸不是同一张", front is not left and front is not right)
    check(f"装扮 {acc} 转头时整张脸真的偏了",
          left.getchannel("A").getbbox()[0] != front.getchannel("A").getbbox()[0])

# 14) 叫一声使用张嘴帧，四套均有该帧
for acc in ("hat", "scarf", "vest", "collar"):
    p = fresh()
    p.accessory = acc
    p.ball_pos = None
    tt = p.start_time + 2.0
    p.bark_until = tt + 5
    im, _, _ = p._sit_body(tt, _M)
    check(f"装扮 {acc} 汪一声用的是张嘴帧", im is p.outfits[acc]["open"])
_p = P.Pet()
_bb = lambda im: im.getchannel("A").getbbox()
check("项圈张嘴帧 != 坐姿帧（嘴上真张开了）",
      _p.outfits["collar"]["open"] is not _p.outfits["collar"]["idle"]
      and _bb(_p.outfits["collar"]["open"]) != _bb(_p.outfits["collar"]["idle"]))

# 15) 转身"正面"那一格不能被自己的画布裁掉帽尖
for acc in ("hat", "scarf", "vest", "collar"):
    bb = _p.outfit_act[acc]["turn_0"].getbbox()
    check(f"装扮 {acc} 转身正面格没被裁顶", bb[1] > 0)

# 16) 四套统一：动作帧一样齐、坐姿角色一致、都有左右转头
_ACC4 = ("hat", "scarf", "vest", "collar")
_keys = [set(_p.outfit_act[a]) for a in _ACC4]
check("四套装扮的动作帧一样齐", all(k == _keys[0] for k in _keys))
check("四套装扮的坐姿角色一致（坐/张嘴/闭眼/困）",
      all(set(_p.outfits[a]) == set(_p.outfits["hat"]) for a in _ACC4))
check("四套都有左转和右转两张",
      all(set(_p.outfit_look.get(a, {})) == {"l", "r"} for a in _ACC4))
for acc in ("scarf", "vest", "collar"):          # 没帽子的三套，尺寸需与不穿时一致
    worst = 0.0
    for k, im in _p.outfit_act[acc].items():
        ref = _p._act_ref(k)
        if ref is None or k.startswith("turn"):
            continue
        b1, b2 = P.alpha_box(im), P.alpha_box(ref)
        worst = max(worst, abs((b1[3] - b1[1]) / float(b2[3] - b2[1]) - 1))
    check(f"装扮 {acc} 动作帧大小和没穿时一致（最大差 {worst * 100:.1f}%）", worst <= 0.025)

# 17) 戴帽子讨要两格：脚都得踩在同一条地上（矮格不能悬空）
p = fresh()
p.accessory = "hat"
_T0 = p.start_time - 100
p.fetch = {"t0": _T0}
p.stroll = None
p.belly = None
p.push = None
p.petting = None
p.ambient = None
_bottoms = []
for dt in (1.42, 1.62):
    _now = _T0 + dt
    m, ball = p._motion(_now)
    p.motion = m
    p.ball_pos = ball
    body, bx, by = p._body_raw(_now)
    _bottoms.append(by + P.alpha_bottom(body))
check("戴帽子讨要两格脚底一样高",
      len(_bottoms) == 2 and abs(_bottoms[0] - _bottoms[1]) <= 2.5)

print("\n%d ok, %d fail" % (len(OK), len(FAIL)))
sys.exit(1 if FAIL else 0)
