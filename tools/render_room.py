"""Render a detailed map preview (SVG) of one room from its level geometry.

Usage: python -I render_room.py Church_12 [out.svg]

World axes: Y = horizontal (right = +Y), Z = vertical (up = +Z), X = depth (ignored).
Walkable space = cells reachable from player starts / exits without crossing solid blocks.
"""
import functools
import math
import os
import sys
from collections import deque

sys.path.insert(0, os.path.dirname(__file__))
from level import load_room, transform  # noqa: E402

CELL = 25.0  # world units per grid cell

# collision shapes in mesh space (X, Y, Z) of the two block meshes
CUBE = [(x, y, z) for x in (-50, 50) for y in (-50, 50) for z in (0, 100)]          # Cube_BottomOrigin
HALF = [(x, y, z) for x in (-50, 50) for (y, z) in ((0, 100), (0, 0), (-100, 0))]  # HalfCube (slope)

SOLID = {
    'BP_Block_1x1_C': CUBE, 'BP_Block_1x2_C': CUBE, 'BP_Block_1x4_C': CUBE, 'BP_BaseBlock_C': CUBE,
    'BP_HalfBlock_1x1_C': HALF, 'BP_BaseHalfBlock_C': HALF,
}
PLATFORM = {'BP_OneWayPlatform_C', 'BP_OneWayPlatformHalfSize_C', 'BP_Platform_3x1_C'}
# default component scale baked into some block blueprints
BP_SCALE = {'BP_Block_1x2_C': (1, 1, 2), 'BP_Block_1x4_C': (1, 1, 4), 'BP_Platform_3x1_C': (1, 3, 0.25)}


def hull(points):
    pts = sorted(set((round(a, 3), round(b, 3)) for a, b in points))
    if len(pts) <= 2:
        return pts

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lower, upper = [], []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


def poly_of(actor, verts):
    s = actor.scale
    bs = BP_SCALE.get(actor.cls, (1, 1, 1))
    scale = (s[0] * bs[0], s[1] * bs[1], s[2] * bs[2])
    pts = [transform(v, actor.loc, actor.rot, scale) for v in verts]
    return hull([(p[1], p[2]) for p in pts])


def inside(poly, y, z):
    n, c = len(poly), False
    for i in range(n):
        y1, z1 = poly[i]; y2, z2 = poly[(i + 1) % n]
        if (z1 > z) != (z2 > z) and y < (y2 - y1) * (z - z1) / (z2 - z1) + y1:
            c = not c
    return c


@functools.lru_cache(maxsize=None)
def _collect(room):
    acts = load_room(room)
    solids, platforms, fakewalls, starts, exits, markers, clamps = [], [], [], [], [], [], []
    fakewall_names = []
    for a in acts:
        if a.cls in SOLID:
            solids.append(poly_of(a, SOLID[a.cls]))
        elif a.cls in PLATFORM:
            platforms.append(poly_of(a, CUBE))
        elif a.cls == 'BP_FakeWall_C':
            fakewalls.append(poly_of(a, CUBE))
            fakewall_names.append(a.name)
        elif a.cls == 'PlayerStart':
            starts.append((a.loc[1], a.loc[2]))
        elif 'GameMapToLoad' in a.props:  # travel volume (room edge) or travel door (interact)
            c = a.comps.get('CollisionComp', {})
            ext = c.get('BoxExtent', (0, 100, 150))
            dest = (a.props.get('GameMapToLoad') or {}).get('RowName', '?')
            exits.append((a.loc[1], a.loc[2], ext[1], ext[2], dest))
        elif a.cls.startswith('BP_CameraClampVolume'):
            rc = a.comps.get('RootComponent', {})
            root = rc.get('RelativeLocation', a.loc)
            rs = rc.get('RelativeScale3D', (1.0, 1.0, 1.0))  # the actor can be scaled as a whole
            cl = a.comps.get('ClampComponent', {})
            ext = cl.get('BoxExtent', (0, 0, 0)); rel = cl.get('RelativeLocation', (0, 0, 0))
            cy, cz = root[1] + rel[1] * rs[1], root[2] + rel[2] * rs[2]
            ey, ez = ext[1] * rs[1], ext[2] * rs[2]
            clamps.append((cy - ey, cz - ez, cy + ey, cz + ez))
        elif 'Elevator' in a.cls and 'Button' not in a.cls:
            dst = a.comps.get('Destination', {}).get('RelativeLocation', (0, 0, 0))
            markers.append(('elevator', a.loc[1], a.loc[2], a.loc[2] + dst[2]))
        elif 'Item' in a.cls or 'UniqueDrop' in a.cls:  # pick-ups and breakables hiding a unique item
            markers.append(('item', a.loc[1], a.loc[2]))
        elif 'Lock' in a.cls or 'Door' in a.cls:
            markers.append(('door', a.loc[1], a.loc[2]))
        elif 'RestPoint' in a.cls or 'RestingPoint' in a.cls:
            markers.append(('rest', a.loc[1], a.loc[2]))
        elif a.cls == 'BP_EnemySpawnPoint_Boss_C':
            markers.append(('boss', a.loc[1], a.loc[2]))
    return dict(solids=solids, platforms=platforms, fakewalls=fakewalls, fakewall_names=fakewall_names, starts=starts,
                exits=exits, markers=markers, clamps=clamps)


