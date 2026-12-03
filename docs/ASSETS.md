# 素材规范与加工脚本

## 目录

* `assets/` —— 133 张 RGBA 透明 PNG，运行时只读。
* `sounds/` —— `bark.wav`、`key.wav`。
* `tools/` —— 一次性抠图 / 对齐脚本，**不属于运行时依赖**。
* `tools/_cache/` —— 抠图中间图，已在 `.gitignore` 中排除，不进仓库、不进
  Release。历史版本曾误提交 6 张共 13.46 MB，现已清理。

## 帧的命名与画布

| 组 | 命名 | 画布 / 对齐要求 |
|---|---|---|
| 基础姿态 | `dog_idle` / `dog_look_left` / `dog_bark` / `dog_sleep` / `dog_walk` | 载入时按 alpha 裁边，脚底对齐 `FLOOR_Y` |
| 小跑循环 | `run_0..5.png` | 272×240，`crop=False`，6 帧同画布、脚底一致 |
| 低身冲刺 | `chase_0..3.png` | 400×240，4 帧同画布 |
| 起身转身 | `turn_0/1.png` | 400×300，地面 y=262 |
| 讨要 / 前扑 / 叼球 / 推窗 | `beg_0/1`、`pounce_0`、`hold_0`、`push_0` | 按基准帧底边对齐 |
| 装扮整套帧 | `<hat|scarf|vest|collar>_<动作>.png` | 与对应基准帧同画布、同脚底；尺寸归一误差 ≤0.5% |
| 转头帧 | `hat_look_l/_r`、`*_look_l` | 帽子左右各一张（帽尖不对称不能镜像），其余镜像左转帧 |
| 道具 | `board.png`、`bubble.png`、`ico_tomato.png`、`ico_glass.png`、`paw.png`、`ball.png` | 带 alpha；`ball.png` 直径 50px |

命名规则见 `pet.py` 的 `OUTFIT_ACTS` / `OUTFIT_SEQS`：动作组缺一张时整组
回落到基准帧，避免「这套少几帧」。想加新装扮，先确认 `OUTFIT_ACTS` 列表
覆盖所有动作，再按同一画布批量出图。

## 抠图流程

1. 生成或修改绿幕图：纯绿背景，四周留 18px 边。
2. `python tools/key_green.py` —— 软 alpha、泛洪定外部、内部补不透明、
   行列插值补边缘颜色。
3. `python tools/key_one.py` —— 按基准帧抠单张，对齐画布、底边与头高。
4. `python tools/key_plate.py` —— 给高于基准帧的图用，按底面宽度缩放，
   画布只向上扩（修过「帽尖被裁切」）。
5. `python tools/fix_alpha.py` —— 给已有 PNG 补轮廓内部不透明。
6. 与旧帧并排比对后再放进 `assets/`，并用 `python pet.py --demo5`
   穿装扮把跑 / 扔球 / 翻肚 / 叫 / 推窗 / 睡觉全演一遍。

## 常见坑（都是踩过的）

* 帽尖超出画布会被裁 → 用 `key_plate.py` 向上扩画布，不要整体缩放。
* 装扮帧比基准帧大 0.5% 以上 → 动作切换时会「弹一下」，按内容高度归一。
* 白狗在浅色壁纸上轮廓淡 → 设置里打开「浅色壁纸描边」，由
  `render.add_outline()` 在加载时加一圈柔和外描边（默认关，不改变默认观感）。
* 转头帧用镜像会歪（帽子不对称）→ 帽子必须左右各画一张。
