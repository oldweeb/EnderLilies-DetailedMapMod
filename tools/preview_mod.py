"""Preview of the mod's map data (rooms.lua + links.lua + PNGs) for some rooms, as an HTML page.

Usage: python -I preview_mod.py OUT.html SCALE PREFIX [PREFIX ...]   e.g. ... cave.html 0.8 map_cave
"""
import base64
import math
import os
import re
import sys

MOD = os.environ.get('DM_ROOMS', r'D:\Ender Lilies modding\mod\DetailedMap\rooms')


def main():
    out, scale, prefixes = sys.argv[1], float(sys.argv[2]), sys.argv[3:]
    rows = re.findall(r'(\w+) = \{ w = (\d+), h = (\d+), x = ([\d.-]+), y = ([\d.-]+), mw = ([\d.]+), mh = ([\d.]+)',
                      open(os.path.join(MOD, 'rooms.lua'), encoding='utf-8').read())
    links = re.findall(r'\["([^"]+)"\] = \{ x = ([\d.-]+), y = ([\d.-]+), len = ([\d.]+), angle = ([\d.-]+)',
                       open(os.path.join(MOD, 'links.lua'), encoding='utf-8').read())
    rs = [r for r in rows if any(r[0].startswith(p) for p in prefixes)]
    x0 = min(float(r[3]) for r in rs) - 60
    y0 = min(float(r[4]) for r in rs) - 60
    W = (max(float(r[3]) + float(r[5]) for r in rs) - x0 + 60) * scale
    H = (max(float(r[4]) + float(r[6]) for r in rs) - y0 + 60) * scale
    parts = ['<!DOCTYPE html><html><head><meta charset="utf-8"><style>body{margin:0;background:#0b0f15}'
             'text{font:12px sans-serif;fill:#fff;paint-order:stroke;stroke:#000;stroke-width:3px}</style></head><body>',
             f'<svg xmlns="http://www.w3.org/2000/svg" width="{W:.0f}" height="{H:.0f}">']
    for name, w, h, x, y, mw, mh in rs:
        b64 = base64.b64encode(open(os.path.join(MOD, name + '.png'), 'rb').read()).decode()
        X, Y = (float(x) - x0) * scale, (float(y) - y0) * scale
        MW, MH = float(mw) * scale, float(mh) * scale
        parts.append(f'<image x="{X:.1f}" y="{Y:.1f}" width="{MW:.1f}" height="{MH:.1f}" preserveAspectRatio="none" '
                     f'href="data:image/png;base64,{b64}"/><text x="{X + 2:.1f}" y="{Y + 12:.1f}">{name[4:]}</text>')
    for name, x, y, ln, ang in links:
        if not any(p in name for p in prefixes):
            continue
        x, y, ln, a = float(x) - x0, float(y) - y0, float(ln), math.radians(float(ang))
        x1, y1 = (x - math.cos(a) * ln / 2) * scale, (y - math.sin(a) * ln / 2) * scale
        x2, y2 = (x + math.cos(a) * ln / 2) * scale, (y + math.sin(a) * ln / 2) * scale
        parts.append(f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="#ddd" stroke-width="1.5"/>'
                     f'<circle cx="{x1:.1f}" cy="{y1:.1f}" r="3" fill="#bbb"/><circle cx="{x2:.1f}" cy="{y2:.1f}" r="3" fill="#bbb"/>')
    parts.append('</svg></body></html>')
    open(out, 'w', encoding='utf-8').write('\n'.join(parts))
    print(out, len(rs), 'rooms', round(W), 'x', round(H))


if __name__ == '__main__':
    main()
