"""Print the name map of a legacy (UE4.26) .uasset/.umap file."""
import struct, sys

def read_fstring(b, o):
    n = struct.unpack_from('<i', b, o)[0]; o += 4
    if n == 0:
        return '', o
    if n > 0:
        s = b[o:o + n - 1].decode('latin-1'); o += n
    else:
        n = -n; s = b[o:o + 2 * n - 2].decode('utf-16-le'); o += 2 * n
    return s, o

def name_map(path):
    b = open(path, 'rb').read()
    o = 4  # tag
    legacy = struct.unpack_from('<i', b, o)[0]; o += 4
    if legacy != -4:
        o += 4  # legacy ue3 version
    if legacy <= -8:
        o += 4  # ue5 version
    o += 4 * 2  # ue4 ver, licensee ver
    ncv = struct.unpack_from('<i', b, o)[0]; o += 4
    o += ncv * 20
    o += 4  # total header size
    _, o = read_fstring(b, o)  # folder name
    o += 4  # package flags
    name_count, name_off = struct.unpack_from('<ii', b, o)
    names = []
    p = name_off
    for _ in range(name_count):
        s, p = read_fstring(b, p)
        p += 4  # hashes
        names.append(s)
    return names

if __name__ == '__main__':
    for f in sys.argv[1:]:
        print('===', f)
        print(' | '.join(name_map(f)))
