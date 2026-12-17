"""Count rooms that cover each other in a version's layout (rooms.lua + PNG alpha)."""
import os
import re
import struct
import sys
import zlib


def png_alpha(path):
    b = open(path, 'rb').read()
    w, h = struct.unpack('>II', b[16:24])
    o, data = 8, b''
    while o < len(b):
        n, = struct.unpack('>I', b[o:o + 4]); t = b[o + 4:o + 8]
        if t == b'IDAT':
            data += b[o + 8:o + 8 + n]
        o += 12 + n
    raw = zlib.decompress(data)
    rows, stride = [], w * 4 + 1
    for y in range(h):
        line = raw[y * stride + 1:(y + 1) * stride]
        rows.append(line[3::4])  # filter byte is always 0 in our PNGs
    return w, h, rows


def main():
    mod = sys.argv[1]
    G = float(sys.argv[2]) if len(sys.argv) > 2 else 6.0  # map units per test cell
    rows = re.findall(r'(\w+) = \{ w = (\d+), h = (\d+), x = ([\d.-]+), y = ([\d.-]+), mw = ([\d.]+), mh = ([\d.]+)',
                      open(os.path.join(mod, 'rooms.lua'), encoding='utf-8').read())
    owner = {}
    pairs = {}
    for name, w, h, x, y, mw, mh in rows:
        W, H, alpha = png_alpha(os.path.join(mod, name + '.png'))
        x, y, mw, mh = float(x), float(y), float(mw), float(mh)
        cells = set()
        for py in range(0, H, 2):
            for px in range(0, W, 2):
                if alpha[py][px] > 0:
                    cells.add((int((x + px / W * mw) // G), int((y + py / H * mh) // G)))
        for c in cells:
            o = owner.get(c)
            if o and o != name:
                k = tuple(sorted((o, name)))
                pairs[k] = pairs.get(k, 0) + 1
            owner[c] = name
    bad = sorted(((n, k) for k, n in pairs.items() if n > 8), reverse=True)
    print(f'{os.path.basename(os.path.dirname(mod))}: {len(bad)} overlapping room pairs', bad[:10])


if __name__ == '__main__':
    main()
