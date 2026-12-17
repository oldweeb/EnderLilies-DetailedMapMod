"""Dump key/value pairs of a legacy UE4 StringTable .uexp (scans for the table payload)."""
import struct, sys

def fstr(b, o):
    n = struct.unpack_from('<i', b, o)[0]; o += 4
    if n > 0:
        return b[o:o + n - 1].decode('utf-8', 'replace'), o + n
    if n < 0:
        n = -n
        return b[o:o + 2 * n - 2].decode('utf-16-le'), o + 2 * n
    return '', o

def dump(path):
    b = open(path, 'rb').read()
    # find namespace FString followed by a plausible count and key/value pairs
    for start in range(0, len(b) - 8):
        try:
            ns, o = fstr(b, start)
            if not ns or not ns.isprintable() or len(ns) > 200:
                continue
            cnt = struct.unpack_from('<i', b, o)[0]; o += 4
            if not (0 < cnt < 100000):
                continue
            pairs = []
            for _ in range(cnt):
                k, o = fstr(b, o); v, o = fstr(b, o)
                pairs.append((k, v))
            if all(k for k, _ in pairs):
                return ns, pairs
        except (struct.error, UnicodeDecodeError, OverflowError, MemoryError, ValueError):
            continue
    return None, []

if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    for f in sys.argv[1:]:
        ns, pairs = dump(f)
        print('===', f, 'namespace:', ns)
        for k, v in pairs:
            print(f'{k}\t{v}')