def collect(room):
    """Fresh copy per call (callers add their own keys), parsed levels are cached."""
    d = _collect(room)
    return {k: (list(v) if isinstance(v, list) else v) for k, v in d.items()}


def walkable_grid(d):
    # bounds: camera clamp volumes + exits + elevator travel, padded
    ys, zs = [], []
    for b in d['clamps']:
        ys += [b[0], b[2]]; zs += [b[1], b[3]]
    for y, z, ey, ez, _ in d['exits']:
        ys += [y - ey, y + ey]; zs += [z - ez, z + ez]
    for m in d['markers']:
        if m[0] == 'elevator':
            zs += [m[3] - 200]
    ys += [s[0] for s in d['starts']]; zs += [s[1] for s in d['starts']]
    y0, y1 = min(ys) - 200, max(ys) + 200
    z0, z1 = min(zs) - 200, max(zs) + 200
    w, h = int(math.ceil((y1 - y0) / CELL)), int(math.ceil((z1 - z0) / CELL))

    solid = [[False] * w for _ in range(h)]
    for poly in d['solids']:
        py = [p[0] for p in poly]; pz = [p[1] for p in poly]
        i0, i1 = max(0, int((min(py) - y0) / CELL)), min(w - 1, int((max(py) - y0) / CELL))
        j0, j1 = max(0, int((min(pz) - z0) / CELL)), min(h - 1, int((max(pz) - z0) / CELL))
        for j in range(j0, j1 + 1):
            zc = z0 + (j + 0.5) * CELL
            row = solid[j]
            for i in range(i0, i1 + 1):
                if not row[i] and inside(poly, y0 + (i + 0.5) * CELL, zc):
                    row[i] = True

    # cells hidden behind fake walls (secret passages)
    secret = [[False] * w for _ in range(h)]
    for poly in d['fakewalls']:
        for j in range(h):
            zc = z0 + (j + 0.5) * CELL
            for i in range(w):
                if inside(poly, y0 + (i + 0.5) * CELL, zc):
                    secret[j][i] = True
    d['secret_grid'] = secret

    # flood fill walkable space from player starts and exits, limited to camera-clamp area (+ margin).
    # Exit volumes can be huge (e.g. 4000 units tall), so only a small part around their centre counts.
    def in_bounds(i, j):
        yc, zc = y0 + (i + 0.5) * CELL, z0 + (j + 0.5) * CELL
        for b in d['clamps']:
            if b[0] - 100 <= yc <= b[2] + 100 and b[1] - 100 <= zc <= b[3] + 100:
                return True
        for y, z, ey, ez, _ in d['exits']:
            if abs(yc - y) <= min(ey, 300) + 50 and abs(zc - z) <= min(ez, 300) + 50:
                return True
        for m in d['markers']:
            if m[0] == 'elevator' and abs(yc - m[1]) <= 250 and min(m[2], m[3]) - 100 <= zc <= max(m[2], m[3]) + 300:
                return True
        return not d['clamps']

    seen = [[False] * w for _ in range(h)]
    q = deque()
    seeds = list(d['starts'])  # exits are reached from the starts; seeding them leaks into walls
    for y, z in seeds:
        i, j = int((y - y0) / CELL), int((z - z0) / CELL)
        if 0 <= i < w and 0 <= j < h and not solid[j][i]:
            seen[j][i] = True; q.append((i, j))
    while q:
        i, j = q.popleft()
        for di, dj in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            a, b = i + di, j + dj
            if 0 <= a < w and 0 <= b < h and not seen[b][a] and not solid[b][a] and in_bounds(a, b):
                seen[b][a] = True; q.append((a, b))

    # gravity: keep only cells that have something to stand on somewhere below them
    # (solid block, one-way platform, elevator shaft or an exit), otherwise it is void under the level
    def anchor(i, j):
        yc, zc = y0 + (i + 0.5) * CELL, z0 + (j + 0.5) * CELL
        for y, z, ey, ez, _ in d['exits']:
            # only floor/ceiling exits (wide, flat volumes) hold up a column; side exits are reached by walking
            if ey >= ez and abs(yc - y) <= min(ey, 300) + 50 and abs(zc - z) <= min(ez, 300) + 50:
                return True
        for m in d['markers']:
            if m[0] == 'elevator' and abs(yc - m[1]) <= 250 and min(m[2], m[3]) - 100 <= zc <= max(m[2], m[3]) + 300:
                return True
        for poly in d['platforms']:
            ys = [p[0] for p in poly]
            if min(ys) <= yc <= max(ys) and 0 <= zc - max(p[1] for p in poly) <= CELL * 2:
                return True
        return False

    flood = [row[:] for row in seen]
    for i in range(w):
        supported = False
        for j in range(h):
            if solid[j][i]:
                supported = True
            elif not seen[j][i]:
                supported = False
            else:
                if not supported and anchor(i, j):
                    supported = True
                if not supported:
                    seen[j][i] = False

    # bridges: a gap with walkable space on both sides at the same height is a pit or a stretch
    # whose floor isn't made of blocks (art mesh, early-access leftovers...). Draw it as open space
    # instead of leaving a hole in the room.
    for j in range(h):
        row, frow, srow = seen[j], flood[j], solid[j]
        i = 0
        while i < w:
            if row[i] or not frow[i] or srow[i]:
                i += 1
                continue
            k = i
            while k < w and frow[k] and not row[k] and not srow[k]:
                k += 1
            if i > 0 and row[i - 1] and k < w and row[k]:
                for x in range(i, k):
                    row[x] = True
            i = k
    return seen, (y0, z0, w, h)


