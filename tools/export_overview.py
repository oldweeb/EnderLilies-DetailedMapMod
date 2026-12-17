"""One picture of the whole detailed map exactly as the mod lays it out in the game.

Usage: python -I export_overview.py [OUT.svg] [SCALE] [ROOMS_DIR] [--secrets]
Uses mod/DetailedMap/rooms (PNGs, rooms.lua, links.lua) and the game's area / room names.
--secrets: the hidden zones (behind fake walls) are coloured and framed, so they are easy to find.
--no-text: no title, names or legend: only the map (as a picture).
--hide-secrets: the map as a new player sees it: hidden zones left out, and lines that lead into them.
"""
import base64
import math
import os
import re
import sys

sys.path.insert(0, os.path.dirname(__file__))
from pak import Pak  # noqa: E402
from locres import parse  # noqa: E402
from render_multi import PAK  # noqa: E402
from pieces import read_png  # noqa: E402
from export_png import write_png  # noqa: E402

SECRET_RGB = (232, 92, 255)       # hidden zones: bright violet


def zone_overlays(mod, name, nzones):
    """For each hidden zone of a room: (overlay PNG bytes, pixel bbox) of the pixels that only show
    once that zone is found. The mod keeps a picture per combination of found zones (NAME__m<mask>):
    zone k = full picture minus the one with every zone found except k."""
    full = mask_all = (1 << nzones) - 1
    w, h, rows = read_png(os.path.join(mod, name + '.png'))
    out = []
    for k in range(nzones):
        f = os.path.join(mod, f'{name}__m{full & ~(1 << k)}.png')
        if not os.path.exists(f):
            continue
        w2, h2, other = read_png(f)
        if (w2, h2) != (w, h):
            continue
        img = [bytearray(w * 4) for _ in range(h)]
        x0, y0, x1, y1 = w, h, -1, -1
        for y in range(h):
            a, b, o = rows[y], other[y], img[y]
            for x in range(w):
                i = x * 4
                if a[i + 3] > 40 and (b[i + 3] < 40 or abs(a[i] - b[i]) > 30):
                    o[i:i + 4] = bytes((*SECRET_RGB, 255))
                    x0, y0, x1, y1 = min(x0, x), min(y0, y), max(x1, x), max(y1, y)
        if x1 < 0:
            continue
        tmp = os.path.join(os.environ.get('TEMP', '.'), '_zone_overlay.png')
        write_png(tmp, w, h, img)
        out.append((open(tmp, 'rb').read(), (x0, y0, x1 + 1, y1 + 1), (w, h)))
        os.remove(tmp)
    return out

MOD = r'D:\Ender Lilies modding\mod\DetailedMap\rooms'


TINT_ATTR = ''


def tint_defs(mod):
    """SVG filter that colours grey (game-style) pictures like the mod does in the game."""
    global TINT_ATTR
    path = os.path.join(mod, 'style.lua')
    if not os.path.exists(path):
        TINT_ATTR = ''
        return ''
    m = re.search(r'normal = \{ R = ([\d.]+), G = ([\d.]+), B = ([\d.]+)', open(path, encoding='utf-8').read())
    r, g, b = m.groups()
    TINT_ATTR = ' filter="url(#tint)"'
    return (f'<defs><filter id="tint"><feColorMatrix type="matrix" '
            f'values="{r} 0 0 0 0  0 {g} 0 0 0  0 0 {b} 0 0  0 0 0 1 0"/></filter></defs>')


