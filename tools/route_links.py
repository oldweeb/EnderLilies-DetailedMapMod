"""Route connection lines around rooms: links.lua gets `pts = { x1, y1, x2, y2, ... }` for every link
whose straight line would cross a room (another room, or its own room away from the door).

The map is a grid of CELL x CELL map units. Other rooms (their drawn shape, grown by MARGIN) are walls.
The line's own two rooms are avoided too (AVOID_OWN, the user wants lines to go around the map): they
may be crossed only at a high price, so the line leaves through its door and goes round. Cells next
to rooms and cells used by lines already routed cost a little more, so lines keep some air and don't
pile up. A* over 8 directions with a price per bend, then the path is pulled tight (straight shortcuts
that touch no room) and joined into as few straight pieces as it allows.

Usage: python -I route_links.py VERSION     (rewrites mod/versions/VERSION/rooms/links.lua)
"""
import heapq
import json
import math
import os
import re
import sys

sys.path.insert(0, os.path.dirname(__file__))
from pieces import read_png  # noqa: E402

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CELL = 4.0          # map units per grid cell
MARGIN = 2          # cells of air kept around rooms
NEAR = 4            # cells beyond that which still cost extra
NEAR_COST = 0.6     # extra price per step next to a room
AVOID_OWN = True    # route around the line's own rooms as well (False: cross them, hidden under them)
OWN_COST = 12.0     # extra price per step inside the line's own rooms when avoiding them
OTHER_COST = 40.0   # price per step through another room, when there is no way around
SOFT = True         # try such a way at all (off: the straight line, drawn under the rooms)
USED_COST = 0.8     # price per step on a cell another line already uses
BEND_COST = 3.0     # price per change of direction (45 degrees)
END_FREE = 4.0      # cells around each end where rooms don't count (the door)
WINDOW = 160        # cells of search area around the two ends
MAX_DETOUR = 2.5    # a routed line longer than this times the straight one is not used (a big loop
                    # around a whole group of rooms reads worse than the straight line under them)


def read_rooms(folder):
    rooms = {}
    for line in open(os.path.join(folder, 'rooms.lua'), encoding='utf-8'):
        m = re.match(r'\s*(\w+) = \{ w = \d+, h = \d+, x = ([\d.-]+), y = ([\d.-]+), mw = ([\d.]+), mh = ([\d.]+)', line)
        if m:
            rooms[m[1]] = tuple(map(float, m.groups()[1:]))
    return rooms


