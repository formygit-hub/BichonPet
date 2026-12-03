# -*- coding: utf-8 -*-
"""绿幕抠图 → 统一尺寸，供桌宠用。

三步：
1. 按绿色溢出量算一张软 alpha；
2. 从画布四边泛洪出"外部"，剩下的内部区域一律按不透明处理，
   颜色用最近的实体像素补（绿幕污染的地方不会发白/发绿）；
3. 只对轮廓最外一圈保留软 alpha，并去掉绿边。

用法：
    python tools/key_green.py 输入 输出 [--w 268 --h 292 --bottom 284 --scale-by head|height]
输入可以是本地路径或 http(s) 链接。
"""
import argparse
import io
import os
import urllib.request
from collections import deque

import numpy as np
from PIL import Image


def load(src):
    cache = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_cache")
    if src.startswith("http"):
        os.makedirs(cache, exist_ok=True)
        import hashlib
        cp = os.path.join(cache, hashlib.md5(src.encode()).hexdigest() + ".png")
        if not os.path.exists(cp):
            req = urllib.request.Request(src, headers={"User-Agent": "Mozilla/5.0"})
            data = urllib.request.urlopen(req, timeout=90).read()
            with open(cp, "wb") as f:
                f.write(data)
        src = cp
    return Image.open(src).convert("RGBA")


def key_green(im):
    a = np.array(im).astype(np.int16)
    r, g, b = a[:, :, 0], a[:, :, 1], a[:, :, 2]
    spill = g - np.maximum(r, b)                    # 绿色溢出量
    alpha = np.clip((40 - spill) / 40.0, 0.0, 1.0)  # 软 alpha
    alpha[spill <= 0] = 1.0
    h, w = alpha.shape
    solid = alpha > 0.9
    weak = alpha < 0.35                              # 认为是背景的候选

    # 从四边泛洪，标出"外部"
    outside = np.zeros((h, w), bool)
    dq = deque()
    for x in range(w):
        for y in (0, h - 1):
            if weak[y, x] and not outside[y, x]:
                outside[y, x] = True
                dq.append((y, x))
    for y in range(h):
        for x in (0, w - 1):
            if weak[y, x] and not outside[y, x]:
                outside[y, x] = True
                dq.append((y, x))
    while dq:
        y, x = dq.popleft()
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            ny, nx = y + dy, x + dx
            if 0 <= ny < h and 0 <= nx < w and not outside[ny, nx] and weak[ny, nx]:
                outside[ny, nx] = True
                dq.append((ny, nx))

    inner = ~outside & ~solid                        # 轮廓内部但仍半透明：被绿幕污染
    if inner.any():
        # 沿着行把内部空洞用左右两侧的真实颜色插值补上（不取最近的描边色，
        # 否则帽子/衣服上会出现一块块灰斑），找不到同行锚点再按列找。
        rgb = a[:, :, :3].astype(np.float32)
        src_rgb = rgb.copy()
        lum = src_rgb.mean(axis=2)
        anchor = solid & (lum > 55)                  # 太黑的是描边，不当锚点

        def fill_run(mask_rows):
            for y in range(h):
                xs = np.where(mask_rows[y])[0]
                if not len(xs):
                    continue
                axs = np.where(anchor[y])[0]
                if not len(axs):
                    continue
                for x in xs:
                    left = axs[axs < x]
                    right = axs[axs > x]
                    if len(left) and len(right):
                        p, q = left[-1], right[0]
                        t = (x - p) / max(1, (q - p))
                        rgb[y, x] = src_rgb[y, p] * (1 - t) + src_rgb[y, q] * t
                    elif len(left):
                        rgb[y, x] = src_rgb[y, left[-1]]
                    else:
                        rgb[y, x] = src_rgb[y, right[0]]

        fill_run(inner)
        rest = inner & (np.abs(rgb - src_rgb).sum(axis=2) < 1)   # 没补到的，按列再补一遍
        if rest.any():
            for x in range(w):
                ys = np.where(rest[:, x])[0]
                if not len(ys):
                    continue
                ays = np.where(anchor[:, x])[0]
                if not len(ays):
                    continue
                for y in ys:
                    up = ays[ays < y]
                    dn = ays[ays > y]
                    if len(up) and len(dn):
                        p, q = up[-1], dn[0]
                        t = (y - p) / max(1, (q - p))
                        rgb[y, x] = src_rgb[p, x] * (1 - t) + src_rgb[q, x] * t
                    else:
                        rgb[y, x] = src_rgb[(up[-1] if len(up) else dn[0]), x]
        a[:, :, :3] = np.clip(rgb, 0, 255).astype(np.int16)
        alpha[inner] = 1.0

    # 边缘去绿：把绿色分量压到 r、b 的较小者附近
    edge = (~outside) & (~solid)
    if edge.any():
        gg = a[:, :, 1]
        lim = np.minimum(a[:, :, 0], a[:, :, 2])
        gg = np.where(edge, np.minimum(gg, lim + 6), gg)
        a[:, :, 1] = gg

    a[:, :, 3] = np.round(alpha * 255).astype(np.int16)
    out = Image.fromarray(a.astype(np.uint8))
    bb = out.getchannel("A").getbbox()
    return out.crop(bb)


def head_width(im):
    al = np.array(im)[:, :, 3]
    bb = im.getbbox()
    rows = []
    y0, y1 = bb[1], bb[1] + int((bb[3] - bb[1]) * 0.55)
    for y in range(y0, y1):
        xs = np.where(al[y] > 40)[0]
        if len(xs):
            rows.append(xs[-1] - xs[0] + 1)
    return max(rows) if rows else 1


def fit(im, w, h, bottom, base=None, mode="height"):
    """缩放后贴到 w×h 画布，内容底边落在 bottom；base 给了就按基准帧的尺度对齐。"""
    src = im
    if base is not None:
        if mode == "head":
            target = head_width(base)
            k = target / max(1, head_width(src))
        else:
            target = base.getbbox()[3] - base.getbbox()[1]
            k = target / max(1, src.getbbox()[3] - src.getbbox()[1])
        src = src.resize((max(1, round(src.width * k)), max(1, round(src.height * k))),
                         Image.LANCZOS)
    canvas = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    x = (w - src.width) // 2
    y = bottom - src.height
    canvas.alpha_composite(src, (max(0, x), max(0, y)))
    return canvas


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--w", type=int, default=268)
    ap.add_argument("--h", type=int, default=292)
    ap.add_argument("--bottom", type=int, default=284)
    ap.add_argument("--base", default="")
    ap.add_argument("--mode", default="head", choices=["head", "height"])
    ap.add_argument("--no-fit", action="store_true")
    args = ap.parse_args()

    im = key_green(load(args.src))
    if args.no_fit:
        out = im
    else:
        base = load(args.base) if args.base else None
        out = fit(im, args.w, args.h, args.bottom, base, args.mode)
    os.makedirs(os.path.dirname(os.path.abspath(args.dst)), exist_ok=True)
    out.save(args.dst)
    print("%s  %dx%d" % (args.dst, out.width, out.height))


if __name__ == "__main__":
    main()
