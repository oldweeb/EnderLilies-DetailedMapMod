"""Export detailed room pictures as PNG files for the in-game mod.

Usage: python -I export_png.py OUT_DIR [ROOM ...]      (no rooms = every room)

For each room writes <row id>.png (e.g. map_church_12.png, transparent background)
and a rooms.lua table with picture size and the world box it covers, so the mod can
keep proportions (and later place the player marker).
"""
import os
import struct
import sys
import zlib

sys.path.insert(0, os.path.dirname(__file__))
from render_room import CELL, collect, walkable_grid, secret_zones, zone_grid, hide_secrets, drop_islands  # noqa: E402

PX = 2                       # png pixels per grid cell (cell = 25 world units)
# DM_STYLE=game (default): neutral grey pictures that the mod tints like the game's own rooms
#   (teal outline / dark teal fill, orange outline / dark brown fill when complete);
# DM_STYLE=flat: the older pale-blue pictures (v10..v15).
STYLE = os.environ.get('DM_STYLE', 'game')
if STYLE == 'game':
    FILL = (87, 87, 87, 232)
    EDGE = (255, 255, 255, 255)
    PLAT = (225, 225, 225, 255)
    LIFT = (240, 240, 240, 255)
    EDGE_CELLS = 3            # outline width in cells, so it stays visible when the map is zoomed out
    PLAT_PX = 5               # one-way platforms: px thick (1 px flickered when the map moved)
    LIFT_HALF = 2             # elevator line: 2 * this + 1 px wide
    THICKEN = True            # nothing in a room thinner than 2 cells (see draw)
    # colour the mod multiplies the picture with: (incomplete, complete) room
    TINTS = ((0.40, 0.66, 0.72), (0.94, 0.60, 0.18))
else:
    FILL = (150, 172, 204, 235)  # walkable space
    EDGE = (240, 246, 255, 255)  # outline
    PLAT = (170, 215, 255, 255)  # one-way platforms
    LIFT = (110, 235, 160, 255)  # elevator shafts
    EDGE_CELLS = 1
    PLAT_PX = 1
    LIFT_HALF = 1
    THICKEN = False
    TINTS = None


def write_png(path, w, h, rows):
    """rows: list of h bytearrays, each w*4 RGBA bytes."""
    raw = b''.join(b'\x00' + bytes(r) for r in rows)

    def chunk(tag, data):
        c = struct.pack('>I', len(data)) + tag + data
        return c + struct.pack('>I', zlib.crc32(tag + data) & 0xffffffff)
    png = (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 6, 0, 0, 0)) +
           chunk(b'IDAT', zlib.compress(raw, 9)) + chunk(b'IEND', b''))
    with open(path, 'wb') as f:
        f.write(png)