class Grid:
    def __init__(self, folder, rooms):
        self.names = list(rooms)
        # rooms can lie at negative map coordinates: the grid starts left of / above all of them
        self.ox = min(x for x, y, w, h in rooms.values()) - 200
        self.oy = min(y for x, y, w, h in rooms.values()) - 200
        x1 = max(x + w for x, y, w, h in rooms.values()) + 200
        y1 = max(y + h for x, y, w, h in rooms.values()) + 200
        self.w, self.h = int((x1 - self.ox) / CELL) + 1, int((y1 - self.oy) / CELL) + 1
        W = self.w
        self.owner = [0] * (self.w * self.h)        # room index + 1 of the drawn shape
        for k, r in enumerate(self.names):
            x, y, mw, mh = rooms[r]
            pw, ph, px = read_png(os.path.join(folder, r + '.png'))
            for py in range(ph):
                row = px[py]
                gy = int((y + (py + 0.5) / ph * mh - self.oy) / CELL)
                for qx in range(pw):
                    if row[qx * 4 + 3]:
                        self.owner[gy * W + int((x + (qx + 0.5) / pw * mw - self.ox) / CELL)] = k + 1
        # distance (in cells, Chebyshev) to the nearest room cell, up to MARGIN + NEAR, and which room
        self.near = [99] * (self.w * self.h)
        self.near_owner = [0] * (self.w * self.h)
        reach = MARGIN + NEAR
        for i, o in enumerate(self.owner):
            if o:
                cx, cy = i % W, i // W
                for dy in range(-reach, reach + 1):
                    yy = cy + dy
                    if not 0 <= yy < self.h:
                        continue
                    for dx in range(-reach, reach + 1):
                        xx = cx + dx
                        if 0 <= xx < W:
                            d = max(abs(dx), abs(dy))
                            j = yy * W + xx
                            if d < self.near[j]:
                                self.near[j] = d
                                self.near_owner[j] = o
        self.used = [0] * (self.w * self.h)

    def cell(self, p):
        return int((p[0] - self.ox) / CELL), int((p[1] - self.oy) / CELL)

    def point(self, c):
        """Map point at the middle of cell c."""
        return self.ox + (c[0] + 0.5) * CELL, self.oy + (c[1] + 0.5) * CELL

    def step_cost(self, j, own, ends, soft=False):
        """Price of entering cell j (None = wall) for a line between rooms `own` (indexes + 1).
        soft: other rooms are not walls but very expensive (when there is no way around them)."""
        d, o = self.near[j], self.near_owner[j]
        cx, cy = j % self.w, j // self.w
        free_end = any(max(abs(cx - ex), abs(cy - ey)) <= END_FREE for ex, ey in ends)
        c = 1.0
        if d <= MARGIN and not free_end:
            if o in own:
                c += OWN_COST if AVOID_OWN else 0.3
            elif soft:
                c += OTHER_COST
            else:
                return None
        elif d <= MARGIN + NEAR and not free_end and (AVOID_OWN or o not in own):
            c += NEAR_COST * (MARGIN + NEAR + 1 - d) / NEAR
        if self.used[j]:
            c += USED_COST
        return c

    def clear(self, a, b, own, ends):
        """Straight piece a -> b (cells) enters no room (near the ends it may) and keeps the air
        around rooms other than the line's own two."""
        n = max(abs(b[0] - a[0]), abs(b[1] - a[1])) * 2 + 1
        for i in range(n + 1):
            t = i / n
            x, y = int(round(a[0] + (b[0] - a[0]) * t)), int(round(a[1] + (b[1] - a[1]) * t))
            if any(max(abs(x - ex), abs(y - ey)) <= END_FREE for ex, ey in ends):
                continue
            j = y * self.w + x
            if self.owner[j] and (AVOID_OWN or self.owner[j] not in own):
                return False
            if self.near[j] <= MARGIN and self.near_owner[j] not in own:
                return False
        return True

    def crosses_other(self, a, b, own, ends):
        """Cells of other rooms (their drawn shape) the straight piece a -> b goes through."""
        n = max(abs(b[0] - a[0]), abs(b[1] - a[1])) * 2 + 1
        hit = set()
        for i in range(n + 1):
            t = i / n
            x, y = int(round(a[0] + (b[0] - a[0]) * t)), int(round(a[1] + (b[1] - a[1]) * t))
            if any(max(abs(x - ex), abs(y - ey)) <= END_FREE for ex, ey in ends):
                continue
            o = self.owner[y * self.w + x]
            if o and (AVOID_OWN or o not in own):
                hit.add((x, y))
        return len(hit)


DIRS = [(1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1)]


def astar(g, a, b, own, soft=False):
    ends = (a, b)
    x0, x1 = max(0, min(a[0], b[0]) - WINDOW), min(g.w - 1, max(a[0], b[0]) + WINDOW)
    y0, y1 = max(0, min(a[1], b[1]) - WINDOW), min(g.h - 1, max(a[1], b[1]) + WINDOW)
    start = (a[0], a[1], -1)
    best = {start: 0.0}
    prev = {}
    heap = [(math.dist(a, b), 0.0, start)]
    while heap:
        _, cost, node = heapq.heappop(heap)
        x, y, d = node
        if (x, y) == tuple(b):
            path = [(x, y)]
            while node in prev:
                node = prev[node]
                path.append((node[0], node[1]))
            return path[::-1]
        if cost > best.get(node, 1e18):
            continue
        for nd, (dx, dy) in enumerate(DIRS):
            xx, yy = x + dx, y + dy
            if not (x0 <= xx <= x1 and y0 <= yy <= y1):
                continue
            c = g.step_cost(yy * g.w + xx, own, ends, soft)
            if c is None:
                continue
            c *= 1.41421356 if dx and dy else 1.0
            if d >= 0 and nd != d:
                turn = min((nd - d) % 8, (d - nd) % 8)
                c += BEND_COST * turn
            nn = (xx, yy, nd)
            nc = cost + c
            if nc < best.get(nn, 1e18):
                best[nn] = nc
                prev[nn] = node
                heapq.heappush(heap, (nc + math.dist((xx, yy), b), nc, nn))
    return None


def tighten(g, path, own, ends):
    """Pull the path tight: from each point jump to the farthest later point reachable in a straight
    line that touches no room."""
    out = [path[0]]
    i = 0
    while i < len(path) - 1:
        j = len(path) - 1
        while j > i + 1 and not g.clear(path[i], path[j], own, ends):
            j -= 1
        out.append(path[j])
        i = j
    return out


