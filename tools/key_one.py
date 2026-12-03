# -*- coding: utf-8 -*-
"""按基准帧批量抠一张装扮动作帧：统一画布/底边/视觉大小。

用法：python tools/key_one.py 原图URL或路径 输出.png 基准帧.png [缩放依据 head|height]
"""
import os
import subprocess
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable


def bounds(path):
    from PIL import Image
    im = Image.open(path).convert("RGBA")
    return im.size, im.getbbox()


def run(src, dst, base, mode="height"):
    (w, h), bb = bounds(base)
    bottom = bb[3]
    cmd = [PY, os.path.join(BASE, "tools", "key_green.py"), src, dst,
           "--base", base, "--w", str(w), "--h", str(h),
           "--bottom", str(bottom), "--mode", mode]
    r = subprocess.run(cmd, capture_output=True, text=True)
    print(r.stdout.strip() or r.stderr.strip())


if __name__ == "__main__":
    src, dst, base = sys.argv[1], sys.argv[2], sys.argv[3]
    mode = sys.argv[4] if len(sys.argv) > 4 else "height"
    run(src, dst, base, mode)
