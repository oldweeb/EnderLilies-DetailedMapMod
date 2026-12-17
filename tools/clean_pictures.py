"""Erase drawing artifacts from room pictures (bits the user marked as not belonging on the map).

Usage: python -I clean_pictures.py VERSION
The list is tools/picture_cleanup.json, in pixels of the room's picture as tools/export_png.py drew it:
  "map_x": { "size": [W, H],                      the picture it was measured on (else skipped)
             "rects": [[x0, y0, x1, y1], ...],     erased (x1 / y1 not included)
             "blobs": [[x, y], ...] }              the separate bit of drawing at that pixel, erased
The room's hidden-zone variants (map_x__m*.png) get the same cleaning. Rooms split into parts that were
moved apart (their pictures are recomposed) are skipped. make_editor.py shows the cleaned pictures too.
"""
import json
import os
import sys
from collections import deque

sys.path.insert(0, os.path.dirname(__file__))
from pieces import read_png  # noqa: E402
from export_png import write_png  # noqa: E402

LIST = os.path.join(os.path.dirname(__file__), 'picture_cleanup.json')


def load():
    return json.load(open(LIST, encoding='utf-8')) if os.path.exists(LIST) else {}


def clean_rows(spec, w, h, rows):
    """Clean one picture in place; returns how many pixels were erased (None: size differs)."""
    if spec.get('size') and list(spec['size']) != [w, h]:
        return None
    n = 0
    for x0, y0, x1, y1 in spec.get('rects', []):
        for y in range(max(0, y0), min(h, y1)):
            r = rows[y]
            for x in range(max(0, x0), min(w, x1)):
                if r[x * 4 + 3]:
                    r[x * 4:x * 4 + 4] = b'\0\0\0\0'
                    n += 1
    for sx, sy in spec.get('blobs', []):
        if not (0 <= sx < w and 0 <= sy < h) or not rows[sy][sx * 4 + 3]:
            continue
        q = deque([(sx, sy)])
        rows[sy][sx * 4:sx * 4 + 4] = b'\0\0\0\0'
        while q:
            x, y = q.popleft()
            n += 1
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                a, b = x + dx, y + dy
                if 0 <= a < w and 0 <= b < h and rows[b][a * 4 + 3]:
                    rows[b][a * 4:a * 4 + 4] = b'\0\0\0\0'
                    q.append((a, b))
    return n


def main():
    version = sys.argv[1]
    from versions import VERSIONS
    rooms_dir = os.path.join(VERSIONS, version, 'rooms')
    rooms_lua = open(os.path.join(rooms_dir, 'rooms.lua'), encoding='utf-8').read()
    for rid, spec in load().items():
        if f'{rid} = {{' in rooms_lua and 'pieces = {' in rooms_lua.split(f'{rid} = {{', 1)[1].split('\n', 1)[0]:
            print(f'{rid}: split into parts, not cleaned')
            continue
        files = sorted(f for f in os.listdir(rooms_dir) if f == rid + '.png' or (f.startswith(rid + '__m') and f.endswith('.png')))
        if not files:
            print(f'{rid}: no picture')
            continue
        for f in files:
            path = os.path.join(rooms_dir, f)
            w, h, rows = read_png(path)
            n = clean_rows(spec, w, h, rows)
            if n is None:
                print(f'{f}: picture size {w}x{h} differs from the list ({spec["size"]}), not cleaned')
            elif n:
                write_png(path, w, h, rows)
                print(f'{f}: {n} pixels erased')
            else:
                print(f'{f}: nothing to erase')


if __name__ == '__main__':
    main()