def through_rooms(g, cells, own, ends):
    """How many cells of the path lie in other rooms (or their margin)."""
    n = 0
    for x, y in cells:
        j = y * g.w + x
        if g.near[j] <= MARGIN and g.near_owner[j] not in own:
            if not any(max(abs(x - ex), abs(y - ey)) <= END_FREE for ex, ey in ends):
                n += 1
    return n


def straight_cells(a, b):
    n = max(abs(b[0] - a[0]), abs(b[1] - a[1])) + 1
    return [(int(round(a[0] + (b[0] - a[0]) * k / n)), int(round(a[1] + (b[1] - a[1]) * k / n))) for k in range(n + 1)]


def merge_straight(pts):
    """Drop corner points that lie on the straight line through their neighbours."""
    out = [pts[0]]
    for k in range(1, len(pts) - 1):
        (ax, ay), (bx, by), (cx, cy) = out[-1], pts[k], pts[k + 1]
        cross = (bx - ax) * (cy - by) - (by - ay) * (cx - bx)
        if abs(cross) > 1e-6 * max(1.0, math.dist((ax, ay), (cx, cy))) or (bx - ax) * (cx - bx) + (by - ay) * (cy - by) < 0:
            out.append(pts[k])
    out.append(pts[-1])
    return out


CORNER_RADIUS = 18.0   # map units: bends are drawn as arcs of this radius (smaller on short pieces)
CORNER_STEP = 30.0     # degrees of arc per drawn piece (each piece is a widget: keep them few)


def round_corners(pts, radius=CORNER_RADIUS):
    """Replace each sharp bend with an arc: the line no longer turns abruptly at its corners."""
    if len(pts) < 3:
        return pts
    out = [pts[0]]
    for k in range(1, len(pts) - 1):
        (ax, ay), (bx, by), (cx, cy) = pts[k - 1], pts[k], pts[k + 1]
        l1, l2 = math.dist((ax, ay), (bx, by)), math.dist((bx, by), (cx, cy))
        if l1 < 1e-6 or l2 < 1e-6:
            continue
        u1 = ((bx - ax) / l1, (by - ay) / l1)            # direction into the corner
        u2 = ((cx - bx) / l2, (cy - by) / l2)            # direction out of it
        turn = math.atan2(u1[0] * u2[1] - u1[1] * u2[0], u1[0] * u2[0] + u1[1] * u2[1])
        if abs(turn) < math.radians(3):
            out.append((bx, by))
            continue
        # distance from the corner to where the arc starts / ends, limited by the pieces' lengths
        t = min(radius * math.tan(abs(turn) / 2), 0.45 * l1, 0.45 * l2)
        r = t / math.tan(abs(turn) / 2)
        p1 = (bx - u1[0] * t, by - u1[1] * t)
        side = 1 if turn > 0 else -1                     # centre on the inside of the bend
        n1 = (-u1[1] * side, u1[0] * side)
        cen = (p1[0] + n1[0] * r, p1[1] + n1[1] * r)
        a0 = math.atan2(p1[1] - cen[1], p1[0] - cen[0])
        steps = max(2, int(math.ceil(math.degrees(abs(turn)) / CORNER_STEP)))
        for i in range(steps + 1):
            a = a0 + turn * i / steps
            out.append((cen[0] + r * math.cos(a), cen[1] + r * math.sin(a)))
    out.append(pts[-1])
    return out


def length(pts):
    return sum(math.dist(pts[k], pts[k + 1]) for k in range(len(pts) - 1))