def drop_islands(d, walk, frame):
    """Walkable grid without islands that no start, exit or elevator leads to: space the flood fill
    reached through an open edge of the level (e.g. above the ceiling of Cave_01, Bottom of the Well)."""
    y0, z0, w, h = frame
    seeds = []
    for y, z in d['starts']:
        seeds.append((int((y - y0) / CELL), int((z - z0) / CELL)))
    for y, z, ey, ez, _ in d['exits']:
        for zz in range(int(z - min(ez, 300)), int(z + min(ez, 300)) + 1, int(CELL)):
            for yy in range(int(y - min(ey, 300)), int(y + min(ey, 300)) + 1, int(CELL)):
                seeds.append((int((yy - y0) / CELL), int((zz - z0) / CELL)))
    for m in d['markers']:
        if m[0] == 'elevator':
            for zz in range(int(min(m[2], m[3])), int(max(m[2], m[3])) + 1, int(CELL)):
                seeds.append((int((m[1] - y0) / CELL), int((zz - z0) / CELL)))
    keep = [[False] * w for _ in range(h)]
    q = deque()
    for i, j in seeds:
        if 0 <= i < w and 0 <= j < h and walk[j][i] and not keep[j][i]:
            keep[j][i] = True; q.append((i, j))
    while q:
        i, j = q.popleft()
        for a, b in ((i + 1, j), (i - 1, j), (i, j + 1), (i, j - 1)):
            if 0 <= a < w and 0 <= b < h and walk[b][a] and not keep[b][a]:
                keep[b][a] = True; q.append((a, b))
    return keep


