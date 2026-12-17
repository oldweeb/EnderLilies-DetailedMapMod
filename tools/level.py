"""Collect placed actors (class + world transform of root component) from a room's sublevels."""
import functools
import glob
import math
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
from uasset import Package  # noqa: E402

EXTRACTED = r'D:\Ender Lilies modding\extracted\EnderLilies\Content\_Zenith\Maps\AreaMaps'


def rot_matrix(pitch, yaw, roll):
    p, y, r = (math.radians(a) for a in (pitch, yaw, roll))
    sp, cp, sy, cy, sr, cr = math.sin(p), math.cos(p), math.sin(y), math.cos(y), math.sin(r), math.cos(r)
    return (
        (cp * cy, cp * sy, sp),
        (sr * sp * cy - cr * sy, sr * sp * sy + cr * cy, -sr * cp),
        (-(cr * sp * cy + sr * sy), cy * sr - cr * sp * sy, cr * cp),
    )


def transform(v, loc, rot, scale):
    """UE component transform: scale, then rotate (row-vector * M), then translate."""
    x, y, z = v[0] * scale[0], v[1] * scale[1], v[2] * scale[2]
    m = rot_matrix(*rot)
    return (
        x * m[0][0] + y * m[1][0] + z * m[2][0] + loc[0],
        x * m[0][1] + y * m[1][1] + z * m[2][1] + loc[1],
        x * m[0][2] + y * m[1][2] + z * m[2][2] + loc[2],
    )


class Actor:
    def __init__(self, level, cls, name, props, root_props, comps):
        self.level, self.cls, self.name = level, cls, name
        self.props, self.root, self.comps = props, root_props, comps
        self.loc = root_props.get('RelativeLocation', (0.0, 0.0, 0.0))
        self.rot = root_props.get('RelativeRotation', (0.0, 0.0, 0.0))
        self.scale = root_props.get('RelativeScale3D', (1.0, 1.0, 1.0))

    def __repr__(self):
        return f'<{self.cls} {self.name} @({self.loc[1]:.0f},{self.loc[2]:.0f}) s={self.scale}>'


def load_level(path):
    p = Package(path)
    level_name = os.path.splitext(os.path.basename(path))[0]
    props = {}
    for i, e in enumerate(p.exports):
        try:
            props[e['name'], p.obj_name(e['outer'])] = p.read_export(i)
        except Exception:
            props[e['name'], p.obj_name(e['outer'])] = {}
    actors = []
    for i, e in enumerate(p.exports):
        if p.obj_name(e['outer']) != 'PersistentLevel':
            continue
        ap = props[e['name'], 'PersistentLevel']
        comps = {k[0]: v for k, v in props.items() if k[1] == e['name']}
        root_ref = ap.get('RootComponent') or ''
        root_name = root_ref.split('.')[-1] if root_ref else ''
        root = comps.get(root_name, {})
        actors.append(Actor(level_name, e['class'], e['name'], ap, root, comps))
    return actors


@functools.lru_cache(maxsize=None)
def load_room(room):
    """room like 'Church_12' -> list of Actor from all its sublevels."""
    area = room.split('_')[0]
    actors = []
    for f in sorted(glob.glob(os.path.join(EXTRACTED, area, room, '*.umap'))):
        actors += load_level(f)
    return tuple(actors)


if __name__ == '__main__':
    from collections import Counter
    room = sys.argv[1] if len(sys.argv) > 1 else 'Church_12'
    acts = load_room(room)
    print(Counter((a.level.split('_')[-1], a.cls) for a in acts).most_common())
    for a in acts:
        if a.cls not in ('StaticMeshActor', 'Level', 'WorldSettings', 'Model', 'BP_EmulatedPointLight_C'):
            print(a.level, a)
