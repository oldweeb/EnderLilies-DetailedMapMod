"""Parse UE4 .locres (versions 0-3) into {namespace: {key: text}}."""
import struct
import sys

MAGIC = bytes.fromhex('0E147475674A03FC4A15909DC3377F1B')


def parse(b):
    o = 0

    def fstr():
        nonlocal o
        n, = struct.unpack_from('<i', b, o); o += 4
        if n >= 0:
            s = b[o:o + n - 1].decode('utf-8', 'replace') if n else ''; o += n
        else:
            s = b[o:o - 2 * n - 2].decode('utf-16-le'); o += -2 * n
        return s

    if b[:16] == MAGIC:
        ver = b[16]; o = 17
    else:
        ver = 0
    strings = None
    if ver >= 1:
        arr_off, = struct.unpack_from('<q', b, o); o += 8
        save = o
        o = arr_off
        n, = struct.unpack_from('<i', b, o); o += 4
        strings = []
        for _ in range(n):
            strings.append(fstr())
            if ver >= 2:
                o += 4  # ref count
        o = save
    if ver >= 2:
        o += 4  # entries count
    nns, = struct.unpack_from('<I', b, o); o += 4
    out = {}
    for _ in range(nns):
        if ver >= 2:
            o += 4
        ns = fstr()
        nk, = struct.unpack_from('<I', b, o); o += 4
        d = out.setdefault(ns, {})
        for _ in range(nk):
            if ver >= 2:
                o += 4
            key = fstr()
            o += 4  # source hash
            if ver >= 1:
                idx, = struct.unpack_from('<i', b, o); o += 4
                d[key] = strings[idx]
            else:
                d[key] = fstr()
    return out


if __name__ == '__main__':
    import os
    sys.path.insert(0, os.path.dirname(__file__))
    from pak import Pak
    sys.stdout.reconfigure(encoding='utf-8')
    pk = Pak(sys.argv[1])
    data = parse(pk.read(sys.argv[2]))
    nsf = sys.argv[3] if len(sys.argv) > 3 else ''
    kf = sys.argv[4] if len(sys.argv) > 4 else ''
    for ns, kv in data.items():
        if nsf and nsf != ns:
            continue
        for k, v in kv.items():
            if kf in k:
                print(f'{ns}\t{k}\t{v}')
