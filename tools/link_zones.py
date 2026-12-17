"""Mark link ends that lie in a room's hidden zone (a secret area) in a version's links.lua.

The game shows an "unexplored route" dot at the door of a room. When that door is inside a secret
area the mod does not draw yet, the dot floats over empty map. For every link end this looks at the
room's pictures: a spot drawn in the full picture but missing from the picture that has every zone
revealed except zone k lies in zone k. links.lua gets the rooms of both ends (ra, rb) and, for an
end in a zone, its index (za, zb); the mod hides that end's dot and the line until the zone is found.

Usage: python -I link_zones.py VERSION      (rewrites mod/versions/VERSION/rooms/links.lua)
"""
import math
import os
import re
import sys

sys.path.insert(0, os.path.dirname(__file__))
from pieces import read_png  # noqa: E402
from export_mod import layout_links  # noqa: E402

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SEARCH = 8      # pixels: how far from the end to look for the room's drawn shape


def rooms_of(text):
    out = {}
    for line in text.splitlines():
        m = re.match(r'\s*(\w+) = \{ w = \d+, h = \d+, x = ([\d.-]+), y = ([\d.-]+), mw = ([\d.]+), mh = ([\d.]+)', line)
        if m:
            out[m[1]] = dict(x=float(m[2]), y=float(m[3]), mw=float(m[4]), mh=float(m[5]),
                             zones=line.count('{ y0 ='))
    return out


class Pictures:
    def __init__(self, folder):
        self.folder, self.cache = folder, {}

    def get(self, name):
        if name not in self.cache:
            path = os.path.join(self.folder, name + '.png')
            self.cache[name] = read_png(path) if os.path.exists(path) else None
        return self.cache[name]


def drawn(pic, x, y):
    w, h, rows = pic
    return 0 <= x < w and 0 <= y < h and rows[y][x * 4 + 3] > 0


def zone_of_end(pics, row, room, mx, my):
    """Index of the hidden zone the map point (mx, my) of room `row` lies in, or None."""
    if not room['zones']:
        return None
    full = pics.get(row)
    if full is None:
        return None
    w, h, _ = full
    cx = (mx - room['x']) / room['mw'] * w
    cy = (my - room['y']) / room['mh'] * h
    # the nearest drawn pixel of the full picture (the end sits on the room's walkable shape)
    best = None
    for dy in range(-SEARCH, SEARCH + 1):
        for dx in range(-SEARCH, SEARCH + 1):
            x, y = int(round(cx)) + dx, int(round(cy)) + dy
            if drawn(full, x, y):
                d = dx * dx + dy * dy
                if best is None or d < best[0]:
                    best = (d, x, y)
    if best is None:
        return None
    _, x, y = best
    all_mask = (1 << room['zones']) - 1
    for k in range(1, room['zones'] + 1):
        pic = pics.get(f'{row}__m{all_mask & ~(1 << (k - 1))}')
        if pic is not None and not drawn(pic, x, y):
            return k
    return None


def main():
    version = sys.argv[1]
    folder = os.path.join(BASE, 'mod', 'versions', version, 'rooms')
    rooms = rooms_of(open(os.path.join(folder, 'rooms.lua'), encoding='utf-8').read())
    ends = layout_links()
    pics = Pictures(folder)
    path = os.path.join(folder, 'links.lua')
    out, marked = [], []
    pat = re.compile(r'(\s*\["([^"]+)"\] = \{ x = ([\d.-]+), y = ([\d.-]+), len = ([\d.]+), angle = ([\d.-]+))[^}]*\},')
    for line in open(path, encoding='utf-8').read().splitlines():
        m = pat.match(line)
        if not m or m[2] not in ends:
            out.append(line)
            continue
        ra, rb = ends[m[2]]
        x, y, ln, ang = float(m[3]), float(m[4]), float(m[5]), math.radians(float(m[6]))
        ax, ay = x - math.cos(ang) * ln / 2, y - math.sin(ang) * ln / 2
        bx, by = x + math.cos(ang) * ln / 2, y + math.sin(ang) * ln / 2
        extra = f', ra = "{ra}", rb = "{rb}"'
        for key, row, px, py in (('za', ra, ax, ay), ('zb', rb, bx, by)):
            k = zone_of_end(pics, row, rooms[row], px, py) if row in rooms else None
            if k:
                extra += f', {key} = {k}'
                marked.append(f'{m[2]} {key}={k}')
        out.append(f'{m[1]}{extra} }},')
    open(path, 'w', encoding='utf-8').write('\n'.join(out) + '\n')
    print(f'{len(marked)} link ends in hidden zones:')
    for s in marked:
        print('  ', s)


if __name__ == '__main__':
    main()