def room_png(room, out_dir):
    d = collect(room)
    walk, (y0, z0, w, h) = walkable_grid(d)
    cells = [(i, j) for j in range(h) for i in range(w) if walk[j][i]]
    if not cells:
        return None
    pad = 2
    i0 = max(0, min(c[0] for c in cells) - pad); i1 = min(w - 1, max(c[0] for c in cells) + pad)
    j0 = max(0, min(c[1] for c in cells) - pad); j1 = min(h - 1, max(c[1] for c in cells) + pad)
    cw, ch = i1 - i0 + 1, j1 - j0 + 1
    W, H = cw * PX, ch * PX
    def draw(walk):
        img = [bytearray(W * 4) for _ in range(H)]

        def put(x, y, col):
            if 0 <= x < W and 0 <= y < H:
                img[y][x * 4:x * 4 + 4] = bytes(col)

        def is_walk(i, j):
            return 0 <= i < w and 0 <= j < h and walk[j][i]

        # outline band: cells within EDGE_CELLS steps of the room's border
        band = set()
        for j in range(j0, j1 + 1):
            for i in range(i0, i1 + 1):
                if walk[j][i] and not (is_walk(i - 1, j) and is_walk(i + 1, j) and is_walk(i, j - 1) and is_walk(i, j + 1)):
                    band.add((i, j))
        front = set(band)
        for _ in range(EDGE_CELLS - 1):
            nxt = set()
            for i, j in front:
                for a, b in ((i + 1, j), (i - 1, j), (i, j + 1), (i, j - 1)):
                    if (a, b) not in band and is_walk(a, b):
                        nxt.add((a, b))
            band |= nxt
            front = nxt
        # parts only one cell across (a narrow ledge, a thin shaft, a diagonal row of steps) get the next
        # cell too: in the game the picture is drawn smaller, and lines this thin flicker as the map moves
        thick = set()
        if THICKEN:
            for j in range(j0, j1 + 1):
                for i in range(i0, i1 + 1):
                    if walk[j][i]:
                        if not is_walk(i - 1, j) and not is_walk(i + 1, j):
                            thick.add((i + 1, j))
                        if not is_walk(i, j - 1) and not is_walk(i, j + 1):
                            thick.add((i, j - 1))
        for i, j in thick:
            if i0 <= i <= i1 and j0 <= j <= j1 and not walk[j][i]:
                for dy in range(PX):
                    for dx in range(PX):
                        put((i - i0) * PX + dx, (j1 - j) * PX + dy, EDGE)
        for j in range(j0, j1 + 1):
            for i in range(i0, i1 + 1):
                if not walk[j][i]:
                    continue
                col = EDGE if (i, j) in band else FILL
                px0 = (i - i0) * PX
                py0 = (j1 - j) * PX  # image y goes down, world z goes up
                for dy in range(PX):
                    for dx in range(PX):
                        put(px0 + dx, py0 + dy, col)
        for poly in d['platforms']:
            top = max(p[1] for p in poly)
            ys = [p[0] for p in poly]
            jj = int((top - z0) / CELL)
            if not any(is_walk(int((y - y0) / CELL), jj) for y in ys):
                continue
            py = (j1 - jj) * PX
            for x in range(int((min(ys) - y0) / CELL) - i0, int((max(ys) - y0) / CELL) - i0 + 1):
                for dx in range(PX):
                    for dy in range(PLAT_PX):      # from the platform's top down
                        put(x * PX + dx, py + dy, PLAT)
        # elevators: a vertical line along the shaft with a dot at each stop
        for m in d['markers']:
            if m[0] != 'elevator':
                continue
            ey, ztop, zbot = m[1], max(m[2], m[3]), min(m[2], m[3])
            x = int((ey - y0) / CELL) - i0
            jt, jb = int((ztop - z0) / CELL), int((zbot - z0) / CELL)
            if not any(is_walk(x + i0, j) for j in range(jb, jt + 1)):
                continue
            cx = x * PX + PX // 2
            for j in range(max(jb, j0), min(jt, j1) + 1):
                if STYLE == 'game' and (j // 3) % 2:      # dashed shaft line
                    continue
                py = (j1 - j) * PX
                for dy in range(PX):
                    for dx in range(-LIFT_HALF, LIFT_HALF + 1):
                        put(cx + dx, py + dy, LIFT)
            for jj in (jt, jb):
                if j0 <= jj <= j1:
                    py = (j1 - jj) * PX + PX // 2
                    r = LIFT_HALF + 2
                    for dy in range(-r, r + 1):
                        for dx in range(-r, r + 1):
                            if dx * dx + dy * dy <= r * r + 1:
                                put(cx + dx, py + dy, LIFT)
        return img

    row = 'map_' + room.lower()
    # the picture keeps the frame of the whole grid (crop above), so a layout made with it still fits;
    # islands nothing leads to are just not drawn
    write_png(os.path.join(out_dir, row + '.png'), W, H, draw(drop_islands(d, walk, (y0, z0, w, h))))
    # hidden zones (fake walls): one picture per combination of already revealed zones, same size and
    # crop as the full one. File row__m<mask>.png, bit i set = zone i revealed; the full picture = all.
    zones_named = secret_zones(d, with_names=True)
    zones = [z for z, _ in zones_named]
    grids = [zone_grid((y0, z0, w, h), z) for z in zones]
    for mask in range(2 ** len(zones) - 1):
        hidden = [[False] * w for _ in range(h)]
        for k, g in enumerate(grids):
            if not mask & (1 << k):
                for j in range(h):
                    row_g, row_h = g[j], hidden[j]
                    for i in range(w):
                        if row_g[i]:
                            row_h[i] = True
        write_png(os.path.join(out_dir, f'{row}__m{mask}.png'), W, H, draw(hide_secrets(d, walk, (y0, z0, w, h), hidden)))
    extra = dict(
        zones=[(min(q[0] for p in z for q in p), min(q[1] for p in z for q in p),
                max(q[0] for p in z for q in p), max(q[1] for p in z for q in p), nm) for z, nm in zones_named],
        rest=next(((m[1], m[2]) for m in d['markers'] if m[0] == 'rest'), None))
    # world box covered by the picture (for proportions and the player marker)
    return row, W, H, (y0 + i0 * CELL, z0 + j0 * CELL, y0 + (i1 + 1) * CELL, z0 + (j1 + 1) * CELL), extra


def main():
    out_dir = sys.argv[1]
    rooms = sys.argv[2:]
    if not rooms:
        from render_area import all_rooms
        rooms = all_rooms()
    os.makedirs(out_dir, exist_ok=True)
    lines = ['-- generated by tools/export_png.py: picture size and world box (Y0, Z0, Y1, Z1) per room',
             'return {']
    for r in rooms:
        res = room_png(r, out_dir)
        if not res:
            print('skip (nothing walkable):', r)
            continue
        row, W, H, (a, b, c, e), _ = res
        lines.append(f'  {row} = {{ w = {W}, h = {H}, y0 = {a:.1f}, z0 = {b:.1f}, y1 = {c:.1f}, z1 = {e:.1f} }},')
        print(f'{row}: {W}x{H}')
    lines.append('}')
    with open(os.path.join(out_dir, 'rooms.lua'), 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines) + '\n')


if __name__ == '__main__':
    main()
