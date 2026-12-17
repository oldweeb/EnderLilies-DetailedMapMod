"""Separate parts ("pieces") of a room picture, so they can be placed apart on the map.

A piece is a connected blob of non-transparent pixels. Tiny blobs (bits of a seam,
a lone platform) are merged into the nearest big piece. Rooms with one piece stay whole.
"""
import struct
import zlib
from collections import deque

MIN_FRACTION = 0.03   # a piece must hold at least this share of the room's pixels ...
MIN_PIXELS = 600      # ... and at least this many pixels


def read_png(path):
    """(w, h, rows): rows are bytearrays of RGBA (our PNGs: 8-bit RGBA, filter 0)."""
    b = open(path, 'rb').read()
    w, h = struct.unpack('>II', b[16:24])
    o, data = 8, b''
    while o < len(b):
        n, = struct.unpack('>I', b[o:o + 4])
        if b[o + 4:o + 8] == b'IDAT':
            data += b[o + 8:o + 8 + n]
        o += 12 + n
    raw = zlib.decompress(data)
    stride = w * 4 + 1
    return w, h, [bytearray(raw[y * stride + 1:(y + 1) * stride]) for y in range(h)]


def find_pieces(w, h, rows):
    """List of pieces: dict(x0, y0, x1, y1 (pixel bbox, end exclusive), label) and the label grid
    (one label per 2x2 pixel block, -1 = empty)."""
    cw, ch = (w + 1) // 2, (h + 1) // 2
    filled = [[False] * cw for _ in range(ch)]
    for y in range(h):
        row = rows[y]
        for x in range(w):
            if row[x * 4 + 3]:
                filled[y // 2][x // 2] = True
    lab = [[-1] * cw for _ in range(ch)]
    comps = []
    for j in range(ch):
        for i in range(cw):
            if filled[j][i] and lab[j][i] < 0:
                k = len(comps)
                q = deque([(i, j)]); lab[j][i] = k
                n, x0, y0, x1, y1 = 0, i, j, i, j
                while q:
                    a, c = q.popleft(); n += 1
                    x0, y0, x1, y1 = min(x0, a), min(y0, c), max(x1, a), max(y1, c)
                    for da, dc in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                        x, y = a + da, c + dc
                        if 0 <= x < cw and 0 <= y < ch and filled[y][x] and lab[y][x] < 0:
                            lab[y][x] = k; q.append((x, y))
                comps.append([n, x0, y0, x1, y1])
    total = sum(c[0] for c in comps) or 1
    big = [k for k, c in enumerate(comps) if c[0] * 4 >= MIN_PIXELS and c[0] / total >= MIN_FRACTION]
    if len(big) < 2:
        return [], None
    # merge small blobs into the nearest big piece
    remap = {}
    for k, c in enumerate(comps):
        if k in big:
            remap[k] = big.index(k)
            continue
        cx, cy = (c[1] + c[3]) / 2, (c[2] + c[4]) / 2

        def dist(b):
            d = comps[b]
            dx = max(d[1] - cx, 0, cx - d[3]); dy = max(d[2] - cy, 0, cy - d[4])
            return dx * dx + dy * dy
        remap[k] = big.index(min(big, key=dist))
    pieces = [dict(x0=10 ** 9, y0=10 ** 9, x1=-1, y1=-1, label=i) for i in range(len(big))]
    for j in range(ch):
        for i in range(cw):
            if lab[j][i] >= 0:
                p = pieces[remap[lab[j][i]]]
                lab[j][i] = p['label']
                p['x0'] = min(p['x0'], i * 2); p['y0'] = min(p['y0'], j * 2)
                p['x1'] = max(p['x1'], min(w, i * 2 + 2)); p['y1'] = max(p['y1'], min(h, j * 2 + 2))
    return pieces, lab


def piece_rows(w, h, rows, lab, piece):
    """RGBA rows of one piece cropped to its bbox (other pieces transparent)."""
    out = []
    for y in range(piece['y0'], piece['y1']):
        line = bytearray((piece['x1'] - piece['x0']) * 4)
        for x in range(piece['x0'], piece['x1']):
            if lab[y // 2][x // 2] == piece['label']:
                o = x * 4
                line[(x - piece['x0']) * 4:(x - piece['x0']) * 4 + 4] = rows[y][o:o + 4]
        out.append(line)
    return out
