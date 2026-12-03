# -*- coding: utf-8 -*-
"""修抠图：把轮廓内部被绿幕污染成半透明的地方补回不透明。

做法：alpha>=128 视为"实体"，从画布四边把外部透明区泛洪掉，
剩下没被泛洪到的就是轮廓内部；内部像素一律 alpha=255，
边缘那一圈抗锯齿保留原样（所以绒毛边缘依然柔和）。
"""
import glob
import os
import sys

from PIL import Image
import numpy as np
from collections import deque

SKIP = ("board", "bubble", "ico_", "paw", "ball")


def fix(path, thr=128):
    im = Image.open(path).convert("RGBA")
    a = np.array(im)
    alpha = a[:, :, 3]
    solid = alpha >= thr
    h, w = alpha.shape
    outside = np.zeros((h, w), bool)
    dq = deque()
    for x in range(w):
        for y in (0, h - 1):
            if not solid[y, x] and not outside[y, x]:
                outside[y, x] = True
                dq.append((y, x))
    for y in range(h):
        for x in (0, w - 1):
            if not solid[y, x] and not outside[y, x]:
                outside[y, x] = True
                dq.append((y, x))
    while dq:
        y, x = dq.popleft()
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            ny, nx = y + dy, x + dx
            if 0 <= ny < h and 0 <= nx < w and not outside[ny, nx] and not solid[ny, nx]:
                outside[ny, nx] = True
                dq.append((ny, nx))
    inner = (~outside) & (~solid) & (alpha > 0)
    n = int(inner.sum())
    if n:
        a[:, :, 3][inner] = 255
        Image.fromarray(a).save(path)
    return n


def main():
    root = sys.argv[1] if len(sys.argv) > 1 else "assets"
    total = 0
    for p in sorted(glob.glob(os.path.join(root, "*.png"))):
        name = os.path.basename(p)
        if any(k in name for k in SKIP):
            continue
        n = fix(p)
        if n:
            print("%-16s 补不透明 %d px" % (name, n))
        total += n
    print("合计 %d px" % total)


if __name__ == "__main__":
    main()
