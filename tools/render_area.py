"""Render a whole area (all rooms of one AreaMaps folder) as one map, in two versions.

Usage: python -I render_area.py Church [OUT_DIR]
Writes <OUT_DIR>/<Area>_full.svg and <OUT_DIR>/<Area>_no_secrets.svg

Placement: rooms joined by a walk-through edge are stitched at the doorway;
rooms joined by a door, or only one-way, are placed like on the in-game map.
"""
import glob
import os
import re
import sys
from collections import deque

sys.path.insert(0, os.path.dirname(__file__))
from render_room import CELL, collect, walkable_grid, hide_secrets, svg_room  # noqa: E402
from render_multi import travel_info, map_rect, clamp_w, clamp_box, room_id, PAK  # noqa: E402

GAP = 300  # world units between rooms joined by a door
COARSE = 250.0  # world units per cell when checking whether two rooms overlap
CLASH_CELLS = 3  # rooms may share a few cells at a doorway seam
W_EDGE, W_DOOR = 8.0, 1.0  # weight of walk-through edges vs doors / one-way links
W_VERT = 24.0  # shafts / elevators: keep them straight above anything else
RELAX_STEPS = 300
PUSH = 150.0  # world units two overlapping rooms move apart per relaxation step
SHAFT_SNAP = 900.0  # an elevator this close to the arrival spot is taken as the shaft
PARENT_OVERLAP = 12  # cells a room may share with the room it is stitched to (the shaft seam)

# Layout rules, switchable so older map versions can be rebuilt exactly (env DM_RULES, comma list):
#   shafts   - vertical exits lined up on the shaft / elevator (v11)
#   seam     - a room may overlap the room it is stitched to at the seam (v11)
#   seamcap  - ... but only by PARENT_OVERLAP cells (v12)
#   axis     - a clashing room first slides along its stitch (v11)
#   doorz    - a side exit's line ends at the height where you appear coming in (v21, links only)
ALL_RULES = 'shafts,seam,seamcap,axis,doorz'
RULES = {x for x in os.environ.get('DM_RULES', ALL_RULES).split(',') if x}
_PTS = {}
from pak import Pak  # noqa: E402
from locres import parse  # noqa: E402

AREAS = r'D:\Ender Lilies modding\extracted\EnderLilies\Content\_Zenith\Maps\AreaMaps'


def all_rooms():
    """Folder names of every room the game's map knows about (DT_GameMapData rows)."""
    from gamemap import game_map_rows
    return sorted(v['World'].split('/')[6] for v in game_map_rows().values())


def area_rooms(area):
    return [r for r in all_rooms() if r.split('_')[0] == area]


_INFO, _RECT = {}, {}


def info_of(r):
    if r not in _INFO:
        _INFO[r] = travel_info(r)
    return _INFO[r]


def rect_of(r):
    if r not in _RECT:
        _RECT[r] = map_rect(r)
    return _RECT[r]


