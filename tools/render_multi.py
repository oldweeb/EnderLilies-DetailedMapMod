"""Render several connected rooms side by side, stitched at their shared doorways.

Usage: python -I render_multi.py OUT.svg Church_12 Church_01 [...]
Each next room is attached to an already placed room it shares an exit with:
the exit volumes of both sides are put at the same spot, and the floors are
lined up using the player starts the exits lead to.
"""
import functools
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
from level import load_room  # noqa: E402
from render_room import CELL, collect, walkable_grid, svg_room  # noqa: E402
from pak import Pak  # noqa: E402
from locres import parse  # noqa: E402

PAK = r'D:\Ender Lilies modding\ENDER LILIES\EnderLilies\Content\Paks\EnderLilies-WindowsNoEditor.pak'


def room_id(room):
    return 'map_' + room.lower()


_LAYOUT = None


def _layout():
    global _LAYOUT
    if _LAYOUT is None:
        from uasset import Package
        p = Package(r'D:\Ender Lilies modding\extracted\EnderLilies\Content\_Zenith\UI\Map\MapLayout\MapLayout_Widget.uasset')
        _LAYOUT = (p, {e['name']: i for i, e in enumerate(p.exports)})
    return _LAYOUT


@functools.lru_cache(maxsize=None)
def clamp_box(room):
    """World box of the room's camera area; rooms without one fall back to starts/exits/solids."""
    d = collect(room)
    cl = d['clamps']
    if cl:
        return (min(c[0] for c in cl), min(c[1] for c in cl), max(c[2] for c in cl), max(c[3] for c in cl))
    pts = list(d['starts']) + [(e[0], e[1]) for e in d['exits']]
    if not pts:
        pts = [p for poly in d['solids'] for p in poly] or [(0.0, 0.0)]
    ys = [p[0] for p in pts]; zs = [p[1] for p in pts]
    return (min(ys) - 500, min(zs) - 500, max(ys) + 500, max(zs) + 500)


def clamp_w(room):
    b = clamp_box(room)
    return b[2] - b[0]


def map_rect(room):
    """((x, y, w, h) on the in-game map, (clamp centre y, z) in world)."""
    p, by = _layout()
    w = p.read_export(by[room_id(room)])
    o = p.read_export(by[w['Slot'].split('.')[-1]])['LayoutData']['Offsets']
    b = clamp_box(room)
    # values equal to UE's default slot offsets (0, 0, 100, 30) are not stored in the asset
    return (o.get('Left', 0.0), o.get('Top', 0.0), o.get('Right', 100.0), o.get('Bottom', 30.0)), ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)


def travel_info(room):
    """exits: dest -> (y, z, tag); starts: tag -> (y, z)"""
    exits, starts = {}, {}
    for a in load_room(room):
        if 'GameMapToLoad' in a.props:
            dest = (a.props.get('GameMapToLoad') or {}).get('RowName')
            ext = a.comps.get('CollisionComp', {}).get('BoxExtent', (0, 100, 150))
            exits[dest] = (a.loc[1], a.loc[2], a.props.get('PlayerStartTag'), a.cls == 'BP_WorldTravelVolume_C',
                           ext[1] >= ext[2])  # wide & flat volume = exit through floor/ceiling
        elif a.cls == 'PlayerStart':
            starts[a.props.get('PlayerStartTag', '')] = (a.loc[1], a.loc[2])
    return exits, starts


