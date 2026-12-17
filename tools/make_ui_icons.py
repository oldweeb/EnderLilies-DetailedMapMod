"""Draw the mod's own icons (white, the mod tints them): the map marker, the line end dot.

Usage: python -I make_ui_icons.py [OUT_DIR]   (default: mod/DetailedMap/ui)
"""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
from export_png import write_png  # noqa: E402


def canvas(n):
    return [bytearray(n * 4) for _ in range(n)]


def blend(img, x, y, col, a):
    """Draw col with coverage a (0..1) over pixel (x, y)."""
    if a <= 0 or not (0 <= y < len(img) and 0 <= x < len(img[0]) // 4):
        return
    o = x * 4
    r, g, b, da = img[y][o:o + 4]
    sa = a * col[3] / 255
    da = da / 255
    out_a = sa + da * (1 - sa)
    if out_a <= 0:
        return
    mix = [(col[i] * sa + (r, g, b)[i] * da * (1 - sa)) / out_a for i in range(3)]
    img[y][o:o + 4] = bytes([int(mix[0]), int(mix[1]), int(mix[2]), int(out_a * 255)])


def shape(img, inside, col, ss=4):
    """Fill pixels where inside(x, y) is true, anti-aliased by ss x ss supersampling."""
    n = len(img)
    for y in range(n):
        for x in range(n):
            hits = sum(inside(x + (i + 0.5) / ss, y + (j + 0.5) / ss) for i in range(ss) for j in range(ss))
            if hits:
                blend(img, x, y, col, hits / (ss * ss))


WHITE = (255, 255, 255, 255)
DARK = (20, 20, 24, 255)


def crosshair(n=64):
    img = canvas(n)
    c = n / 2
    r_out, r_in = n * 0.30, n * 0.30 - 3.2

    def ring(x, y, grow=0.0):
        d = math.hypot(x - c, y - c)
        return r_in - grow <= d <= r_out + grow

    def ticks(x, y, grow=0.0):
        w = 1.6 + grow
        gap0, gap1 = n * 0.12, n * 0.47
        return ((abs(x - c) <= w and gap0 - grow <= abs(y - c) <= gap1 + grow) or
                (abs(y - c) <= w and gap0 - grow <= abs(x - c) <= gap1 + grow))

    def dot(x, y, grow=0.0):
        return math.hypot(x - c, y - c) <= 2.2 + grow

    shape(img, lambda x, y: ring(x, y, 1.5) or ticks(x, y, 1.5) or dot(x, y, 1.5), DARK)   # dark halo: readable on any map
    shape(img, lambda x, y: ring(x, y) or ticks(x, y) or dot(x, y), WHITE)
    return img


def marker(n=48):
    """Map pin: a disc with a point at the bottom centre (the pin's tip is the marked spot)."""
    img = canvas(n)
    cx, cy, r = n / 2, n * 0.36, n * 0.27
    tip = n * 0.97

    def pin(x, y, grow=0.0):
        if math.hypot(x - cx, y - cy) <= r + grow:
            return True
        # triangle from the disc down to the tip
        if cy <= y <= tip + grow:
            half = (r + grow) * (1 - (y - cy) / (tip - cy + grow))
            return abs(x - cx) <= half
        return False

    shape(img, lambda x, y: pin(x, y, 2.0), DARK)
    shape(img, lambda x, y: pin(x, y), WHITE)
    shape(img, lambda x, y: math.hypot(x - cx, y - cy) <= r * 0.38, DARK)   # hole in the middle
    return img


def dot(n=32):
    """Plain white disc (end dot of a bent connection line; the mod tints it like the game's lines)."""
    img = canvas(n)
    c = n / 2
    shape(img, lambda x, y: math.hypot(x - c, y - c) <= n * 0.47, WHITE)
    return img


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                                               'mod', 'DetailedMap', 'ui')
    os.makedirs(out, exist_ok=True)
    m = marker()
    write_png(os.path.join(out, 'marker.png'), len(m), len(m), m)
    d = dot()
    write_png(os.path.join(out, 'dot.png'), len(d), len(d), d)
    print('icons ->', out)


if __name__ == '__main__':
    main()