def main():
    secrets = '--secrets' in sys.argv
    text = '--no-text' not in sys.argv
    hide = '--hide-secrets' in sys.argv
    args = [a for a in sys.argv[1:] if a not in ('--secrets', '--no-text', '--hide-secrets')]
    out = args[0] if len(args) > 0 else r'D:\Ender Lilies modding\preview\Mod_full_map.svg'
    S = float(args[1]) if len(args) > 1 else 0.3
    mod = args[2] if len(args) > 2 else MOD
    rooms_text = open(os.path.join(mod, 'rooms.lua'), encoding='utf-8').read()
    nzones = {}
    for line in rooms_text.splitlines():
        m = re.match(r'\s*(\w+) = \{', line)
        if m and 'zones = {' in line:
            zpart = line.split('zones = {', 1)[1]
            nzones[m[1]] = zpart.split('rest =')[0].count('y0 =')
    loc = parse(Pak(PAK).read('../../../EnderLilies/Content/Localization/StringTables/en-US/StringTables.locres'))
    room_names, area_names = loc.get('ST_GameMap', {}), loc.get('ST_AreaNames', {})

    rows = re.findall(r'(\w+) = \{ w = (\d+), h = (\d+), x = ([\d.-]+), y = ([\d.-]+), mw = ([\d.]+), mh = ([\d.]+)',
                      open(os.path.join(mod, 'rooms.lua'), encoding='utf-8').read())
    links_text = open(os.path.join(mod, 'links.lua'), encoding='utf-8').read()
    links = re.findall(r'\["([^"]+)"\] = \{ x = ([\d.-]+), y = ([\d.-]+), len = ([\d.]+), angle = ([\d.-]+)', links_text)
    # lines routed around rooms (tools/route_links.py): their corner points
    routes = {m[1]: [float(v) for v in m[2].split(',')]
              for m in re.finditer(r'\["([^"]+)"\] = \{[^\n]*?pts = \{ ([^}]*) \}', links_text)}
    # lines with an end inside a hidden zone (link_zones.py: za / zb)
    secret_links = {m[1] for m in re.finditer(r'\["([^"]+)"\] = \{[^\n]*?\bz[ab] = ', links_text)}
    M = 120
    x0 = min(float(r[3]) for r in rows) - M
    y0 = min(float(r[4]) for r in rows) - M - (60 if text else 0)
    W = (max(float(r[3]) + float(r[5]) for r in rows) - x0 + M) * S
    H = (max(float(r[4]) + float(r[6]) for r in rows) - y0 + M) * S + (40 if text else 0)

    def X(v):
        return (float(v) - x0) * S

    def Y(v):
        return (float(v) - y0) * S

    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W:.0f}" height="{H:.0f}" viewBox="0 0 {W:.0f} {H:.0f}">',
             '<style>text{font-family:Segoe UI,Arial,sans-serif}'
             '.an{font-size:26px;font-weight:700;fill:#f2d48a;paint-order:stroke;stroke:#0d121b;stroke-width:6px}'
             '.rn{font-size:12px;font-weight:600;fill:#ffffff;paint-order:stroke;stroke:#0d121b;stroke-width:4px}'
             '.h{font-size:24px;font-weight:600;fill:#dfe7f3}.lbl{font-size:14px;fill:#9fb3cc}</style>',
             tint_defs(mod),
             f'<rect width="{W:.0f}" height="{H:.0f}" fill="#0d121b"/>']
    if text:
        parts.append(f'<text x="20" y="34" class="h">Ender Lilies — детальна карта (розкладка мода DetailedMap)'
                     f'{" з прихованими зонами" if secrets else ""}</text>')
    # lines under the rooms (the mod draws them so in the game), dots on top
    dots = []
    for name, x, y, ln, ang in links:
        if hide and name in secret_links:
            continue
        x, y, ln, a = float(x), float(y), float(ln), math.radians(float(ang))
        x1, y1 = x - math.cos(a) * ln / 2, y - math.sin(a) * ln / 2
        x2, y2 = x + math.cos(a) * ln / 2, y + math.sin(a) * ln / 2
        if name in routes:
            v = routes[name]
            pl = ' '.join(f'{X(v[k]):.1f},{Y(v[k + 1]):.1f}' for k in range(0, len(v), 2))
            line = f'<polyline points="{pl}" fill="none" stroke="#c9d1dc" stroke-width="1.6" stroke-linejoin="round"/>'
        else:
            line = (f'<line x1="{X(x1):.1f}" y1="{Y(y1):.1f}" x2="{X(x2):.1f}" y2="{Y(y2):.1f}" stroke="#c9d1dc" '
                    f'stroke-width="1.6"/>')
        parts.append(line)
        dots.append(f'<circle cx="{X(x1):.1f}" cy="{Y(y1):.1f}" r="2.6" fill="#c9d1dc"/>'
                    f'<circle cx="{X(x2):.1f}" cy="{Y(y2):.1f}" r="2.6" fill="#c9d1dc"/>')
    areas = {}
    frames = []
    nsecret = 0
    for name, w, h, x, y, mw, mh in rows:
        pic = os.path.join(mod, name + '.png')
        if hide and os.path.exists(os.path.join(mod, name + '__m0.png')):
            pic = os.path.join(mod, name + '__m0.png')          # no hidden zone found yet
        b64 = base64.b64encode(open(pic, 'rb').read()).decode()
        parts.append(f'<image x="{X(x):.1f}" y="{Y(y):.1f}" width="{float(mw) * S:.1f}" height="{float(mh) * S:.1f}" '
                     f'preserveAspectRatio="none" href="data:image/png;base64,{b64}"{TINT_ATTR}/>')
        if secrets and nzones.get(name):
            for png, (px0, py0, px1, py1), (pw, ph) in zone_overlays(mod, name, nzones[name]):
                nsecret += 1
                ob = base64.b64encode(png).decode()
                parts.append(f'<image x="{X(x):.1f}" y="{Y(y):.1f}" width="{float(mw) * S:.1f}" '
                             f'height="{float(mh) * S:.1f}" preserveAspectRatio="none" '
                             f'href="data:image/png;base64,{ob}"/>')
                sx, sy = float(mw) / pw, float(mh) / ph
                fx0, fy0 = X(float(x) + px0 * sx) - 5, Y(float(y) + py0 * sy) - 5
                fx1, fy1 = X(float(x) + px1 * sx) + 5, Y(float(y) + py1 * sy) + 5
                frames.append(f'<rect x="{fx0:.1f}" y="{fy0:.1f}" width="{fx1 - fx0:.1f}" height="{fy1 - fy0:.1f}" '
                              f'rx="4" fill="none" stroke="rgb{SECRET_RGB}" stroke-width="1.5" '
                              f'stroke-dasharray="4 3" opacity="0.9"/>')
        a = name.split('_')[1]
        bx = areas.setdefault(a, [1e9, 1e9, -1e9, -1e9])
        bx[0] = min(bx[0], float(x)); bx[1] = min(bx[1], float(y))
        bx[2] = max(bx[2], float(x) + float(mw)); bx[3] = max(bx[3], float(y) + float(mh))
    parts += dots
    parts += frames
    # names of rooms that have one (rest points and landmarks), then the area names on top
    for name, w, h, x, y, mw, mh in (rows if text else []):
        nm = room_names.get(name)
        if nm:
            parts.append(f'<text x="{X(float(x) + float(mw) / 2):.1f}" y="{Y(y) - 4:.1f}" class="rn" '
                         f'text-anchor="middle">{nm}</text>')
    for a, (ax0, ay0, ax1, ay1) in (areas.items() if text else []):
        nm = area_names.get('area_' + a, a.capitalize())
        parts.append(f'<text x="{X((ax0 + ax1) / 2):.1f}" y="{Y(ay0) - 18:.1f}" class="an" text-anchor="middle">{nm}</text>')
    if text:
        parts.append(f'<text x="20" y="{H - 14:.0f}" class="lbl">Кімнати (у грі завершені стають помаранчевими), пунктир — ліфти, '
                 'світлі лінії з крапками — переходи між кімнатами. У грі видно лише відвідані кімнати.'
                 + (f' Фіолетові ділянки в пунктирних рамках — приховані зони за фальшивими стінами ({nsecret}): '
                    'у грі вони з\'являються, коли їх знайдеш.' if secrets else '') + '</text>')
    parts.append('</svg>')
    with open(out, 'w', encoding='utf-8') as f:
        f.write('\n'.join(parts))
    print(out, round(W), 'x', round(H), f'{os.path.getsize(out) / 1e6:.1f} MB')


if __name__ == '__main__':
    main()
