"""Build a stand-alone HTML map editor from a saved map version.

Usage: python -I make_editor.py VERSION [OUT.html] [--layout=LAYOUT.json]
       (default OUT: D:\\Ender Lilies modding\\editor\\map_editor.html)
       --layout: open with that saved layout (rooms, parts, moved link ends, bent lines) instead of VERSION's own
       --routes=BUILT_VERSION: show the automatic bends of the lines as that version has them

The page embeds the room pictures, positions and link anchors. In the browser you drag rooms
around and press "Зберегти розкладку": that downloads ender_lilies_layout.json, which
apply_layout.py turns into a new map version.
"""
import base64
import json
import math
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from pak import Pak  # noqa: E402
from locres import parse  # noqa: E402
from render_multi import PAK  # noqa: E402
from pieces import read_png, find_pieces, piece_rows  # noqa: E402
from clean_pictures import load as load_cleanup, clean_rows  # noqa: E402
from export_png import write_png  # noqa: E402
import tempfile  # noqa: E402

ROOT = os.path.dirname(HERE)


def read_version(rooms_dir):
    rows = re.findall(r'(\w+) = \{ w = (\d+), h = (\d+), x = ([\d.-]+), y = ([\d.-]+), mw = ([\d.]+), mh = ([\d.]+)',
                      open(os.path.join(rooms_dir, 'rooms.lua'), encoding='utf-8').read())
    links = re.findall(r'\["([^"]+)"\] = \{ x = ([\d.-]+), y = ([\d.-]+), len = ([\d.]+), angle = ([\d.-]+)',
                       open(os.path.join(rooms_dir, 'links.lua'), encoding='utf-8').read())
    rooms = {r[0]: dict(x=float(r[3]), y=float(r[4]), w=float(r[5]), h=float(r[6])) for r in rows}
    out_links = []
    for name, x, y, ln, ang in links:
        parts = name.split('-')
        a, b = parts[1], parts[2]
        if a not in rooms or b not in rooms:
            continue
        x, y, ln, an = float(x), float(y), float(ln), math.radians(float(ang))
        x1, y1 = x - math.cos(an) * ln / 2, y - math.sin(an) * ln / 2
        x2, y2 = x + math.cos(an) * ln / 2, y + math.sin(an) * ln / 2
        out_links.append(dict(id=name, a=a, b=b,
                              ax=round(x1 - rooms[a]['x'], 2), ay=round(y1 - rooms[a]['y'], 2),
                              bx=round(x2 - rooms[b]['x'], 2), by=round(y2 - rooms[b]['y'], 2)))
    return rooms, out_links


def piece_at(pinfo, room, mx, my):
    """Index of the piece under the map point (mx, my) of a room (relative to its top-left)."""
    W, H, lab, pcs = pinfo
    px, py = mx / room['w'] * W, my / room['h'] * H
    j, i = int(py) // 2, int(px) // 2
    if 0 <= j < len(lab) and 0 <= i < len(lab[0]) and lab[j][i] >= 0:
        return lab[j][i]

    def dist(pc):
        dx = max(pc['x0'] - px, 0, px - pc['x1']); dy = max(pc['y0'] - py, 0, py - pc['y1'])
        return dx * dx + dy * dy
    return min(range(len(pcs)), key=lambda k: dist(pcs[k]))


