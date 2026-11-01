"""Minimal reader/editor for cooked UE4.27 .uasset/.uexp pairs (tagged properties).

Parses the package summary, name map, imports and exports, then the tagged
properties of every export.  Each parsed leaf remembers its byte offset inside
the .uexp so values can be patched in place; the header can be rebuilt when
names are added or export data changes size.

usage:
  py -I uasset.py dump <file.uasset> [filter]
"""
import struct, sys, os

TAG = 0x9E2A83C1

# structs that 4.27 serializes natively (not as tagged properties)
BINARY_STRUCTS = {
    'Vector': 12, 'Vector2D': 8, 'Vector4': 16, 'IntPoint': 8, 'IntVector': 12,
    'Rotator': 12, 'Quat': 16, 'Color': 4, 'LinearColor': 16, 'Guid': 16,
    'Box': 25, 'Box2D': 17, 'Plane': 16, 'DateTime': 8, 'Timespan': 8,
    'FrameNumber': 4, 'NavAgentSelector': 4, 'RichCurveKey': 28,
    'PerPlatformFloat': 5, 'PerPlatformInt': 8, 'PerPlatformBool': 2,
    'SoftObjectPath': None, 'SoftClassPath': None, 'GameplayTagContainer': None,
    'SmartName': None, 'MovieSceneFloatChannel': None, 'FontData': None,
}


class Buf:
    def __init__(s, b, o=0): s.b, s.o = b, o
    def take(s, fmt):
        v = struct.unpack_from(fmt, s.b, s.o); s.o += struct.calcsize(fmt)
        return v if len(v) > 1 else v[0]
    def i32(s): return s.take('<i')
    def u32(s): return s.take('<I')
    def i64(s): return s.take('<q')
    def u8(s): return s.take('<B')
    def raw(s, n):
        if s.o + n > len(s.b): raise ValueError('read past end')
        v = s.b[s.o:s.o + n]; s.o += n; return v
    def fstr(s):
        n = s.i32()
        if n == 0: return ''
        if n < 0:
            if -n > 65536: raise ValueError('bad string')
            return s.raw(-n * 2).decode('utf-16-le')[:-1]
        if n > 65536: raise ValueError('bad string')
        return s.raw(n)[:-1].decode('latin-1')