def main():
    version = sys.argv[1]
    folder = os.path.join(BASE, 'mod', 'versions', version, 'rooms')
    rooms = read_rooms(folder)
    g = Grid(folder, rooms)
    index = {r: k + 1 for k, r in enumerate(g.names)}
    path = os.path.join(folder, 'links.lua')
    lines = open(path, encoding='utf-8').read().splitlines()
    # bends the user drew in the map editor (apply_layout.py writes them here): {link id: [[x, y], ...]};
    # an empty list means "straight"
    manual_path = os.path.join(folder, 'manual_routes.json')
    manual = json.load(open(manual_path, encoding='utf-8')) if os.path.exists(manual_path) else {}
    pat = re.compile(r'(\s*\["([^"]+)"\] = \{ x = ([\d.-]+), y = ([\d.-]+), len = ([\d.]+), angle = ([\d.-]+), '
                     r'ra = "(\w+)", rb = "(\w+)"(?:, z[ab] = \d+)*)')
    todo = []
    for n, line in enumerate(lines):
        m = pat.match(line)
        if not m:
            continue
        x, y, ln, ang = float(m[3]), float(m[4]), float(m[5]), math.radians(float(m[6]))
        A = (x - math.cos(ang) * ln / 2, y - math.sin(ang) * ln / 2)
        B = (x + math.cos(ang) * ln / 2, y + math.sin(ang) * ln / 2)
        todo.append((n, m, A, B, ln))
    result = {}          # line index -> (bends, pts)
    nmanual = 0
    for n, m, A, B, ln in todo:
        if m[2] in manual:
            bends = [tuple(map(float, p)) for p in manual[m[2]]]
            if bends:
                result[n] = (bends, round_corners([A] + bends + [B]))
                for p0, p1 in zip([A] + bends, bends + [B]):        # keep auto lines off it
                    for cx, cy in straight_cells(g.cell(p0), g.cell(p1)):
                        g.used[cy * g.w + cx] = 1
            nmanual += 1
    # straight lines first mark their cells as used, so routed ones keep off them
    routed, kept = 0, 0
    plans = []
    for n, m, A, B, ln in todo:
        if m[2] in manual:
            plans.append((n, m, None))
            continue
        own = {index.get(m[7]), index.get(m[8])}
        a, b = g.cell(A), g.cell(B)
        if g.crosses_other(a, b, own, (a, b)) < 2:     # only lines through rooms are routed
            for k in range(int(ln / CELL) + 1):
                t = k / max(1, int(ln / CELL))
                cx, cy = g.cell((A[0] + (B[0] - A[0]) * t, A[1] + (B[1] - A[1]) * t))
                g.used[cy * g.w + cx] = 1
            plans.append((n, m, None))
        else:
            plans.append((n, m, (A, B, ln, own, a, b)))
    # the longest first: they have the fewest ways around
    order = sorted((p for p in plans if p[2]), key=lambda p: -p[2][2])
    for n, m, (A, B, ln, own, a, b) in order:
        pts = None
        cells = astar(g, a, b, own)
        if cells:
            tight = tighten(g, cells, own, (a, b))
            pts = [A] + [g.point(c) for c in merge_straight(tight)[1:-1]] + [B]
            if length(pts) > MAX_DETOUR * max(ln, 20.0):
                pts = None
        if pts is None and SOFT:
            # no (short enough) way around: cross other rooms as little as possible
            cells = astar(g, a, b, own, soft=True)
            if cells and through_rooms(g, cells, own, (a, b)) < through_rooms(g, straight_cells(a, b), own, (a, b)):
                tight = tighten(g, cells, own, (a, b))
                pts = [A] + [g.point(c) for c in merge_straight(tight)[1:-1]] + [B]
                if length(pts) > MAX_DETOUR * max(ln, 20.0):
                    pts = None
                else:
                    print(f'  crosses less: {m[2]} ({through_rooms(g, cells, own, (a, b))} cells in rooms)')
        if pts is not None and len(pts) == 2:
            pts = None                      # the best way is the straight line after all
        if pts is None:
            print('  kept straight:', m[2])
            kept += 1
            continue
        for cx, cy in cells:
            g.used[cy * g.w + cx] = 1
        result[n] = (pts[1:-1], round_corners(pts))
        routed += 1
    for n, m, plan in plans:
        base = m[1]
        if n in result:
            bends, pts = result[n]
            flat = ', '.join(f'{p[0]:.1f}, {p[1]:.1f}' for p in pts)
            bflat = ', '.join(f'{p[0]:.1f}, {p[1]:.1f}' for p in bends)
            extra = ', manual = true' if m[2] in manual else ''
            # pts: the line as drawn (rounded corners); bends: its corner points (for the map editor)
            lines[n] = f'{base}, pts = {{ {flat} }}, bends = {{ {bflat} }}{extra} }},'
        else:
            lines[n] = f'{base} }},'
    open(path, 'w', encoding='utf-8').write('\n'.join(lines) + '\n')
    print(f'{routed} lines routed around rooms, {kept} kept straight, {nmanual} drawn by hand, '
          f'{len(plans) - routed - kept - nmanual} were clear')


if __name__ == '__main__':
    main()
