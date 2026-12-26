"""Data for tools/picture_map.ps1: where every room picture goes on the map, its shape pictures and the lines.
usage: python -I tools/picture_layout.py [version]   (layout = mod/versions/<version>/rooms, default v38-fog)"""
import csv, json, math, os, re, struct, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ver = sys.argv[1] if len(sys.argv) > 1 else 'v38-fog'
D = os.path.join(ROOT, 'mod', 'versions', ver, 'rooms')
num = r'(-?[\d.]+)'
rooms, links, rests = [], [], []
size = lambda p: struct.unpack('>II', open(p, 'rb').read(24)[16:24])
for line in open(os.path.join(D, 'rooms.lua'), encoding='utf-8'):
    m = re.match(r'\s*(map_\w+) = \{(.*)', line)
    if not m: continue
    name, body = m[1], re.sub(r'"[^"]*"', '', m[2])
    while re.search(r'\w+ = \{[^{}]*\}|\{[^{}]*\}', body): body = re.sub(r'(\w+ = )?\{[^{}]*\}', '', body)     # only the room's own numbers
    r = {k: float(v) for k, v in re.findall(r'(\w+) = ' + num, body)}
    p = os.path.join(ROOT, 'pictures', 'rooms', name[4:])
    c = next(csv.DictReader(open(p + '.csv')))
    y, z, vw, vh = (float(c[k]) for k in ('y', 'z', 'vw', 'vh'))
    # the picture's place on the map (map units, y down)
    r['px'], r['py'] = r['x'] + (y - vw / 2 - r['ly0']) / 30, r['y'] + (r['lz1'] - (z + vh / 2)) / 30
    r['pw'], r['ph'] = vw / 30, vh / 30
    r['name'], r['picture'] = name, p + '.png'
    r['shapes'] = [os.path.join(D, f) for f in sorted(os.listdir(D)) if re.fullmatch(name + r'(__m\d+)?\.png', f)]
    for s in r['shapes']:
        if size(s) != (int(r['w']), int(r['h'])): print('shape of another size:', os.path.basename(s), size(s), r['w'], r['h'])
    q = re.search(r'rest = \{ y = ' + num + ', z = ' + num, m[2])
    if q: rests.append({'name': name, 'x': r['x'] + (float(q[1]) - r['ly0']) / 30, 'y': r['y'] + (r['lz1'] - float(q[2])) / 30})
    # a room the user took apart: each piece (box in the whole room, map units) is moved by sx, sy
    one = re.search(r'pieces = \{(( \{[^}]*\},?)+)', m[2])
    pieces = [{k: float(v) for k, v in re.findall(r'(\w+) = ' + num, b)} for b in re.findall(r'\{([^}]*)\}', one[1])] if one else []
    if m[2].count('pieces') and not pieces: print('pieces not read:', name)
    r['clip'] = None
    for q in pieces:
        rooms.append(dict(r, px=r['px'] + q['sx'], py=r['py'] + q['sy'], clip=[r['x'] + q['x0'] + q['sx'], r['y'] + q['y0'] + q['sy'], r['x'] + q['x1'] + q['sx'], r['y'] + q['y1'] + q['sy']]))
    if not pieces: rooms.append(r)
for m in re.finditer(r'\["(link-[^"]+)"\] = \{(.*)\}', open(os.path.join(D, 'links.lua'), encoding='utf-8').read()):
    r = {k: float(v) for k, v in re.findall(r'\b(x|y|len|angle) = ' + num, m[2])}
    pts = re.search(r'pts = \{([^}]*)\}', m[2])
    if pts: pts = [float(v) for v in pts[1].split(',') if v.strip()]
    else:
        a = math.radians(r['angle']); dx, dy = math.cos(a) * r['len'] / 2, math.sin(a) * r['len'] / 2
        pts = [r['x'] - dx, r['y'] - dy, r['x'] + dx, r['y'] + dy]
    links.append({'id': m[1], 'pts': pts})
json.dump({'rooms': rooms, 'links': links, 'rests': rests}, open(os.path.join(ROOT, 'pictures', 'map', 'layout.json'), 'w'))
print(len(rooms), 'rooms', len(links), 'links', len(rests), 'respites; extent', min(r['x'] for r in rooms), min(r['y'] for r in rooms), max(r['x'] + r['mw'] for r in rooms), max(r['y'] + r['mh'] for r in rooms))
