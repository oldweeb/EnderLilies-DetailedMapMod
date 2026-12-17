"""Turn a layout saved in the map editor into a new map version.

Usage: python -I apply_layout.py LAYOUT.json NEW_NAME ["what changed"]

Takes the version the layout was made from ("base" in the file), moves every room to its
new place (rooms.lua x/y), re-draws the links from the same door anchors (links.lua; ends the
user dragged in the editor come in "links": {id: {a: [x, y], b: [x, y]}}, relative to the room) and
saves it all as mod/versions/NEW_NAME (plus map.svg). Install it with versions.py install.
"""
import json
import math
import os
import re
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from make_editor import read_version, piece_at  # noqa: E402
from pieces import read_png, find_pieces  # noqa: E402
from export_png import write_png  # noqa: E402
from versions import VERSIONS, write_info, overview  # noqa: E402

MAX_PICTURE = 2048  # px: bigger composed pictures are halved
CELL = 4.0          # map units: grid of a split room's parts, for the player marker in the game
CELL_CHARS = '123456789abcdefghijklmnopqrstuvwxyz'


def part_cells(sp):
    """Which part each CELL x CELL square of a split room's (unsplit) picture belongs to: one string,
    rows joined by '/', '.' = empty, '1'.. = part number. The mod puts the player marker by it (the
    parts' boxes overlap: a lift shaft's box covers the ends of the corridors next to it)."""
    W, H, lab, pcs = sp['pinfo']
    gw = int(math.ceil(W / sp['sx'] / CELL)); gh = int(math.ceil(H / sp['sy'] / CELL))
    cnt = [[None] * gw for _ in range(gh)]
    for bj, row in enumerate(lab):
        j = min(gh - 1, int((bj * 2 + 1) / sp['sy'] // CELL))
        for bi, L in enumerate(row):
            if L >= 0:
                i = min(gw - 1, int((bi * 2 + 1) / sp['sx'] // CELL))
                d = cnt[j][i] = cnt[j][i] or {}
                d[L] = d.get(L, 0) + 1
    return '/'.join(''.join('.' if c is None else CELL_CHARS[max(c, key=c.get)] for c in r) for r in cnt)


def main():
    layout = json.load(open(sys.argv[1], encoding='utf-8'))
    name = sys.argv[2]
    args = [a for a in sys.argv[3:] if not a.startswith('--base=')]
    desc = args[0] if args else 'ручна розкладка з редактора'
    # --base=NAME: apply onto another version with the same automatic layout (e.g. a rebuilt base
    # with more data); the editor file still names the version it was made from
    base = next((a.split('=', 1)[1] for a in sys.argv[3:] if a.startswith('--base=')), layout['base'])
    src = os.path.join(VERSIONS, base, 'rooms')
    dst_ver = os.path.join(VERSIONS, name)
    if os.path.exists(dst_ver):
        sys.exit(f'{dst_ver} exists already')
    rooms, links = read_version(src)
    new = {rid: tuple(map(float, p)) for rid, p in layout['rooms'].items() if rid in rooms}
    moved = sum(1 for rid, p in new.items() if abs(p[0] - rooms[rid]['x']) > 0.05 or abs(p[1] - rooms[rid]['y']) > 0.05)

    dst = os.path.join(dst_ver, 'rooms')
    shutil.copytree(src, dst)
    # rooms split into parts that were moved apart: rebuild their pictures
    split = {}   # rid -> dict(pinfo, offs, c0, mw, mh)
    for rid, offs in (layout.get('pieces') or {}).items():
        if rid not in rooms or not any(v[0] or v[1] for v in offs):
            continue
        r = rooms[rid]
        W, H, rows = read_png(os.path.join(src, rid + '.png'))
        pcs, lab = find_pieces(W, H, rows)
        if not pcs or len(pcs) != len(offs):
            print('skip parts of', rid, '(pieces changed)')
            continue
        sx, sy = W / r['w'], H / r['h']
        boxes = [(pc['x0'] / sx + offs[i][0], pc['y0'] / sy + offs[i][1], pc['x1'] / sx + offs[i][0], pc['y1'] / sy + offs[i][1])
                 for i, pc in enumerate(pcs)]
        c0 = (min(b[0] for b in boxes), min(b[1] for b in boxes))
        c1 = (max(b[2] for b in boxes), max(b[3] for b in boxes))
        NW, NH = int(round((c1[0] - c0[0]) * sx)), int(round((c1[1] - c0[1]) * sy))

        def compose(rows_v):
            """Place every part of picture rows_v (the full one or a hidden-zone variant) at its offset."""
            out = [bytearray(NW * 4) for _ in range(NH)]
            for i, pc in enumerate(pcs):
                dx = int(round((offs[i][0] - c0[0]) * sx)); dy = int(round((offs[i][1] - c0[1]) * sy))
                for y in range(pc['y0'], pc['y1']):
                    ny = y + dy
                    if not 0 <= ny < NH:
                        continue
                    for x in range(pc['x0'], pc['x1']):
                        if lab[y // 2][x // 2] == pc['label']:
                            nx = x + dx
                            if 0 <= nx < NW:
                                out[ny][nx * 4:nx * 4 + 4] = rows_v[y][x * 4:x * 4 + 4]
            w_, h_ = NW, NH
            # a picture with parts far apart is mostly empty and can get huge: halve it if needed
            # (still more than one pixel per map unit)
            while max(w_, h_) > MAX_PICTURE:
                w2, h2 = w_ // 2, h_ // 2
                half = [bytearray(w2 * 4) for _ in range(h2)]
                for y in range(h2):
                    for x in range(w2):
                        for sy_, sx_ in ((0, 0), (0, 1), (1, 0), (1, 1)):   # keep any non-empty pixel of the 2x2 block
                            px = out[y * 2 + sy_][(x * 2 + sx_) * 4:(x * 2 + sx_) * 4 + 4]
                            if px[3]:
                                half[y][x * 4:x * 4 + 4] = px
                                break
                out, w_, h_ = half, w2, h2
            return out, w_, h_

        out, FW, FH = compose(rows)
        write_png(os.path.join(dst, rid + '.png'), FW, FH, out)
        for f in os.listdir(src):                      # hidden-zone variants: same parts, same offsets
            if f.startswith(rid + '__m') and f.endswith('.png'):
                vw, vh, vrows = read_png(os.path.join(src, f))
                vout, _, _ = compose(vrows)
                write_png(os.path.join(dst, f), FW, FH, vout)
        NW, NH = FW, FH
        split[rid] = dict(pinfo=(W, H, lab, pcs), offs=offs, c0=c0, mw=c1[0] - c0[0], mh=c1[1] - c0[1],
                          w=NW, h=NH, sx=sx, sy=sy)
    # rooms.lua: new places; split rooms also get their parts (for the player marker)
    text = open(os.path.join(src, 'rooms.lua'), encoding='utf-8').read()

    def repl(m):
        rid = m.group(1)
        if rid not in new:
            return m.group(0)
        x, y = new[rid]
        if rid in split:
            sp = split[rid]
            W, H, lab, pcs = sp['pinfo']
            parts = ', '.join(
                f'{{ x0 = {pc["x0"] / sp["sx"]:.1f}, y0 = {pc["y0"] / sp["sy"]:.1f}, x1 = {pc["x1"] / sp["sx"]:.1f}, '
                f'y1 = {pc["y1"] / sp["sy"]:.1f}, sx = {sp["offs"][i][0] - sp["c0"][0]:.1f}, sy = {sp["offs"][i][1] - sp["c0"][1]:.1f} }}'
                for i, pc in enumerate(pcs))
            return (f'{rid} = {{ w = {sp["w"]}, h = {sp["h"]}, x = {x + sp["c0"][0]:.1f}, y = {y + sp["c0"][1]:.1f}, '
                    f'mw = {sp["mw"]:.1f}, mh = {sp["mh"]:.1f}, omw = {m.group(4)}, omh = {m.group(5)}, pieces = {{ {parts} }}, '
                    f'cell = {CELL:g}, cells = "{part_cells(sp)}",')
        return f'{rid} = {{ w = {m.group(2)}, h = {m.group(3)}, x = {x:.1f}, y = {y:.1f}, mw = {m.group(4)}, mh = {m.group(5)},'
    text = re.sub(r'(\w+) = \{ w = (\d+), h = (\d+), x = [\d.-]+, y = [\d.-]+, mw = ([\d.]+), mh = ([\d.]+),', repl, text)
    text = text.replace('-- generated by tools/export_mod.py', f'-- generated by tools/export_mod.py, rooms moved by hand (apply_layout.py, base {base})', 1)
    open(os.path.join(dst, 'rooms.lua'), 'w', encoding='utf-8').write(text)
    # links.lua: same anchors in the rooms, new room positions
    lines = [f'-- links re-drawn by tools/apply_layout.py for hand-made layout (base {base})',
             '-- x,y: centre on the map, len: length, angle: degrees (A end -> B end)', 'return {']
    def end(rid, mx, my, moved=None):
        """Map point of a link end: room place + anchor (+ offset of the part it sits in).
        moved: the anchor the user dragged the end to in the editor (same room, same part)."""
        px, py = new.get(rid, (rooms[rid]['x'], rooms[rid]['y']))
        if rid in split:
            sp = split[rid]
            i = piece_at(sp['pinfo'], rooms[rid], mx, my)
            px, py = px + sp['offs'][i][0], py + sp['offs'][i][1]
        if moved:
            mx, my = float(moved[0]), float(moved[1])
        return px + mx, py + my
    ends_moved = layout.get('links') or {}
    for l in links:
        over = ends_moved.get(l['id'], {})
        x1, y1 = end(l['a'], l['ax'], l['ay'], over.get('a'))
        x2, y2 = end(l['b'], l['bx'], l['by'], over.get('b'))
        dx, dy = x2 - x1, y2 - y1
        length = max(math.hypot(dx, dy), 6.0)
        angle = math.degrees(math.atan2(dy, dx)) if (dx or dy) else 0.0
        lines.append(f'  ["{l["id"]}"] = {{ x = {(x1 + x2) / 2:.1f}, y = {(y1 + y2) / 2:.1f}, len = {length:.1f}, angle = {angle:.1f} }},')
    lines.append('}')
    open(os.path.join(dst, 'links.lua'), 'w', encoding='utf-8').write('\n'.join(lines) + '\n')
    # lines the user bent by hand in the editor: route_links.py uses them instead of its own way
    routes = layout.get('routes') or {}
    mpath = os.path.join(dst, 'manual_routes.json')
    if routes:
        json.dump(routes, open(mpath, 'w', encoding='utf-8'))
    elif os.path.exists(mpath):
        os.remove(mpath)
    write_info(dst_ver, name, f'hand layout on top of {base}',
               f'{desc} (пересунуто кімнат: {moved}, кінців переходів: {sum(len(v) for v in ends_moved.values())})')
    overview(dst_ver)
    print(f'{name}: {moved} rooms moved, saved to {dst_ver}')


if __name__ == '__main__':
    main()