def main():
    out_path, rooms = sys.argv[1], sys.argv[2:]
    names = parse(Pak(PAK).read('../../../EnderLilies/Content/Localization/StringTables/en-US/StringTables.locres'))
    gm = names.get('ST_GameMap', {})

    info = {r: travel_info(r) for r in rooms}
    offset = {rooms[0]: (0.0, 0.0)}
    pending = rooms[1:]
    while pending:
        progress = False
        for b in list(pending):
            for a in list(offset):
                ea = info[a][0].get(room_id(b))
                eb = info[b][0].get(room_id(a))
                if not ea or not eb:
                    continue
                ay, az = offset[a]
                if ea[3] and eb[3]:
                    # walk-through edge: both exit volumes at the same place horizontally
                    dy = ay + ea[0] - eb[0]
                    # height: where you appear in B coming from A vs. where you appear in A coming from B
                    sb = info[b][1].get(ea[2]); sa = info[a][1].get(eb[2])
                    if ea[4]:
                        # floor/ceiling exit: the two openings line up vertically too
                        dz = az + ea[1] - eb[1]
                    else:
                        # side exit: line up the floors where you appear on either side
                        dz = az + (sa[1] - sb[1]) if sa and sb else az + ea[1] - eb[1]
                else:
                    # door: rooms are not adjacent in space, place B as the in-game map does
                    (ra, ca), (rb, cb) = map_rect(a), map_rect(b)
                    k = (clamp_w(a) / ra[2] + clamp_w(b) / rb[2]) / 2  # world units per map pixel
                    mdx = (rb[0] + rb[2] / 2) - (ra[0] + ra[2] / 2)
                    mdy = (rb[1] + rb[3] / 2) - (ra[1] + ra[3] / 2)
                    dy = ay + ca[0] + k * mdx - cb[0]
                    dz = az + ca[1] - k * mdy - cb[1]
                offset[b] = (dy, dz)
                pending.remove(b); progress = True
                break
        if not progress:
            raise SystemExit(f'cannot attach: {pending}')

    data = {}
    for r in rooms:
        d = collect(r)
        d['hide_exits'] = {room_id(o) for o in rooms if o != r}
        walk, frame = walkable_grid(d)
        data[r] = (d, walk, frame)

    gy0 = min(offset[r][0] + data[r][2][0] for r in rooms)
    gy1 = max(offset[r][0] + data[r][2][0] + data[r][2][2] * CELL for r in rooms)
    gz0 = min(offset[r][1] + data[r][2][1] for r in rooms)
    gz1 = max(offset[r][1] + data[r][2][1] + data[r][2][3] * CELL for r in rooms)

    W = 1400
    scale = (W - 40) / (gy1 - gy0)
    H = int((gz1 - gz0) * scale + 110)
    OX, OY = 20, 50
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">',
             '<style>'
             'text{font-family:Segoe UI,Arial,sans-serif;fill:#cfd8e6}'
             '.h{font-size:18px;font-weight:600}.lbl{font-size:12px;fill:#9fb3cc}'
             '.rn{font-size:15px;font-weight:600;fill:#ffffff}'
             '.exit{font-size:13px;fill:#f2d48a;font-weight:600}'
             '.air{fill:#2b3d57}.sair{fill:#4a3a6b}'
             '.edge{stroke:#e8eef7;stroke-width:2;fill:none;stroke-linecap:square}'
             '.plat{stroke:#9fd0ff;stroke-width:3}'
             '.lift{stroke:#7fe0b0;stroke-width:2;stroke-dasharray:6 4}'
             '.item{fill:#ffd35a}.door{fill:#ff8a7a}.rest{fill:#7fe0b0}'
             '</style>',
             f'<rect width="{W}" height="{H}" fill="#121a26"/>',
             f'<text x="20" y="30" class="h">{" + ".join(rooms)} — згенеровано з рівнів гри</text>']
    for r in rooms:
        d, walk, frame = data[r]
        y0, z0, w, h = frame
        dy, dz = offset[r]
        ox = OX + (y0 + dy - gy0) * scale
        oy = OY + (gz1 - dz - z0 - h * CELL) * scale
        parts += svg_room(r, d, walk, frame, ox, oy, scale)
        # room label at top of its walkable area
        cells = [(i, j) for j in range(h) for i in range(w) if walk[j][i]]
        if cells:
            ci = sum(c[0] for c in cells) / len(cells)
            cj = max(c[1] for c in cells)
            lx = ox + (ci + 0.5) * CELL * scale
            ly = oy + (h - cj - 1) * CELL * scale - 8
            title = r + (f' «{gm[room_id(r)]}»' if room_id(r) in gm else '')
            parts.append(f'<text x="{lx:.0f}" y="{ly:.0f}" class="rn" text-anchor="middle">{title}</text>')
    parts.append(f'<text x="20" y="{H - 14}" class="lbl">'
                 '<tspan fill="#9fd0ff">━ платформа</tspan>   <tspan fill="#c49cff">■ секретна зона</tspan>   '
                 '<tspan fill="#7fe0b0">┆ ліфт</tspan>   <tspan fill="#ffd35a">● предмет</tspan>   '
                 '<tspan fill="#ff8a7a">▮ замкнені двері</tspan>   <tspan fill="#f2d48a">➜ перехід</tspan></text>')
    parts.append('</svg>')
    with open(out_path, 'w', encoding='utf-8') as f:
        f.write('\n'.join(parts))
    print('offsets', offset, '->', out_path)


if __name__ == '__main__':
    main()
