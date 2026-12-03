# -*- coding: utf-8 -*-
"""把 image_edit 出的绿底大图抠回桌宠用的帧：按基准帧对齐"视觉大小 / 脚底 / 左右居中"。

与 key_one.py 的区别：
  * 缩放依据不是"整帧高度"（戴帽子的帧天生高一截，按高度缩会把狗缩水），
    而是取底部 25% 那一带的宽度，头部转动和帽高都不影响这一带。
  * 画布可以向上扩高，绝不把帽子顶裁掉。

用法：
  python tools/key_plate.py <原图URL或路径> <输出.png> <基准帧.png> [--band 0.72]
      [--pad-top 6] [--no-scale]
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import numpy as np
from PIL import Image

import key_green


def band_width(im, lo=0.72):
    """内容最下面一段（默认 28% 高）里最宽的一行宽度——脚/屁股那一圈。"""
    bb = im.getbbox()
    if not bb:
        return 1
    top = bb[1] + int((bb[3] - bb[1]) * lo)
    a = np.array(im.getchannel("A"))
    best = 1
    for y in range(top, bb[3]):
        xs = np.where(a[y] > 40)[0]
        if len(xs):
            best = max(best, int(xs[-1] - xs[0] + 1))
    return best


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("base")
    ap.add_argument("--band", type=float, default=0.72)
    ap.add_argument("--pad-top", type=int, default=6)
    ap.add_argument("--no-scale", action="store_true")
    args = ap.parse_args()

    im = key_green.key_green(key_green.load(args.src))
    base = Image.open(args.base).convert("RGBA")
    bbb = base.getbbox()

    k = 1.0
    if not args.no_scale:
        bw = band_width(base, args.band)
        iw = band_width(im, args.band)
        k = bw / float(max(1, iw))
        if abs(k - 1.0) > 0.004:
            im = im.resize((max(1, round(im.width * k)), max(1, round(im.height * k))),
                           Image.LANCZOS)

    bb = im.getbbox()
    foot = bbb[3]
    cx = (bb[0] + bb[2]) / 2.0
    w = max(base.width, im.width + 2 * args.pad_top)
    h = max(base.height, foot + 2)
    top = foot - bb[3]
    if top < args.pad_top:                       # 顶部不够高：画布往上扩
        h += args.pad_top - top
        top = args.pad_top
    canvas = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    x = int(round(w / 2.0 - cx))                 # 内容中心放到画布中心
    canvas.alpha_composite(im, (max(0, x), max(0, top)))
    os.makedirs(os.path.dirname(os.path.abspath(args.dst)), exist_ok=True)
    canvas.save(args.dst)
    nb = canvas.getbbox()
    print("%s %dx%d k=%.3f bbox=%s h=%d bottom=%d" %
          (args.dst, canvas.width, canvas.height, k, nb, nb[3] - nb[1], nb[3]))


if __name__ == "__main__":
    main()
