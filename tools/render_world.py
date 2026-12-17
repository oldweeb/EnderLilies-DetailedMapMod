"""Render the whole game as one map (full + without hidden areas).

Usage: python -I render_world.py [OUT_DIR]

Each area is laid out on its own (render_area.place: rooms stitched at their doorways),
then the areas are joined the same way, by the links between them.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
from render_area import place, all_rooms, render, room_points, link_rel, COARSE  # noqa: E402
from render_room import CELL, collect, walkable_grid  # noqa: E402
from render_multi import map_rect, clamp_box, clamp_w, room_id, PAK  # noqa: E402
from pak import Pak  # noqa: E402
from locres import parse  # noqa: E402

WORLD_COARSE = 1000.0   # world units per cell when checking area overlap
SCALE = 0.02            # svg px per world unit for the whole-world picture


def world_layout():
    """Place every room of the game: (rooms, areas, data, offset per room).

    Each area is laid out on its own (render_area.place). Then the areas are placed one by
    one like the rooms inside an area: exactly by one of the links to an already placed area
    (the one that covers nothing and disagrees least with the area's other links). Areas
    with no link at all fall back to where the stock map has them.
    """
    rooms = all_rooms()
    areas = sorted({r.split('_')[0] for r in rooms})
    by_area = {a: [r for r in rooms if r.startswith(a + '_')] for a in areas}
    ks = [clamp_w(r) / map_rect(r)[0][2] for r in rooms if map_rect(r)[0][2] > 0]
    K = sorted(ks)[len(ks) // 2]  # world units per stock-map pixel

    data = {}
    for r in rooms:
        d = collect(r)
        walk, frame = walkable_grid(d)
        data[r] = (d, walk, frame)

    local = {}
    for a in areas:
        local.update(place(by_area[a]))

    # coarse occupancy of each area (area coordinates)
    area_pts = {}
    for a in areas:
        pts = set()
        for r in by_area[a]:
            oy, oz = local[r]
            sy, sz = int(round(oy / COARSE)), int(round(oz / COARSE))
            for c in room_points(r):
                pts.add((c[0] + sy, c[1] + sz))
        area_pts[a] = pts

    # links between areas: (room in A, room in B, offset of B's room relative to A's room, weight)
    cross = {}
    for i, a in enumerate(areas):
        for b in areas[i + 1:]:
            for ra in by_area[a]:
                for rb in by_area[b]:
                    rel = link_rel(ra, rb) or (lambda x: x and ((-x[0][0], -x[0][1]), x[1], x[2]))(link_rel(rb, ra))
                    if rel:
                        cross.setdefault((a, b), []).append((ra, rb, rel[0], rel[1]))

    def place_areas(first):
        occupied = set()
        T = {}

        def clash(a, t):
            sy, sz = int(round(t[0] / COARSE)), int(round(t[1] / COARSE))
            n = 0
            for c in area_pts[a]:
                if (c[0] + sy, c[1] + sz) in occupied:
                    n += 1
                    if n > 6:
                        return True
            return False

        def settle(a, t):
            T[a] = t
            sy, sz = int(round(t[0] / COARSE)), int(round(t[1] / COARSE))
            occupied.update((c[0] + sy, c[1] + sz) for c in area_pts[a])

        def links_of(a):
            """(placed room, room in a, offset of a's room relative to the placed one, weight)."""
            out = []
            for (x, y), ls in cross.items():
                if x == a and y in T:
                    out += [(rb, ra, (-d[0], -d[1]), w) for ra, rb, d, w in ls]
                elif y == a and x in T:
                    out += [(ra, rb, d, w) for ra, rb, d, w in ls]
            return out

        settle(first, (0.0, 0.0))
        while len(T) < len(areas):
            pending = [a for a in areas if a not in T]
            best = None
            for a in pending:
                ls = links_of(a)
                for pr, r, d, w in ls:
                    pa = T[pr.split('_')[0]]
                    t = (pa[0] + local[pr][0] + d[0] - local[r][0], pa[1] + local[pr][1] + d[1] - local[r][1])
                    err = 0.0
                    for pr2, r2, d2, w2 in ls:
                        pa2 = T[pr2.split('_')[0]]
                        t2 = (pa2[0] + local[pr2][0] + d2[0] - local[r2][0], pa2[1] + local[pr2][1] + d2[1] - local[r2][1])
                        err += w2 * ((t2[0] - t[0]) ** 2 + (t2[1] - t[1]) ** 2) ** 0.5
                    key = (clash(a, t), -len({x[0].split('_')[0] for x in ls}), err)
                    if best is None or key < best[0]:
                        best = (key, a, t)
            if best is None:
                # no link to anything placed: put it where the stock map has it relative to the first area
                a = max(pending, key=lambda x: len(by_area[x]))
                dys, dzs = [], []
                for r in by_area[a] + by_area[first]:
                    (mx, my, mw, mh), _ = map_rect(r)
                    bx = clamp_box(r)
                    cy = (bx[0] + bx[2]) / 2 + local[r][0]
                    cz = (bx[1] + bx[3]) / 2 + local[r][1]
                    (dys if r in by_area[a] else dzs).append((K * (mx + mw / 2) - cy, -K * (my + mh / 2) - cz))
                ta = (sum(x[0] for x in dys) / len(dys), sum(x[1] for x in dys) / len(dys))
                tf = (sum(x[0] for x in dzs) / len(dzs), sum(x[1] for x in dzs) / len(dzs))
                best = (None, a, (T[first][0] + ta[0] - tf[0], T[first][1] + ta[1] - tf[1]))
            _, a, t = best
            if clash(a, t):
                step = 2 * COARSE
                for ring in range(1, 600):
                    hit = None
                    for dy, dz in ([(dx, ring) for dx in range(-ring, ring + 1)] + [(dx, -ring) for dx in range(-ring, ring + 1)] +
                                   [(ring, q) for q in range(-ring + 1, ring)] + [(-ring, q) for q in range(-ring + 1, ring)]):
                        cand = (t[0] + dy * step, t[1] + dz * step)
                        if not clash(a, cand):
                            hit = cand
                            break
                    if hit:
                        t = hit
                        break
            settle(a, t)
        # score: how far every cross-area link is from its wanted offset
        score = 0.0
        for (x, y), ls in cross.items():
            for ra, rb, d, w in ls:
                ay = T[x][0] + local[ra][0]; az = T[x][1] + local[ra][1]
                by = T[y][0] + local[rb][0]; bz = T[y][1] + local[rb][1]
                score += ((by - ay - d[0]) ** 2 + (bz - az - d[1]) ** 2) ** 0.5
        return T, score

    best_T, best_score, best_first = None, None, None
    for first in areas:
        Tf, sc = place_areas(first)
        if best_score is None or sc < best_score:
            best_T, best_score, best_first = Tf, sc, first
    T = best_T
    print(f'   areas joined starting from {best_first}, link mismatch {best_score:.0f}')

    offset = {r: (local[r][0] + T[r.split('_')[0]][0], local[r][1] + T[r.split('_')[0]][1]) for r in rooms}
    return rooms, areas, data, offset


def main():
    out_dir = sys.argv[1] if len(sys.argv) > 1 else r'D:\Ender Lilies modding\preview'
    loc = parse(Pak(PAK).read('../../../EnderLilies/Content/Localization/StringTables/en-US/StringTables.locres'))
    names = loc.get('ST_GameMap', {})
    area_names = loc.get('ST_AreaNames', {})

    rooms, areas, data, offset = world_layout()

    # area name labels above each area
    labels = []
    for a in areas:
        ar = [r for r in rooms if r.startswith(a + '_')]
        ys, ztop = [], []
        for r in ar:
            _, _, (y0, z0, w, h) = data[r]
            ys += [y0 + offset[r][0], y0 + w * CELL + offset[r][0]]
            ztop.append(z0 + h * CELL + offset[r][1])
        nm = area_names.get('area_' + a.lower(), a)
        labels.append((nm, (min(ys) + max(ys)) / 2, max(ztop)))

    os.makedirs(out_dir, exist_ok=True)
    full = os.path.join(out_dir, 'World_full.svg')
    nosec = os.path.join(out_dir, 'World_no_secrets.svg')
    render('World', rooms, offset, data, full, False, 'Ender Lilies — уся карта (з прихованими зонами)', names,
           scale=SCALE, named_only=True, area_labels=labels)
    render('World', rooms, offset, data, nosec, True, 'Ender Lilies — уся карта без прихованих зон', names,
           scale=SCALE, named_only=True, area_labels=labels)
    print('->', full, nosec)


if __name__ == '__main__':
    main()