def room_points(r):
    """Centres of the room's walkable area on a coarse grid (room coordinates, COARSE units)."""
    if r not in _PTS:
        d = collect(r)
        walk, (y0, z0, w, h) = walkable_grid(d)
        pts = set()
        for j in range(h):
            for i in range(w):
                if walk[j][i]:
                    pts.add((int((y0 + (i + 0.5) * CELL) // COARSE), int((z0 + (j + 0.5) * CELL) // COARSE)))
        if not pts:
            b = clamp_box(r)
            pts.add((int(((b[0] + b[2]) / 2) // COARSE), int(((b[1] + b[3]) / 2) // COARSE)))
        _PTS[r] = sorted(pts)
    return _PTS[r]


def room_box(r):
    pts = room_points(r)
    return (min(p[0] for p in pts) * COARSE, min(p[1] for p in pts) * COARSE,
            (max(p[0] for p in pts) + 1) * COARSE, (max(p[1] for p in pts) + 1) * COARSE)


def anchor(r, other):
    """Where in r the connection to `other` is: r's exit, else the spot you arrive at from other."""
    ex = info_of(r)[0].get(room_id(other))
    if ex:
        return (ex[0], ex[1])
    oex = info_of(other)[0].get(room_id(r))
    if oex and info_of(r)[1].get(oex[2]):
        return info_of(r)[1][oex[2]]
    b = room_box(r)
    return ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)


def shaft_y(r, other):
    """Horizontal position of the shaft in room r that leads to `other` (floor/ceiling exit).

    The exit volumes are often much wider than the shaft and off-centre, so prefer an elevator
    next to the spot where you arrive from `other`, then that spot itself, then the volume.
    """
    oex = info_of(other)[0].get(room_id(r))
    start = info_of(r)[1].get(oex[2]) if oex else None
    ex = info_of(r)[0].get(room_id(other))
    ref = start[0] if start else (ex[0] if ex else None)
    if ref is None:
        return None
    lifts = [m[1] for m in collect(r)['markers'] if m[0] == 'elevator']
    if lifts:
        near = min(lifts, key=lambda y: abs(y - ref))
        if abs(near - ref) <= SHAFT_SNAP:
            return near
    return ref


def link_rel(a, b):
    """(offset of room b relative to room a, weight, rigid?) for a connected pair, else None.

    Walk-through edges (travel volumes on both sides) are stitched exactly at the doorway.
    Doors and one-way links put b next to a: on the side where a's opening is, or for a
    door / one-way arrival on the side where the stock map has b.
    """
    ea = info_of(a)[0].get(room_id(b))
    eb = info_of(b)[0].get(room_id(a))
    if not ea and not eb:
        return None
    if ea and eb and ea[3] and eb[3]:
        dy = ea[0] - eb[0]
        if ea[4]:
            dz = ea[1] - eb[1]           # floor/ceiling: the openings line up vertically
            if 'shafts' not in RULES:
                return (dy, dz), W_EDGE, True
            ya, yb = shaft_y(a, b), shaft_y(b, a)
            if ya is not None and yb is not None:
                dy = ya - yb             # ... and the shafts / elevators form one straight line
            return (dy, dz), W_VERT, True
        sb = info_of(b)[1].get(ea[2]); sa = info_of(a)[1].get(eb[2])
        dz = (sa[1] - sb[1]) if sa and sb else ea[1] - eb[1]
        return (dy, dz), W_EDGE, True
    pa, pb = anchor(a, b), anchor(b, a)
    A, B = room_box(a), room_box(b)
    if ea and ea[3] and ea[4]:
        side = 'top' if pa[1] > (A[1] + A[3]) / 2 else 'bottom'
    elif ea and ea[3]:
        side = 'right' if pa[0] > (A[0] + A[2]) / 2 else 'left'
    else:
        (ra, _), (rb, _) = rect_of(a), rect_of(b)
        mdx = (rb[0] + rb[2] / 2) - (ra[0] + ra[2] / 2)
        mdy = (rb[1] + rb[3] / 2) - (ra[1] + ra[3] / 2)
        if abs(mdx) / max(ra[2], 1) >= abs(mdy) / max(ra[3], 1):
            side = 'right' if mdx >= 0 else 'left'
        else:
            side = 'bottom' if mdy > 0 else 'top'
    if side == 'right':
        d = (A[2] + GAP - B[0], pa[1] - pb[1])
    elif side == 'left':
        d = (A[0] - GAP - B[2], pa[1] - pb[1])
    elif side == 'top':
        d = (pa[0] - pb[0], A[3] + GAP - B[1])
    else:
        d = (pa[0] - pb[0], A[1] - GAP - B[3])
    return d, W_DOOR, False


def place(rooms):
    """Lay out the rooms of one area, "best stitch first".

    Every next room is placed exactly by one of its links to already placed rooms: the one
    that doesn't cover another room, preferring walk-through edges, and among those the one
    that disagrees least with the room's other placed neighbours. The game's rooms don't
    tile one plane (loops don't close), so the leftover mismatch shows up as a longer link
    line in a few places instead of rooms on top of each other.
    """
    rects = {r: rect_of(r) for r in rooms}
    points = room_points

    # ---- greedy "best stitch first" placement
    rel = {r: {} for r in rooms}      # rel[a][b] = (offset of b relative to a, weight, rigid?)
    for i, a in enumerate(rooms):
        for b in rooms[i + 1:]:
            ab = link_rel(a, b)
            ba = link_rel(b, a)
            if ab and ba:
                # both directions known: use the rigid one if any, else a's view
                pick = ab if ab[2] or not ba[2] else ((-ba[0][0], -ba[0][1]), ba[1], ba[2])
            else:
                pick = ab or ((-ba[0][0], -ba[0][1]), ba[1], ba[2]) if (ab or ba) else None
            if pick:
                rel[a][b] = pick
                rel[b][a] = ((-pick[0][0], -pick[0][1]), pick[1], pick[2])
    cellset = {r: set(points(r)) for r in rooms}
    occ = {}

    def clash(r, pos, ignore=None):
        """Does r at pos cover another room? Cells of `ignore` (the room it is stitched to) don't count:
        rooms joined by a shaft share the shaft's cells at the seam."""
        if 'seam' not in RULES:
            ignore = None
        sy, sz = int(round(pos[0] / COARSE)), int(round(pos[1] / COARSE))
        n = n_parent = 0
        cap = PARENT_OVERLAP if 'seamcap' in RULES else 10 ** 9
        for c in cellset[r]:
            o = occ.get((c[0] + sy, c[1] + sz))
            if o is None:
                continue
            if o == ignore and n_parent < cap:
                n_parent += 1
                continue
            n += 1
            if n > CLASH_CELLS:
                return True
        return False

    def settle(r, pos):
        P[r] = pos
        sy, sz = int(round(pos[0] / COARSE)), int(round(pos[1] / COARSE))
        for c in cellset[r]:
            occ[(c[0] + sy, c[1] + sz)] = r

    P = {}
    nudged = []
    root = max(rooms, key=lambda r: (sum(1 for x in rel[r].values() if x[2]), len(cellset[r])))
    settle(root, (0.0, 0.0))
    while len(P) < len(rooms):
        best = None
        for r in rooms:
            if r in P:
                continue
            placed_nb = [q for q in rel[r] if q in P]
            for q in placed_nb:
                d, w, is_rigid = rel[q][r]
                pos = (P[q][0] + d[0], P[q][1] + d[1])
                err = 0.0
                for q2 in placed_nb:
                    d2, w2, _ = rel[q2][r]
                    err += w2 * ((P[q2][0] + d2[0] - pos[0]) ** 2 + (P[q2][1] + d2[1] - pos[1]) ** 2) ** 0.5
                key = (clash(r, pos, q), not is_rigid, err, -len(placed_nb))
                if best is None or key < best[0]:
                    best = (key, r, pos, q, d)
        if best is None:
            # nothing linked to the placed rooms: put the next room where the stock map has it
            r = next(x for x in rooms if x not in P)
            (ra, ca), (rb, cb) = rects[root], rects[r]
            k = (clamp_w(root) / ra[2] + clamp_w(r) / rb[2]) / 2
            pos = (P[root][0] + ca[0] + k * ((rb[0] + rb[2] / 2) - (ra[0] + ra[2] / 2)) - cb[0],
                   P[root][1] + ca[1] - k * ((rb[1] + rb[3] / 2) - (ra[1] + ra[3] / 2)) - cb[1])
            best = ((clash(r, pos),), r, pos, None, (0.0, 0.0))
        _, r, pos, parent, d = best
        if clash(r, pos, parent) and 'axis' in RULES:
            # first slide along the stitch (a shaft keeps its line, a side exit its floor height)
            vertical = abs(d[1]) > abs(d[0])
            hit = None
            for k in range(1, 120):
                hit = None
                for sgn in (1, -1):
                    cand = (pos[0], pos[1] + sgn * k * COARSE) if vertical else (pos[0] + sgn * k * COARSE, pos[1])
                    if not clash(r, cand, parent):
                        hit = cand
                        break
                if hit:
                    break
            if hit:
                pos = hit
                nudged.append(r)
        if clash(r, pos, parent):
            for ring in range(1, 400):
                hit = None
                for dy, dz in ([(dx, ring) for dx in range(-ring, ring + 1)] + [(dx, -ring) for dx in range(-ring, ring + 1)] +
                               [(ring, d) for d in range(-ring + 1, ring)] + [(-ring, d) for d in range(-ring + 1, ring)]):
                    cand = (pos[0] + dy * COARSE, pos[1] + dz * COARSE)
                    if not clash(r, cand, parent):
                        hit = cand
                        break
                if hit:
                    pos = hit
                    nudged.append(r)
                    break
        settle(r, pos)
    place.nudged = nudged
    place.clusters = 0
    return P


STYLE = ('<style>'
         'text{font-family:Segoe UI,Arial,sans-serif;fill:#cfd8e6}'
         '.h{font-size:22px;font-weight:600}.lbl{font-size:12px;fill:#9fb3cc}'
         '.an{font-size:30px;font-weight:700;fill:#f2d48a;paint-order:stroke;stroke:#121a26;stroke-width:6px}'
         '.rn{font-size:13px;font-weight:600;fill:#ffffff;paint-order:stroke;stroke:#121a26;stroke-width:4px}'
         '.exit{font-size:12px;fill:#f2d48a;font-weight:600}'
         '.air{fill:#2b3d57}.sair{fill:#4a3a6b}'
         '.edge{stroke:#e8eef7;stroke-width:1.6;fill:none;stroke-linecap:square}'
         '.plat{stroke:#9fd0ff;stroke-width:2.5}'
         '.lift{stroke:#7fe0b0;stroke-width:2;stroke-dasharray:6 4}'
         '.item{fill:#ffd35a}.door{fill:#ff8a7a}.rest{fill:#7fe0b0}.boss{fill:#e0505a;stroke:#fff;stroke-width:1.5}'
         '</style>')

LEGEND = ('<tspan fill="#7fe0b0">◆ точка відпочинку</tspan>   <tspan fill="#e0505a">● бос</tspan>   '
          '<tspan fill="#ffd35a">● предмет</tspan>   <tspan fill="#ff8a7a">▮ двері / замок</tspan>   '
          '<tspan fill="#9fd0ff">━ платформа</tspan>   <tspan fill="#7fe0b0">┆ ліфт</tspan>   '
          '<tspan fill="#f2d48a">➜ перехід в іншу область</tspan>')


def render(area, rooms, offset, data, out_path, hidden, title, names, scale=0.045, named_only=False,
           area_labels=()):
    gy0 = min(offset[r][0] + data[r][2][0] for r in rooms)
    gy1 = max(offset[r][0] + data[r][2][0] + data[r][2][2] * CELL for r in rooms)
    gz0 = min(offset[r][1] + data[r][2][1] for r in rooms)
    gz1 = max(offset[r][1] + data[r][2][1] + data[r][2][3] * CELL for r in rooms)
    W = int((gy1 - gy0) * scale + 40)
    H = int((gz1 - gz0) * scale + 120)
    OX, OY = 20, 60
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">', STYLE,
             f'<rect width="{W}" height="{H}" fill="#121a26"/>',
             f'<text x="20" y="36" class="h">{title}</text>']
    labels = []
    for r in rooms:
        d, walk, frame = data[r]
        d = dict(d)
        if hidden:
            walk = hide_secrets(d, walk, frame)
        # only show exits that lead out of this area
        d['hide_exits'] = {room_id(o) for o in rooms}
        y0, z0, w, h = frame
        dy, dz = offset[r]
        ox = OX + (y0 + dy - gy0) * scale
        oy = OY + (gz1 - dz - z0 - h * CELL) * scale
        parts += svg_room(r, d, walk, frame, ox, oy, scale)
        cells = [(i, j) for j in range(h) for i in range(w) if walk[j][i]]
        if cells:
            ci = sum(c[0] for c in cells) / len(cells)
            cj = max(c[1] for c in cells)
            lx = ox + (ci + 0.5) * CELL * scale
            ly = oy + (h - cj - 1) * CELL * scale - 6
            nm = names.get(room_id(r))
            if named_only and not nm:
                continue
            labels.append(f'<text x="{lx:.0f}" y="{ly:.0f}" class="rn" text-anchor="middle">'
                          f'{r.split("_")[1]}{" · " + nm if nm else ""}</text>')
    parts += labels  # on top of all rooms
    for text, wy, wz in area_labels:  # big area names (world coordinates)
        parts.append(f'<text x="{OX + (wy - gy0) * scale:.0f}" y="{OY + (gz1 - wz) * scale - 10:.0f}" '
                     f'class="an" text-anchor="middle">{text}</text>')
    parts.append(f'<text x="20" y="{H - 16}" class="lbl">{LEGEND}</text>')
    parts.append('</svg>')
    with open(out_path, 'w', encoding='utf-8') as f:
        f.write('\n'.join(parts))


def main():
    area = sys.argv[1] if len(sys.argv) > 1 else 'Church'
    out_dir = sys.argv[2] if len(sys.argv) > 2 else r'D:\Ender Lilies modding\preview'
    if area == 'all':
        for a in sorted({r.split('_')[0] for r in all_rooms()}):
            sys.argv[1:2] = [a]
            main()
        return
    loc = parse(Pak(PAK).read('../../../EnderLilies/Content/Localization/StringTables/en-US/StringTables.locres'))
    names = loc.get('ST_GameMap', {})
    area_name = loc.get('ST_AreaNames', {}).get('area_' + area.lower(), area)

    rooms = area_rooms(area)
    offset = place(rooms)
    data = {}
    for r in rooms:
        d = collect(r)
        walk, frame = walkable_grid(d)
        data[r] = (d, walk, frame)
    os.makedirs(out_dir, exist_ok=True)
    full = os.path.join(out_dir, f'{area}_full.svg')
    nosec = os.path.join(out_dir, f'{area}_no_secrets.svg')
    render(area, rooms, offset, data, full, False, f'{area_name} — повна карта (з прихованими зонами)', names)
    render(area, rooms, offset, data, nosec, True, f'{area_name} — без прихованих зон', names)
    print(f'{len(rooms)} rooms:', ', '.join(rooms))
    print('->', full, nosec)


if __name__ == '__main__':
    main()