def w_fstr(v):
    if v == '': return struct.pack('<i', 0)
    try:
        b = v.encode('ascii') + b'\0'; return struct.pack('<i', len(b)) + b
    except UnicodeEncodeError:
        b = (v + '\0').encode('utf-16-le'); return struct.pack('<i', -(len(b) // 2)) + b


class Prop:
    """One parsed property.  `off` is the offset of the value bytes in the
    uexp, `size` their length; `kids` holds struct/array members."""
    __slots__ = ('name', 'type', 'sub', 'off', 'size', 'tag_off', 'value', 'kids', 'idx')

    def __init__(s, **k):
        s.kids = []; s.value = None; s.sub = None; s.idx = 0
        for a, b in k.items(): setattr(s, a, b)


class Package:
    def __init__(s, path):
        s.path = path
        s.ua = open(path, 'rb').read()
        ue = os.path.splitext(path)[0] + '.uexp'
        s.ue = bytearray(open(ue, 'rb').read()) if os.path.exists(ue) else bytearray()
        s._summary()
        s.exports_props = {}

    # ---- header -------------------------------------------------------
    def _summary(s):
        b = Buf(s.ua); h = s.h = {}
        assert b.u32() == TAG
        h['legacy'] = b.i32(); assert h['legacy'] == -7, h['legacy']
        h['ue3'] = b.i32(); h['ue4'] = b.i32(); h['lic'] = b.i32()
        ncv = b.i32(); h['custom'] = b.raw(ncv * 20)
        h['total'] = b.i32(); h['folder'] = b.fstr(); h['flags'] = b.u32()
        assert h['flags'] & 0x80000000, 'not cooked'
        assert not h['flags'] & 0x2000, 'unversioned properties not supported'
        h['name_count'], h['name_off'] = b.i32(), b.i32()
        h['gath_count'], h['gath_off'] = b.i32(), b.i32()
        h['exp_count'], h['exp_off'] = b.i32(), b.i32()
        h['imp_count'], h['imp_off'] = b.i32(), b.i32()
        h['dep_off'] = b.i32()
        h['soft_count'], h['soft_off'] = b.i32(), b.i32()
        h['search_off'] = b.i32(); h['thumb_off'] = b.i32()
        h['guid'] = b.raw(16)
        h['gens'] = [b.take('<ii') for _ in range(b.i32())]
        h['eng1'] = b.raw(10); h['eng1b'] = b.fstr()
        h['eng2'] = b.raw(10); h['eng2b'] = b.fstr()
        h['cflags'] = b.u32(); assert b.i32() == 0
        h['source'] = b.u32()
        h['addpk'] = [b.fstr() for _ in range(b.i32())]
        h['ar_off'] = b.i32(); h['bulk_off'] = b.i64(); h['wt_off'] = b.i32()
        h['chunks'] = [b.i32() for _ in range(b.i32())]
        h['pre_count'], h['pre_off'] = b.i32(), b.i32()
        s.summary_end = b.o
        b.o = h['name_off']; s.names = []
        for _ in range(h['name_count']):
            s.names.append(b.fstr()); b.raw(4)
        s.name_idx = {n: i for i, n in enumerate(s.names)}
        b.o = h['imp_off']; s.imports = []
        for _ in range(h['imp_count']):
            cp, cpn, cn, cnn, outer, on, onn = b.take('<iiiiiii')
            s.imports.append(dict(class_pkg=s.names[cp], cls=s.names[cn], outer=outer,
                                  name=s.fname(on, onn)))
        b.o = h['exp_off']; s.exports = []
        for _ in range(h['exp_count']):
            e = dict(hdr_off=b.o)
            e['cls'], e['super'], e['tmpl'], e['outer'] = b.take('<iiii')
            on, onn = b.take('<ii'); e['name'] = s.fname(on, onn)
            e['flags'] = b.u32(); e['size'], e['off'] = b.take('<qq')
            b.raw(104 - 44)
            s.exports.append(e)
        # raw sections between the export map and the end of the header, kept verbatim
        s.tail = s.ua[h['dep_off']:h['total']]

    def fname(s, i, n=0):
        nm = s.names[i]
        return nm if n == 0 else '%s_%d' % (nm, n - 1)

    def ref(s, i):
        if i == 0: return 'null'
        if i < 0: return s.imports[-i - 1]['name']
        return s.exports[i - 1]['name']

    def exp_class(s, e):
        return s.ref(e['cls'])

    # ---- properties ---------------------------------------------------
    def rd_fname(s, b):
        i, n = b.take('<ii')
        if not 0 <= i < len(s.names): raise ValueError('name idx %d' % i)
        return s.fname(i, n)

    def props(s, ei):
        if ei in s.exports_props: return s.exports_props[ei]
        e = s.exports[ei]
        start = e['off'] - s.h['total']
        b = Buf(s.ue, start)
        try:
            r = s.read_tagged(b, start + e['size'])
        except Exception as ex:
            r = None
        s.exports_props[ei] = r
        return r

    def read_tagged(s, b, end):
        out = []
        while True:
            tag_off = b.o
            name = s.rd_fname(b)
            if name == 'None': return out
            typ = s.rd_fname(b)
            if not typ.endswith('Property'): raise ValueError('bad type ' + typ)
            size, idx = b.i32(), b.i32()
            sub = None
            if typ == 'StructProperty':
                sub = s.rd_fname(b); b.raw(16)
            elif typ == 'BoolProperty':
                bv = b.u8()
            elif typ in ('ByteProperty', 'EnumProperty', 'ArrayProperty', 'SetProperty'):
                sub = s.rd_fname(b)
            elif typ == 'MapProperty':
                sub = (s.rd_fname(b), s.rd_fname(b))
            if b.u8(): b.raw(16)
            off = b.o
            if off + size > end: raise ValueError('prop past end')
            p = Prop(name=name, type=typ, sub=sub, off=off, size=size, tag_off=tag_off, idx=idx)
            if typ == 'BoolProperty':
                p.value = bool(bv); p.off = off - 2  # value lives in the tag
                p.size = 0
            else:
                s.read_value(p, Buf(s.ue, off), off + size)
            b.o = off + size
            out.append(p)

    def read_value(s, p, b, end):
        t = p.type
        if t == 'FloatProperty': p.value = b.take('<f')
        elif t == 'DoubleProperty': p.value = b.take('<d')
        elif t in ('IntProperty',): p.value = b.i32()
        elif t == 'Int64Property': p.value = b.i64()
        elif t == 'UInt32Property': p.value = b.u32()
        elif t == 'Int16Property': p.value = b.take('<h')
        elif t == 'UInt16Property': p.value = b.take('<H')
        elif t == 'Int8Property': p.value = b.take('<b')
        elif t in ('ByteProperty', 'EnumProperty'):
            p.value = b.u8() if p.size == 1 else s.rd_fname(b)
        elif t == 'NameProperty': p.value = s.rd_fname(b)
        elif t == 'StrProperty': p.value = b.fstr()
        elif t in ('ObjectProperty', 'ClassProperty', 'WeakObjectProperty', 'LazyObjectProperty',
                   'InterfaceProperty'):
            p.value = s.ref(b.i32())
        elif t in ('SoftObjectProperty', 'SoftClassProperty'):
            p.value = s.rd_fname(b) + ':' + b.fstr()
        elif t == 'StructProperty':
            s.read_struct(p, p.sub, b, end)
        elif t == 'ArrayProperty':
            s.read_array(p, b, end)
        else:
            p.value = '<%d bytes>' % p.size

    def read_struct(s, p, sname, b, end):
        bs = BINARY_STRUCTS.get(sname, 0)
        if sname in BINARY_STRUCTS:
            if sname in ('Vector', 'Rotator', 'Vector2D', 'Vector4', 'Quat', 'LinearColor', 'Plane'):
                n = BINARY_STRUCTS[sname] // 4
                vals = struct.unpack_from('<%df' % n, b.b, b.o)
                for i, v in enumerate(vals):
                    p.kids.append(Prop(name='xyzw'[i] if n <= 4 else str(i), type='FloatProperty',
                                       off=b.o + i * 4, size=4, value=v, tag_off=None))
                p.value = vals
            elif sname in ('IntPoint', 'IntVector'):
                p.value = struct.unpack_from('<%di' % (BINARY_STRUCTS[sname] // 4), b.b, b.o)
            else:
                p.value = '<%s>' % sname
            return
        save = b.o
        try:
            p.kids = s.read_tagged(b, end)
        except Exception:
            b.o = save; p.kids = []; p.value = '<opaque %s>' % sname

    def read_array(s, p, b, end):
        n = b.i32(); inner = p.sub; p.value = []
        if inner == 'StructProperty':
            tag_off = b.o
            s.rd_fname(b); s.rd_fname(b); isz = b.i32(); b.i32()
            sname = s.rd_fname(b); b.raw(16)
            if b.u8(): b.raw(16)
            p.value = sname
            for i in range(n):
                k = Prop(name='[%d]' % i, type='StructProperty', sub=sname, off=b.o, size=0, tag_off=None)
                s.read_struct(k, sname, b, end)
                if sname in BINARY_STRUCTS:
                    sz = BINARY_STRUCTS[sname] or (isz // max(n, 1))
                    b.o += sz
                elif k.value and str(k.value).startswith('<opaque'):
                    break
                p.kids.append(k)
            return
        sizes = {'FloatProperty': 4, 'IntProperty': 4, 'ObjectProperty': 4, 'ClassProperty': 4,
                 'NameProperty': 8, 'UInt32Property': 4, 'Int64Property': 8, 'BoolProperty': 1}
        for i in range(n):
            k = Prop(name='[%d]' % i, type=inner, off=b.o, size=sizes.get(inner, 0), tag_off=None)
            if inner == 'ByteProperty':
                k.size = (end - b.o) // max(n - i, 1)
            if inner in ('StrProperty',):
                st = b.o; k.value = b.fstr(); k.size = b.o - st; p.kids.append(k); continue
            if inner in ('SoftObjectProperty', 'SoftClassProperty'):
                st = b.o; k.value = s.rd_fname(b) + ':' + b.fstr(); k.size = b.o - st
                p.kids.append(k); continue
            if inner == 'BoolProperty':
                k.value = bool(b.u8())
            elif inner == 'EnumProperty' or (inner == 'ByteProperty' and k.size == 8):
                k.value = s.rd_fname(b); k.size = 8
            elif k.size == 0:
                p.value = '<%d x %s>' % (n, inner); return
            else:
                s.read_value(k, b, end); b.o = k.off + k.size
            p.kids.append(k)

    # ---- walking ----------------------------------------------------------
    def walk(s, props, path=''):
        for p in props or []:
            nm = path + ('.' if path and not p.name.startswith('[') else '') + p.name
            if p.idx: nm += '{%d}' % p.idx
            yield nm, p
            if p.kids: yield from s.walk(p.kids, nm)

    def all_props(s):
        for i, e in enumerate(s.exports):
            for nm, p in s.walk(s.props(i)):
                yield i, nm, p

    # ---- editing ----------------------------------------------------------
    def set_float(s, p, v):
        assert p.type == 'FloatProperty' and p.size == 4
        struct.pack_into('<f', s.ue, p.off, v); p.value = v

    def set_int(s, p, v):
        assert p.type == 'IntProperty' and p.size == 4
        struct.pack_into('<i', s.ue, p.off, v); p.value = v

    def save(s, out_path):
        os.makedirs(os.path.dirname(out_path), exist_ok=True)
        open(out_path, 'wb').write(s.ua)
        open(os.path.splitext(out_path)[0] + '.uexp', 'wb').write(s.ue)


def dump(path, flt=''):
    pk = Package(path)
    for i, e in enumerate(pk.exports):
        print('== export %d %s (%s) size=%d' % (i + 1, e['name'], pk.exp_class(e), e['size']))
        props = pk.props(i)
        if props is None:
            print('   <unparsed>'); continue
        for nm, p in pk.walk(props):
            if flt.lower() in nm.lower():
                v = p.value
                if isinstance(v, float): v = round(v, 4)
                print('   %s : %s = %s' % (nm, p.type.replace('Property', ''), v))


if __name__ == '__main__':
    if sys.argv[1] == 'dump':
        dump(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else '')
