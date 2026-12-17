"""Minimal reader for legacy (UE4.26, versioned/tagged) .uasset/.umap + .uexp pairs.

Enough to read exports and their tagged properties (vectors, rotators, names,
object references, simple structs/arrays). Not a full UE parser.
"""
import os
import struct


class Reader:
    def __init__(self, b, o=0):
        self.b, self.o = b, o

    def i32(self):
        v = struct.unpack_from('<i', self.b, self.o)[0]; self.o += 4; return v

    def u32(self):
        v = struct.unpack_from('<I', self.b, self.o)[0]; self.o += 4; return v

    def i64(self):
        v = struct.unpack_from('<q', self.b, self.o)[0]; self.o += 8; return v

    def u16(self):
        v = struct.unpack_from('<H', self.b, self.o)[0]; self.o += 2; return v

    def u8(self):
        v = self.b[self.o]; self.o += 1; return v

    def f32(self):
        v = struct.unpack_from('<f', self.b, self.o)[0]; self.o += 4; return v

    def raw(self, n):
        v = self.b[self.o:self.o + n]; self.o += n; return v

    def fstring(self):
        n = self.i32()
        if n == 0:
            return ''
        if n > 0:
            return self.raw(n)[:-1].decode('latin-1')
        return self.raw(-2 * n)[:-2].decode('utf-16-le')