MAX_ZONES = 4        # more hidden zones in a room are merged (each zone doubles the pictures)
ZONE_JOIN = 300.0    # fake walls closer than this (world units) belong to the same zone


def secret_zones(d, with_names=False):
    """Fake walls grouped into hidden zones: list of lists of polygons, in a stable order
    (with_names: list of (polygons, fake wall actor names))."""
    keep = [k for k, p in enumerate(d['fakewalls']) if p]
    polys = [d['fakewalls'][k] for k in keep]
    names = [d.get('fakewall_names', [''] * len(d['fakewalls']))[k] for k in keep]
    boxes = [(min(q[0] for q in p), min(q[1] for q in p), max(q[0] for q in p), max(q[1] for q in p)) for p in polys]
    zones = [[i] for i in range(len(polys))]

    def zbox(z):
        return (min(boxes[i][0] for i in z), min(boxes[i][1] for i in z), max(boxes[i][2] for i in z), max(boxes[i][3] for i in z))

    def gap(a, b):
        A, B = zbox(a), zbox(b)
        return max(A[0] - B[2], B[0] - A[2], A[1] - B[3], B[1] - A[3], 0.0)

    merged = True
    while merged and len(zones) > 1:          # join touching / close fake walls
        merged = False
        for i in range(len(zones)):
            for j in range(i + 1, len(zones)):
                if gap(zones[i], zones[j]) <= ZONE_JOIN:
                    zones[i] += zones.pop(j); merged = True
                    break
            if merged:
                break
    while len(zones) > MAX_ZONES:             # too many: join the two closest
        best = min(((gap(zones[i], zones[j]), i, j) for i in range(len(zones)) for j in range(i + 1, len(zones))))
        _, i, j = best
        zones[i] += zones.pop(j)
    zones.sort(key=lambda z: (zbox(z)[0], zbox(z)[1]))
    if with_names:
        return [([polys[i] for i in z], [names[i] for i in z]) for z in zones]
    return [[polys[i] for i in z] for z in zones]


def zone_grid(frame, polys):
    """Grid of cells inside any of the polygons."""
    y0, z0, w, h = frame
    g = [[False] * w for _ in range(h)]
    for poly in polys:
        py = [p[0] for p in poly]; pz = [p[1] for p in poly]
        i0, i1 = max(0, int((min(py) - y0) / CELL)), min(w - 1, int((max(py) - y0) / CELL))
        j0, j1 = max(0, int((min(pz) - z0) / CELL)), min(h - 1, int((max(pz) - z0) / CELL))
        for j in range(j0, j1 + 1):
            zc = z0 + (j + 0.5) * CELL
            for i in range(i0, i1 + 1):
                if not g[j][i] and inside(poly, y0 + (i + 0.5) * CELL, zc):
                    g[j][i] = True
    return g


