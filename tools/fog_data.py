"""Pixel data of the room pictures for the mod's "explored parts" (fog) feature.

    python -I fog_data.py VERSION        (or a path to a rooms folder)

The mod draws a room you have only partly explored itself: the parts you have seen as they are, the
rest faint (or not at all). It builds that picture in Lua, which can't read PNG files (no inflate),
so each picture map_*.png also gets map_*.pix: the same pixels as palette indexes in runs.

.pix format (little-endian):
    "DMF1", u16 width, u16 height, u8 palette size N, N x RGBA (index 0 = fully transparent),
    then per pixel row: u16 run count (0xFFFF = the same as the row above), runs of (u8 index, u16 length)
"""
import array
import glob
import itertools
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from pieces import read_png  # noqa: E402

ROOT = os.path.dirname(HERE)
VERSIONS = os.path.join(ROOT, 'mod', 'versions')
CLEAR = 0                     # palette index of a transparent pixel


def pix_bytes(path):
    assert sys.byteorder == 'little'
    w, h, rows = read_png(path)
    pal = {0: CLEAR}          # RGBA as uint32 -> index; every fully transparent pixel is index 0
    colours = [b'\0\0\0\0']
    out = [b'DMF1', struct.pack('<HH', w, h)]
    body = []
    prev = None
    runs_total = 0
    for row in rows:
        px = array.array('I', bytes(row))
        runs = []
        for v, grp in itertools.groupby(px):
            if v >> 24 == 0:
                v = 0                                  # alpha 0 (top byte of a little-endian RGBA word)
            n = sum(1 for _ in grp)
            k = pal.get(v)
            if k is None:
                k = pal[v] = len(colours)
                colours.append(struct.pack('<I', v))
                if len(colours) > 120:
                    sys.exit(f'{path}: too many colours for the fog palette')
            if runs and runs[-1][0] == k:
                runs[-1][1] += n
            else:
                runs.append([k, n])
        key = tuple(map(tuple, runs))
        if key == prev:
            body.append(struct.pack('<H', 0xFFFF))
        else:
            body.append(struct.pack('<H', len(runs)) + b''.join(struct.pack('<BH', k, n) for k, n in runs))
            runs_total += len(runs)
        prev = key
    out.append(struct.pack('<B', len(colours)) + b''.join(colours))
    return b''.join(out + body), w, h, runs_total


def main():
    arg = sys.argv[1]
    rooms = arg if os.path.isdir(arg) else os.path.join(VERSIONS, arg, 'rooms')
    if not os.path.isdir(rooms):
        sys.exit(f'no such folder: {rooms}')
    total, n = 0, 0
    for png in sorted(glob.glob(os.path.join(rooms, 'map_*.png'))):
        data, w, h, runs = pix_bytes(png)
        with open(png[:-4] + '.pix', 'wb') as f:
            f.write(data)
        total += len(data)
        n += 1
    print(f'fog data: {n} pictures, {total / 1024:.0f} KB in {rooms}')


if __name__ == '__main__':
    main()
