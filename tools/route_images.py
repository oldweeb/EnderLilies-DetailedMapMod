"""Draw every bent connection line (links.lua: pts) into its own picture, rooms/route_<link>.png.

The mod used to build a bent line from many small pieces (the rounded corners alone are ~10 each);
creating hundreds of widgets each time the map opened made the game stutter. Now each bent line is
one image: white, anti-aliased, the line's width; the mod tints it like the game's lines. links.lua
gets `img = { x, y, w, h }` (map units) for it.

Usage: python -I route_images.py VERSION        (after route_links.py)
"""
import math
import os
import re
import sys

sys.path.insert(0, os.path.dirname(__file__))
from export_png import write_png  # noqa: E402

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PX = 2.0          # picture pixels per map unit
WIDTH = 1.5       # line width in map units (the game's line: ~0.12 of its 12 px brush)
PAD = 2.0         # map units of empty border


def seg_dist(px, py, x1, y1, x2, y2):
    dx, dy = x2 - x1, y2 - y1
    l2 = dx * dx + dy * dy
    t = 0.0 if l2 == 0 else max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / l2))
    return math.hypot(x1 + t * dx - px, y1 + t * dy - py)


def draw(pts):
    xs, ys = pts[0::2], pts[1::2]
    x0, y0 = min(xs) - PAD, min(ys) - PAD
    w, h = max(xs) + PAD - x0, max(ys) + PAD - y0
    W, H = int(math.ceil(w * PX)), int(math.ceil(h * PX))
    alpha = [bytearray(W) for _ in range(H)]
    hw = WIDTH * PX / 2
    segs = [((xs[k] - x0) * PX, (ys[k] - y0) * PX, (xs[k + 1] - x0) * PX, (ys[k + 1] - y0) * PX)
            for k in range(len(xs) - 1)]
    for x1, y1, x2, y2 in segs:
        i0, i1 = max(0, int(min(x1, x2) - hw - 2)), min(W - 1, int(max(x1, x2) + hw + 2))
        j0, j1 = max(0, int(min(y1, y2) - hw - 2)), min(H - 1, int(max(y1, y2) + hw + 2))
        for j in range(j0, j1 + 1):
            row = alpha[j]
            for i in range(i0, i1 + 1):
                d = seg_dist(i + 0.5, j + 0.5, x1, y1, x2, y2)
                a = hw + 0.5 - d                          # 1 inside, fading over one pixel at the edge
                if a > 0:
                    v = 255 if a >= 1 else int(a * 255)
                    if v > row[i]:
                        row[i] = v
    rows = []
    for j in range(H):
        r = bytearray(W * 4)
        for i, a in enumerate(alpha[j]):
            if a:
                r[i * 4:i * 4 + 4] = bytes((255, 255, 255, a))
        rows.append(r)
    return (x0, y0, w, h), (W, H, rows)


def main():
    folder = os.path.join(BASE, 'mod', 'versions', sys.argv[1], 'rooms')
    path = os.path.join(folder, 'links.lua')
    for f in os.listdir(folder):
        if f.startswith('route_') and f.endswith('.png'):
            os.remove(os.path.join(folder, f))
    out, n = [], 0
    for line in open(path, encoding='utf-8').read().splitlines():
        line = re.sub(r', img = \{[^}]*\}', '', line)
        m = re.search(r'\["([^"]+)"\].*pts = \{ ([^}]*) \}', line)
        if m:
            pts = [float(v) for v in m[2].split(',')]
            (x0, y0, w, h), (W, H, rows) = draw(pts)
            write_png(os.path.join(folder, f'route_{m[1]}.png'), W, H, rows)
            line = line[:line.rindex(' },')] + f', img = {{ x = {x0:.1f}, y = {y0:.1f}, w = {w:.1f}, h = {h:.1f} }} }},'
            n += 1
        out.append(line)
    open(path, 'w', encoding='utf-8').write('\n'.join(out) + '\n')
    print(f'{n} bent lines drawn into pictures')


if __name__ == '__main__':
    main()
