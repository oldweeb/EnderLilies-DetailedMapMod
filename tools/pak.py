"""Read-only reader for UE4.26 .pak (version 11) files: list entries and extract one."""
import struct
import sys
import zlib


class Pak:
    def __init__(self, path):
        self.f = open(path, 'rb')
        f = self.f
        f.seek(-221, 2)
        foot = f.read(221)
        guid, enc, magic, ver, idx_off, idx_size = struct.unpack_from('<16sBIiqq', foot, 0)
        assert magic == 0x5A6F12E1, 'not a pak'
        assert not enc, 'encrypted index'
        self.version = ver
        self.comp = [foot[61 + i * 32:61 + (i + 1) * 32].split(b'\0')[0].decode() for i in range(5)]
        f.seek(idx_off)
        idx = f.read(idx_size)
        o = 0

        def fstr():
            nonlocal o
            n = struct.unpack_from('<i', idx, o)[0]; o += 4
            if n >= 0:
                s = idx[o:o + n - 1].decode('latin-1') if n else ''; o += n
            else:
                s = idx[o:o - 2 * n - 2].decode('utf-16-le'); o += -2 * n
            return s
        self.mount = fstr()
        n_entries, = struct.unpack_from('<i', idx, o); o += 4
        o += 8  # path hash seed
        has_phi, = struct.unpack_from('<i', idx, o); o += 4
        if has_phi:
            o += 8 + 8 + 20
        has_fdi, = struct.unpack_from('<i', idx, o); o += 4
        fdi_off, fdi_size = struct.unpack_from('<qq', idx, o); o += 16 + 20
        enc_size, = struct.unpack_from('<i', idx, o); o += 4
        self.encoded = idx[o:o + enc_size]; o += enc_size
        assert has_fdi, 'no full directory index'
        f.seek(fdi_off)
        d = f.read(fdi_size)
        p = 0

        def dstr():
            nonlocal p
            n = struct.unpack_from('<i', d, p)[0]; p += 4
            if n >= 0:
                s = d[p:p + n - 1].decode('latin-1') if n else ''; p += n
            else:
                s = d[p:p - 2 * n - 2].decode('utf-16-le'); p += -2 * n
            return s
        self.files = {}
        ndirs, = struct.unpack_from('<i', d, p); p += 4
        for _ in range(ndirs):
            dname = dstr()
            nf, = struct.unpack_from('<i', d, p); p += 4
            for _ in range(nf):
                fname = dstr()
                loc, = struct.unpack_from('<i', d, p); p += 4
                self.files[self.mount + dname + fname] = loc

    def _decode(self, loc):
        b, o = self.encoded, loc
        v, = struct.unpack_from('<I', b, o); o += 4
        bs = v & 0x3f
        if bs == 0x3f:
            bs, = struct.unpack_from('<I', b, o); o += 4
        else:
            bs <<= 11
        nblocks = (v >> 6) & 0xffff
        encrypted = (v >> 22) & 1
        comp = (v >> 23) & 0x3f

        def num(bit):
            nonlocal o
            if (v >> bit) & 1:
                x, = struct.unpack_from('<I', b, o); o += 4
            else:
                x, = struct.unpack_from('<Q', b, o); o += 8
            return x
        offset = num(31)
        usize = num(30)
        size = num(29) if comp else usize
        blocks = []
        # serialized FPakEntry header that precedes the data
        hdr = 8 + 8 + 8 + 4 + 20 + (4 + 16 * nblocks if comp else 0) + 1 + 4
        if nblocks == 1 and not encrypted:
            blocks = [size]
        else:
            for _ in range(nblocks):
                x, = struct.unpack_from('<I', b, o); o += 4
                blocks.append(x)
        return dict(offset=offset, usize=usize, size=size, comp=comp, enc=encrypted,
                    blocks=blocks, hdr=hdr, bs=bs)

    def read(self, path):
        e = self._decode(self.files[path])
        assert not e['enc'], 'encrypted entry'
        self.f.seek(e['offset'] + e['hdr'])
        if not e['comp']:
            return self.f.read(e['usize'])
        method = self.comp[e['comp'] - 1]
        assert method.lower() == 'zlib', method
        out = bytearray()
        for bsz in e['blocks']:
            chunk = self.f.read(bsz)
            out += zlib.decompress(chunk)
        return bytes(out[:e['usize']])


if __name__ == '__main__':
    pk = Pak(sys.argv[1])
    print('version', pk.version, 'mount', pk.mount, 'files', len(pk.files), 'compression', pk.comp)
    pat = sys.argv[2] if len(sys.argv) > 2 else ''
    for k in pk.files:
        if pat.lower() in k.lower():
            print(k)