def hide_secrets(d, walk, frame, sec=None):
    """Walkable grid without areas hidden behind fake walls (all of them, or the cells in `sec`).

    Cells under a fake wall are removed; what is left over and no longer touches a
    normal player start or an exit (i.e. only reachable through the secret) is removed too.
    """
    y0, z0, w, h = frame
    if sec is None:
        sec = d['secret_grid']
    out = [[walk[j][i] and not sec[j][i] for i in range(w)] for j in range(h)]

    def cell(y, z):
        return int((y - y0) / CELL), int((z - z0) / CELL)

    keep_seeds = []
    for y, z in d['starts']:
        i, j = cell(y, z)
        if 0 <= i < w and 0 <= j < h and not sec[j][i]:
            keep_seeds.append((i, j))
    for y, z, ey, ez, _ in d['exits']:
        ey, ez = min(ey, 300), min(ez, 300)
        for zz in range(int(z - ez), int(z + ez) + 1, int(CELL)):
            for yy in range(int(y - ey), int(y + ey) + 1, int(CELL)):
                i, j = cell(yy, zz)
                if 0 <= i < w and 0 <= j < h and out[j][i]:
                    keep_seeds.append((i, j))
    def reach(blocked):
        """Cells of `out` reachable from the seeds without entering `blocked` cells."""
        seen = [[False] * w for _ in range(h)]
        q = deque()
        for i, j in keep_seeds:
            if out[j][i] and not seen[j][i] and (i, j) not in blocked:
                seen[j][i] = True; q.append((i, j))
        while q:
            i, j = q.popleft()
            for di, dj in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                a, b = i + di, j + dj
                if 0 <= a < w and 0 <= b < h and out[b][a] and not seen[b][a] and (a, b) not in blocked:
                    seen[b][a] = True; q.append((a, b))
        return seen

    seen = reach(set())
    total = sum(map(sum, seen))
    # A fake wall is often a rock with a ledge under it (or a nook beside it): a dead end that is only
    # there because of the secret, so on the map it sticks out as a stub and gives the secret away.
    # Hide such a pocket with its fake wall, unless it is part of a way through (hiding it would cut
    # off more than a few cells) or holds a start / exit.
    seeds = set(keep_seeds)
    blocked = set()
    for blob in _blobs(sec, w, h):
        pocket = set()
        cols, rows = {}, {}
        for i, j in blob:
            cols[i] = min(cols.get(i, j), j)                    # lowest cell of the wall in each column
            lo, hi = rows.get(j, (i, i))
            rows[j] = (min(lo, i), max(hi, i))
        for i, jb in cols.items():                              # ledge under the wall, down to its floor
            run, floored = [], False
            for j in range(jb - 1, max(-1, jb - 1 - SHADOW_BELOW), -1):
                if not seen[j][i]:
                    floored = True
                    break
                run.append((i, j))
            if floored or jb - 1 - SHADOW_BELOW < 0:
                pocket.update(run)                              # open space deeper than that: not a ledge
        for j, (lo, hi) in rows.items():                        # nook beside the wall
            for step, start in ((-1, lo - 1), (1, hi + 1)):
                for k in range(SHADOW_SIDE):
                    i = start + step * k
                    if not (0 <= i < w) or not seen[j][i]:
                        break
                    pocket.add((i, j))
        pocket -= blocked
        if not pocket or pocket & seeds or len(pocket) > SHADOW_MAX_SHARE * total:
            continue
        # a dead end opens to the rest of the room on one side only; open on both, it is a way through
        ci0, ci1 = min(i for i, _ in blob), max(i for i, _ in blob)
        left = right = False
        for i, j in pocket:
            for a, b in ((i + 1, j), (i - 1, j), (i, j + 1), (i, j - 1)):
                if 0 <= a < w and 0 <= b < h and seen[b][a] and (a, b) not in pocket and (a, b) not in blocked:
                    left = left or a < ci0
                    right = right or a > ci1
        if left and right:
            continue
        after = reach(blocked | pocket)
        lost = sum(1 for j in range(h) for i in range(w) if seen[j][i] and not after[j][i] and (i, j) not in pocket
                   and (i, j) not in blocked)
        if lost <= SHADOW_LOST_MAX:
            blocked |= pocket
            seen = after
    return seen


SHADOW_BELOW = 28      # cells (700 units): how far under a fake wall a ledge counts as its pocket
SHADOW_SIDE = 4        # cells (100 units): how far beside it
SHADOW_LOST_MAX = 60   # cells: hiding a pocket may cut off at most this much more (its own dead end)
SHADOW_MAX_SHARE = 0.1  # a pocket bigger than this share of the room's visible space is the room itself


def _blobs(grid, w, h):
    """Connected groups of True cells (4-neighbours) of a grid, as lists of (i, j)."""
    seen = [[False] * w for _ in range(h)]
    out = []
    for j0 in range(h):
        for i0 in range(w):
            if grid[j0][i0] and not seen[j0][i0]:
                seen[j0][i0] = True
                blob, q = [], deque([(i0, j0)])
                while q:
                    i, j = q.popleft()
                    blob.append((i, j))
                    for a, b in ((i + 1, j), (i - 1, j), (i, j + 1), (i, j - 1)):
                        if 0 <= a < w and 0 <= b < h and grid[b][a] and not seen[b][a]:
                            seen[b][a] = True; q.append((a, b))
                out.append(blob)
    return out