class Package:
    def __init__(self, path):
        self.path = path
        hdr = open(path, 'rb').read()
        uexp = os.path.splitext(path)[0] + '.uexp'
        self.data = hdr + (open(uexp, 'rb').read() if os.path.exists(uexp) else b'')
        r = Reader(self.data)
        assert r.u32() == 0x9E2A83C1, 'bad tag'
        legacy = r.i32()
        if legacy != -4:
            r.i32()
        if legacy <= -8:
            r.i32()
        self.ue4ver = r.i32(); r.i32()
        for _ in range(r.i32()):
            r.raw(20)
        self.total_header = r.i32()
        r.fstring()
        self.pkg_flags = r.u32()
        name_count, name_off = r.i32(), r.i32()
        # LocalizationId is skipped for cooked (FilterEditorOnly) packages
        if not (self.pkg_flags & 0x80000000):
            r.fstring()
        r.i32(); r.i32()  # gatherable text
        export_count, export_off = r.i32(), r.i32()
        import_count, import_off = r.i32(), r.i32()
        self.unversioned = bool(self.pkg_flags & 0x2000)

        r2 = Reader(self.data, name_off)
        self.names = []
        for _ in range(name_count):
            self.names.append(r2.fstring()); r2.u32()

        r2.o = import_off
        self.imports = []
        for _ in range(import_count):
            cpkg = self.fname(r2); cname = self.fname(r2); outer = r2.i32(); name = self.fname(r2)
            self.imports.append({'class_package': cpkg, 'class': cname, 'outer': outer, 'name': name})

        r2.o = export_off
        self.exports = []
        for _ in range(export_count):
            e = {}
            e['class_index'] = r2.i32(); e['super'] = r2.i32(); e['template'] = r2.i32()
            e['outer'] = r2.i32(); e['name'] = self.fname(r2); r2.u32()
            e['size'] = r2.i64(); e['offset'] = r2.i64()
            r2.raw(4 * 3 + 16 + 4 + 4 * 2 + 4 * 5)
            self.exports.append(e)
        for e in self.exports:
            e['class'] = self.obj_name(e['class_index'])

    # ---- names / references
    def fname(self, r):
        idx, num = r.i32(), r.i32()
        n = self.names[idx]
        return f'{n}_{num - 1}' if num else n

    def obj_name(self, idx):
        if idx == 0:
            return None
        if idx < 0:
            return self.imports[-idx - 1]['name']
        return self.exports[idx - 1]['name']

    def obj_path(self, idx):
        parts = []
        while idx:
            if idx < 0:
                imp = self.imports[-idx - 1]; parts.append(imp['name']); idx = imp['outer']
            else:
                exp = self.exports[idx - 1]; parts.append(exp['name']); idx = exp['outer']
        return '.'.join(reversed(parts))

    # ---- properties
    def read_export(self, i):
        e = self.exports[i]
        r = Reader(self.data, e['offset'])
        props = self.read_props(r)
        e['tail_offset'] = r.o
        return props

    def read_props(self, r):
        if self.unversioned:
            raise RuntimeError('unversioned properties are not supported')
        props = {}
        while True:
            name = self.fname(r)
            if name == 'None':
                break
            ptype = self.fname(r)
            size = r.i32(); aidx = r.i32()
            tag = {}
            if ptype == 'StructProperty':
                tag['struct'] = self.fname(r); r.raw(16)
            elif ptype == 'BoolProperty':
                tag['bool'] = r.u8()
            elif ptype in ('ByteProperty', 'EnumProperty'):
                tag['enum'] = self.fname(r)
            elif ptype in ('ArrayProperty', 'SetProperty'):
                tag['inner'] = self.fname(r)
            elif ptype == 'MapProperty':
                tag['inner'] = self.fname(r); tag['value'] = self.fname(r)
            if r.u8():
                r.raw(16)
            start = r.o
            try:
                val = self.read_value(r, ptype, tag, size)
            except Exception as ex:  # keep going on anything unexpected
                val = ('<error>', str(ex))
            r.o = start + size
            key = name if aidx == 0 else f'{name}[{aidx}]'
            props[key] = val
        return props

    def read_value(self, r, ptype, tag, size):
        if ptype == 'BoolProperty':
            return bool(tag['bool'])
        if ptype == 'IntProperty':
            return r.i32()
        if ptype == 'UInt32Property':
            return r.u32()
        if ptype == 'FloatProperty':
            return r.f32()
        if ptype in ('NameProperty',):
            return self.fname(r)
        if ptype == 'StrProperty':
            return r.fstring()
        if ptype == 'ObjectProperty':
            return self.obj_path(r.i32())
        if ptype == 'SoftObjectProperty':
            p = self.fname(r); r.fstring(); return p
        if ptype == 'EnumProperty':
            return self.fname(r)
        if ptype == 'ByteProperty':
            return self.fname(r) if tag['enum'] != 'None' else r.u8()
        if ptype == 'StructProperty':
            return self.read_struct(r, tag['struct'], size)
        if ptype == 'ArrayProperty':
            n = r.i32()
            inner = tag['inner']
            if inner == 'StructProperty':
                # inner tag
                self.fname(r); self.fname(r); r.i32(); r.i32()
                sname = self.fname(r); r.raw(16); r.u8()
                return [self.read_struct(r, sname, None) for _ in range(n)]
            return [self.read_value(r, inner, {'enum': 'None', 'bool': 0}, None) for _ in range(n)]
        return ('<raw>', ptype, size)

    def read_struct(self, r, sname, size):
        if sname in ('Vector', 'Rotator'):
            return (r.f32(), r.f32(), r.f32())
        if sname == 'Vector2D':
            return (r.f32(), r.f32())
        if sname in ('Quat', 'Vector4', 'Plane'):
            return (r.f32(), r.f32(), r.f32(), r.f32())
        if sname == 'LinearColor':
            return (r.f32(), r.f32(), r.f32(), r.f32())
        if sname == 'Color':
            return tuple(r.raw(4))
        if sname == 'IntPoint':
            return (r.i32(), r.i32())
        if sname == 'Box':
            v = (r.f32(), r.f32(), r.f32(), r.f32(), r.f32(), r.f32()); r.u8(); return v
        if sname == 'Guid':
            return r.raw(16).hex()
        if sname == 'SoftObjectPath':
            p = self.fname(r); r.fstring(); return p
        return self.read_props(r)