def main():
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    layout = next((a.split('=', 1)[1] for a in sys.argv[1:] if a.startswith('--layout=')), None)
    version = args[0]
    out = args[1] if len(args) > 1 else os.path.join(ROOT, 'editor', 'map_editor.html')
    rooms_dir = os.path.join(ROOT, 'mod', 'versions', version, 'rooms')
    rooms, links = read_version(rooms_dir)
    loc = parse(Pak(PAK).read('../../../EnderLilies/Content/Localization/StringTables/en-US/StringTables.locres'))
    room_names, area_names = loc.get('ST_GameMap', {}), loc.get('ST_AreaNames', {})
    data = dict(version=version, rooms=[], links=links)
    if layout:
        lay = json.load(open(layout, encoding='utf-8'))
        data['start'] = dict(rooms=lay.get('rooms', {}), pieces=lay.get('pieces', {}), links=lay.get('links', {}),
                             routes=lay.get('routes', {}))
    # the automatic bends of the lines, from a built version (its map may have been moved: undo that)
    routes_from = next((a.split('=', 1)[1] for a in sys.argv[1:] if a.startswith('--routes=')), None)
    if routes_from:
        rdir = os.path.join(ROOT, 'mod', 'versions', routes_from, 'rooms')
        sx = sy = 0.0
        sp = os.path.join(rdir, 'shift.lua')
        if os.path.exists(sp):
            m = re.search(r'x = ([\d.-]+), y = ([\d.-]+)', open(sp, encoding='utf-8').read())
            sx, sy = float(m[1]), float(m[2])
        bends = {}
        for line in open(os.path.join(rdir, 'links.lua'), encoding='utf-8'):
            m = re.search(r'\["([^"]+)"\].*bends = \{ ([^}]*) \}', line)
            if not m or 'manual = true' in line:
                continue                 # the user's own bends come with the layout, not as automatic ones
            v = [float(t) for t in m[2].split(',')] if m[2].strip() else []
            bends[m[1]] = [[round(v[k] - sx, 1), round(v[k + 1] - sy, 1)] for k in range(0, len(v), 2)]
        data['bends'] = bends
    cleanup = load_cleanup()
    piece_of = {}   # rid -> (W, H, label grid, pieces)
    for rid, r in sorted(rooms.items()):
        area = rid.split('_')[1]
        path = os.path.join(rooms_dir, rid + '.png')
        if rid in cleanup:                      # the same artifacts erased as in the game's pictures
            cw_, ch_, crows = read_png(path)
            if clean_rows(cleanup[rid], cw_, ch_, crows):
                path = os.path.join(tempfile.gettempdir(), 'el_clean.png')
                write_png(path, cw_, ch_, crows)
        img = base64.b64encode(open(path, 'rb').read()).decode()
        entry = dict(id=rid, name=room_names.get(rid, ''), area=area_names.get('area_' + area, area),
                     x=round(r['x'], 1), y=round(r['y'], 1), w=round(r['w'], 1), h=round(r['h'], 1),
                     img='data:image/png;base64,' + img)
        W, H, rows = read_png(path)
        pcs, lab = find_pieces(W, H, rows)
        if pcs:
            piece_of[rid] = (W, H, lab, pcs)
            entry['pieces'] = []
            for pc in pcs:
                tmp = os.path.join(tempfile.gettempdir(), 'el_piece.png')
                write_png(tmp, pc['x1'] - pc['x0'], pc['y1'] - pc['y0'], piece_rows(W, H, rows, lab, pc))
                entry['pieces'].append(dict(
                    img='data:image/png;base64,' + base64.b64encode(open(tmp, 'rb').read()).decode(),
                    x=round(pc['x0'] / W * r['w'], 2), y=round(pc['y0'] / H * r['h'], 2),
                    w=round((pc['x1'] - pc['x0']) / W * r['w'], 2), h=round((pc['y1'] - pc['y0']) / H * r['h'], 2)))
        data['rooms'].append(entry)
    # which piece each link end sits in
    for l in links:
        for end, rid, ax, ay in (('ap', l['a'], l['ax'], l['ay']), ('bp', l['b'], l['bx'], l['by'])):
            if rid in piece_of:
                l[end] = piece_at(piece_of[rid], rooms[rid], ax, ay)
    html = open(os.path.join(HERE, 'map_editor_template.html'), encoding='utf-8').read()
    html = html.replace('/*__DATA__*/null', json.dumps(data, ensure_ascii=False))
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, 'w', encoding='utf-8') as f:
        f.write(html)
    print(out, f'{os.path.getsize(out) / 1e6:.1f} MB', len(data['rooms']), 'rooms', len(links), 'links')


if __name__ == '__main__':
    main()