def svg_room(room, d, walk, frame, ox, oy, scale):
    """Return SVG elements for the detailed room, drawn with world->svg transform."""
    y0, z0, w, h = frame
    out = []

    def X(y):
        return ox + (y - y0) * scale

    def Y(z):
        return oy + (z0 + h * CELL - z) * scale

    # fill: horizontal runs of walkable cells (secret cells get their own colour)
    cs = CELL * scale
    sec = d['secret_grid']
    for j in range(h):
        i = 0
        while i < w:
            if walk[j][i]:
                kind = sec[j][i]
                k = i
                while k < w and walk[j][k] and sec[j][k] == kind:
                    k += 1
                out.append(f'<rect x="{X(y0 + i * CELL):.2f}" y="{Y(z0 + (j + 1) * CELL):.2f}" '
                           f'width="{(k - i) * cs + 0.3:.2f}" height="{cs + 0.3:.2f}" '
                           f'class="{"sair" if kind else "air"}"/>')
                i = k
            else:
                i += 1
    # outline: edges between walkable and non-walkable cells
    segs = []
    for j in range(h):
        for i in range(w):
            if not walk[j][i]:
                continue
            yl, yr = y0 + i * CELL, y0 + (i + 1) * CELL
            zb, zt = z0 + j * CELL, z0 + (j + 1) * CELL
            if j + 1 >= h or not walk[j + 1][i]:
                segs.append((yl, zt, yr, zt))
            if j - 1 < 0 or not walk[j - 1][i]:
                segs.append((yl, zb, yr, zb))
            if i - 1 < 0 or not walk[j][i - 1]:
                segs.append((yl, zb, yl, zt))
            if i + 1 >= w or not walk[j][i + 1]:
                segs.append((yr, zb, yr, zt))
    path = ' '.join(f'M{X(a):.2f} {Y(b):.2f}L{X(c):.2f} {Y(e):.2f}' for a, b, c, e in segs)
    out.append(f'<path d="{path}" class="edge"/>')

    def visible(y, z, r=4):
        # draw a marker only if some walkable cell is near it (hides things inside hidden areas)
        ci, cj = int((y - y0) / CELL), int((z - z0) / CELL)
        for b in range(max(0, cj - r), min(h, cj + r + 1)):
            for a in range(max(0, ci - r), min(w, ci + r + 1)):
                if walk[b][a]:
                    return True
        return False

    for poly in d['platforms']:
        top = max(p[1] for p in poly)
        ys = [p[0] for p in poly]
        if not visible((min(ys) + max(ys)) / 2, top + CELL):
            continue
        out.append(f'<line x1="{X(min(ys)):.1f}" y1="{Y(top):.1f}" x2="{X(max(ys)):.1f}" y2="{Y(top):.1f}" class="plat"/>')
    for m in d['markers']:
        if not visible(m[1], m[2]):
            continue
        x, yv = X(m[1]), Y(m[2])
        if m[0] == 'elevator':
            out.append(f'<line x1="{x:.1f}" y1="{yv:.1f}" x2="{x:.1f}" y2="{Y(m[3]):.1f}" class="lift"/>')
            out.append(f'<text x="{x + 6:.1f}" y="{(yv + Y(m[3])) / 2:.1f}" class="lbl">ліфт</text>')
        elif m[0] == 'item':
            out.append(f'<circle cx="{x:.1f}" cy="{yv:.1f}" r="5" class="item"/>')
        elif m[0] == 'door':
            out.append(f'<rect x="{x - 3:.1f}" y="{yv - 14:.1f}" width="6" height="16" class="door"/>')
        elif m[0] == 'rest':
            out.append(f'<path d="M{x:.1f} {yv - 9:.1f}l6 9l-6 9l-6 -9z" class="rest"/>')
        elif m[0] == 'boss':
            out.append(f'<circle cx="{x:.1f}" cy="{yv - 6:.1f}" r="7" class="boss"/>')
    for y, z, ey, ez, dest in d['exits']:
        if dest in d.get('hide_exits', ()) or not visible(y, z, 16):
            continue
        x, yv = X(y), Y(z)
        out.append(f'<text x="{x:.1f}" y="{yv:.1f}" class="exit" text-anchor="middle">➜ {dest.replace("map_", "")}</text>')
    return out


