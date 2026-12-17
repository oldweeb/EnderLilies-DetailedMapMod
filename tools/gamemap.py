"""Read DT_GameMapData rows (room id -> map data)."""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
from uasset import Package, Reader  # noqa: E402

DT = r'D:\Ender Lilies modding\extracted\EnderLilies\Content\_Zenith\Gameplay\Data\DT_GameMapData.uasset'


def read_datatable(path):
    p = Package(path)
    idx = next(i for i, e in enumerate(p.exports) if e['class'] == 'DataTable')
    p.read_export(idx)
    r = Reader(p.data, p.exports[idx]['tail_offset'])
    if r.i32():  # UObject "has guid" flag after the tagged properties
        r.raw(16)
    n = r.i32()
    rows = {}
    for _ in range(n):
        name = p.fname(r)
        rows[name] = p.read_props(r)
    return rows


def game_map_rows():
    return read_datatable(DT)


if __name__ == '__main__':
    rows = game_map_rows()
    print(len(rows), 'rows')
    want = sys.argv[1:] or ['map_church_12']
    for k in want:
        print(k, rows.get(k))