def map_slot_size(room):
    """Size of the room's rectangle on today's in-game map (MapLayout_Widget canvas slot)."""
    from uasset import Package
    p = Package(r'D:\Ender Lilies modding\extracted\EnderLilies\Content\_Zenith\UI\Map\MapLayout\MapLayout_Widget.uasset')
    by_name = {e['name']: i for i, e in enumerate(p.exports)}
    w = p.read_export(by_name['map_' + room.lower()])
    o = p.read_export(by_name[w['Slot'].split('.')[-1]])['LayoutData']['Offsets']
    return o.get('Right', 100.0), o.get('Bottom', 30.0)  # UE default slot size when not stored


def main():
    room = sys.argv[1] if len(sys.argv) > 1 else 'Church_12'
    out_path = sys.argv[2] if len(sys.argv) > 2 else os.path.join(
        r'D:\Ender Lilies modding\preview', f'{room}.svg')
    d = collect(room)
    walk, frame = walkable_grid(d)
    y0, z0, w, h = frame

    W = 1100
    scale = (W - 40) / (w * CELL)
    room_h = h * CELL * scale
    # the room as the game draws it today: a plain rectangle from MapLayout_Widget
    game_w, game_h = map_slot_size(room)
    gscale = 3.0
    H = int(70 + game_h * gscale + 70 + room_h + 40)

    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">',
             '<style>'
             'text{font-family:Segoe UI,Arial,sans-serif;fill:#cfd8e6}'
             '.h{font-size:18px;font-weight:600}.lbl{font-size:12px;fill:#9fb3cc}'
             '.exit{font-size:13px;fill:#f2d48a;font-weight:600}'
             '.air{fill:#2b3d57}.edge{stroke:#e8eef7;stroke-width:2;fill:none;stroke-linecap:square}'
             '.plat{stroke:#9fd0ff;stroke-width:3}'
             '.sair{fill:#4a3a6b}'
             '.lift{stroke:#7fe0b0;stroke-width:2;stroke-dasharray:6 4}'
             '.item{fill:#ffd35a}.door{fill:#ff8a7a}.rest{fill:#7fe0b0}'
             '.box{fill:#2b3d57;stroke:#e8eef7;stroke-width:2}'
             '</style>',
             f'<rect width="{W}" height="{H}" fill="#121a26"/>',
             f'<text x="20" y="32" class="h">Зараз у грі: {room} — прямокутник {game_w}×{game_h}</text>',
             f'<rect x="20" y="50" width="{game_w * gscale}" height="{game_h * gscale}" class="box"/>']
    top = 50 + game_h * gscale + 50
    parts.append(f'<text x="20" y="{top:.0f}" class="h">Детальна карта, згенерована з блоків рівня</text>')
    parts += svg_room(room, d, walk, frame, 20, top + 15, scale)
    ly = H - 14
    parts.append(f'<text x="20" y="{ly}" class="lbl">'
                 '<tspan fill="#9fd0ff">━ платформа</tspan>   <tspan fill="#c49cff">■ секретна зона за фальшивою стіною</tspan>   '
                 '<tspan fill="#7fe0b0">┆ ліфт</tspan>   <tspan fill="#ffd35a">● предмет</tspan>   '
                 '<tspan fill="#ff8a7a">▮ замкнені двері</tspan>   <tspan fill="#f2d48a">➜ перехід</tspan></text>')
    parts.append('</svg>')
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, 'w', encoding='utf-8') as f:
        f.write('\n'.join(parts))
    walk_cells = sum(map(sum, walk))
    print(f'{room}: solids={len(d["solids"])} platforms={len(d["platforms"])} fake={len(d["fakewalls"])} '
          f'exits={len(d["exits"])} grid={w}x{h} walkable={walk_cells} -> {out_path}')


if __name__ == '__main__':
    main()
