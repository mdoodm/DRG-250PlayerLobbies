"""Rebuild a cooked UE4.27 .uasset/.uexp pair after structural edits.

Supported edits on top of a parsed uasset.Package (_tools/uasset.py):
  - append names to the name map
  - append imports
  - replace the serialized data of exports (size may change)
  - append preload dependencies to an export's dependency groups
Everything else in the header is copied verbatim; offsets are recomputed.
"""
import os, struct, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(1, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '_tools'))  # uasset.py
from uasset import Package, Buf

# standard reflected CRC32 table (FCrc::CRCTablesSB8[0])
_T = []
for i in range(256):
    c = i
    for _ in range(8): c = (c >> 1) ^ 0xEDB88320 if c & 1 else c >> 1
    _T.append(c)

# MSB-first table (FCrc::CRCTable_DEPRECATED)
_TD = []
for i in range(256):
    c = i << 24
    for _ in range(8): c = ((c << 1) ^ 0x04C11DB7) if c & 0x80000000 else (c << 1)
    _TD.append(c & 0xFFFFFFFF)


def strihash_deprecated(s):
    """ANSI variant: name map entries are ANSI strings."""
    h = 0
    for b in s.upper().encode('latin-1'):
        h = ((h >> 8) & 0x00FFFFFF) ^ _TD[(h ^ b) & 0xFF]
    return h


def strcrc32(s):
    crc = 0xFFFFFFFF
    for ch in s:
        c = ord(ch)
        for _ in range(4):
            crc = (crc >> 8) ^ _T[(crc ^ c) & 0xFF]; c >>= 8
    return crc ^ 0xFFFFFFFF


def name_entry(s):
    b = s.encode('ascii') + b'\0'
    return struct.pack('<i', len(b)) + b + struct.pack('<HH', strihash_deprecated(s) & 0xFFFF,
                                                      strcrc32(s) & 0xFFFF)


def summary_offsets(ua):
    """Byte offsets of the summary fields we rewrite."""
    b = Buf(ua); f = {}
    b.raw(20); ncv = b.i32(); b.raw(ncv * 20)
    f['total'] = b.o; b.i32(); b.fstr(); b.u32()
    for k in ('name_count', 'name_off', 'gath_count', 'gath_off', 'exp_count', 'exp_off',
              'imp_count', 'imp_off', 'dep_off', 'soft_count', 'soft_off', 'search_off', 'thumb_off'):
        f[k] = b.o; b.i32()
    b.raw(16)
    ng = b.i32(); f['gens'] = b.o; b.raw(ng * 8)
    b.raw(10); b.fstr(); b.raw(10); b.fstr()
    b.u32(); b.i32(); b.u32()
    for _ in range(b.i32()): b.fstr()
    f['ar_off'] = b.o; b.i32()
    f['bulk_off'] = b.o; b.i64()
    f['wt_off'] = b.o; b.i32()
    for _ in range(b.i32()): b.i32()
    f['pre_count'] = b.o; b.i32(); f['pre_off'] = b.o; b.i32()
    f['end'] = b.o
    return f


class Writer:
    def __init__(s, pk):
        s.pk = pk
        s.new_names = []
        s.new_imports = []          # raw 28-byte entries
        s.export_data = {}          # export index -> bytes
        s.extra_deps = {}           # export index -> {group: [pkg indices]}

    # -- edits -----------------------------------------------------------
    def name(s, n):
        """Index of name n, adding it if needed."""
        if n in s.pk.name_idx: return s.pk.name_idx[n]
        if n in s.new_names: return len(s.pk.names) + s.new_names.index(n)
        s.new_names.append(n); return len(s.pk.names) + len(s.new_names) - 1

    def add_import(s, class_pkg, cls, outer, obj_name):
        """Append an import, returns its FPackageIndex (negative)."""
        for i, imp in enumerate(s.pk.imports):
            if imp['class_pkg'] == class_pkg and imp['cls'] == cls and imp['outer'] == outer \
                    and imp['name'] == obj_name:
                return -(i + 1)
        e = struct.pack('<iiiiiii', s.name(class_pkg), 0, s.name(cls), 0, outer, s.name(obj_name), 0)
        s.new_imports.append(e)
        return -(len(s.pk.imports) + len(s.new_imports))

    def export_bytes(s, ei):
        if ei in s.export_data: return bytearray(s.export_data[ei])
        e = s.pk.exports[ei]; st = e['off'] - s.pk.h['total']
        return bytearray(s.pk.ue[st:st + e['size']])

    def set_export(s, ei, data):
        s.export_data[ei] = bytes(data)

    def add_deps(s, ei, group, idxs):
        """group: 0 SerializationBeforeSerialization, 1 CreateBeforeSerialization,
        2 SerializationBeforeCreate, 3 CreateBeforeCreate."""
        s.extra_deps.setdefault(ei, {}).setdefault(group, []).extend(idxs)

    # -- build -----------------------------------------------------------
    def build(s):
        pk, h, ua = s.pk, s.pk.h, s.pk.ua
        f = summary_offsets(ua)
        assert f['end'] == pk.summary_end == h['name_off']
        assert h['gath_count'] == 0 and h['soft_count'] == 0 and h['wt_off'] == 0
        # sections, in file order
        order = sorted((h[k], k) for k in ('name_off', 'imp_off', 'exp_off', 'dep_off', 'ar_off',
                                           'pre_off') if h[k])
        assert [k for _, k in order] == ['name_off', 'imp_off', 'exp_off', 'dep_off', 'ar_off', 'pre_off'], order
        assert h['pre_off'] + 4 * h['pre_count'] == h['total']
        for k in ('search_off', 'thumb_off'):
            assert h[k] == 0, k

        names_blob = ua[h['name_off']:h['imp_off']] + b''.join(name_entry(n) for n in s.new_names)
        imps_blob = ua[h['imp_off']:h['exp_off']] + b''.join(s.new_imports)
        mid_blob = ua[h['dep_off']:h['pre_off']]          # depends map + asset registry data

        # preload dependencies, rebuilt per export
        pre = list(struct.unpack_from('<%di' % h['pre_count'], ua, h['pre_off']))
        exp_deps = []
        for i, e in enumerate(pk.exports):
            first, *cnt = struct.unpack_from('<5i', ua, e['hdr_off'] + 84)
            groups, p = [], first
            for c in cnt:
                groups.append(pre[p:p + c] if first >= 0 else []); p += c
            for g, idxs in s.extra_deps.get(i, {}).items():
                groups[g] = groups[g] + idxs
            exp_deps.append((first, groups))
        new_pre = []
        order_by_first = sorted(range(len(pk.exports)), key=lambda i: (exp_deps[i][0] < 0, exp_deps[i][0]))
        firsts = {}
        for i in order_by_first:
            first, groups = exp_deps[i]
            if first < 0 and not any(groups): firsts[i] = -1; continue
            firsts[i] = len(new_pre)
            for g in groups: new_pre += g
        pre_blob = struct.pack('<%di' % len(new_pre), *new_pre)

        # export data in uexp order
        by_off = sorted(range(len(pk.exports)), key=lambda i: pk.exports[i]['off'])
        tail_start = max(e['off'] + e['size'] for e in pk.exports) - h['total']
        data = {i: s.export_bytes(i) for i in by_off}

        exps_size = 104 * len(pk.exports)
        name_off = h['name_off']
        imp_off = name_off + len(names_blob)
        exp_off = imp_off + len(imps_blob)
        dep_off = exp_off + exps_size
        delta_mid = dep_off - h['dep_off']
        ar_off = h['ar_off'] + delta_mid
        pre_off = h['pre_off'] + delta_mid
        total = pre_off + len(pre_blob)

        cursor = 0; new_off = {}
        for i in by_off:
            new_off[i] = total + cursor; cursor += len(data[i])
        exports_blob = bytearray()
        for i, e in enumerate(pk.exports):
            raw = bytearray(ua[e['hdr_off']:e['hdr_off'] + 104])
            struct.pack_into('<qq', raw, 28, len(data[i]), new_off[i])
            first, groups = exp_deps[i]
            struct.pack_into('<5i', raw, 84, firsts[i], *[len(g) for g in groups])
            exports_blob += raw

        summ = bytearray(ua[:h['name_off']])
        def put(k, v, fmt='<i'): struct.pack_into(fmt, summ, f[k], v)
        put('total', total); put('name_count', len(pk.names) + len(s.new_names)); put('name_off', name_off)
        put('exp_off', exp_off); put('imp_count', len(pk.imports) + len(s.new_imports)); put('imp_off', imp_off)
        put('dep_off', dep_off); put('ar_off', ar_off); put('pre_count', len(new_pre)); put('pre_off', pre_off)
        put('bulk_off', total + cursor, '<q')
        gx, gn = struct.unpack_from('<ii', summ, f['gens'])
        assert (gx, gn) == (len(pk.exports), len(pk.names)), (gx, gn)
        struct.pack_into('<ii', summ, f['gens'], gx, len(pk.names) + len(s.new_names))

        new_ua = bytes(summ) + names_blob + imps_blob + bytes(exports_blob) + mid_blob + pre_blob
        assert len(new_ua) == total, (len(new_ua), total)
        new_ue = b''.join(bytes(data[i]) for i in by_off) + bytes(pk.ue[tail_start:])
        return new_ua, new_ue

    def save(s, out_uasset):
        ua, ue = s.build()
        os.makedirs(os.path.dirname(out_uasset), exist_ok=True)
        open(out_uasset, 'wb').write(ua)
        open(os.path.splitext(out_uasset)[0] + '.uexp', 'wb').write(ue)


def selftest(path):
    """Round trip without edits must be byte-identical; also checks name hashes."""
    pk = Package(path)
    w = Writer(pk)
    ua, ue = w.build()
    same = ua == pk.ua and ue == bytes(pk.ue)
    # name hash check on the original name map
    b = Buf(pk.ua, pk.h['name_off']); bad = 0
    for n in pk.names:
        st = b.o; b.fstr(); hv = struct.unpack_from('<HH', pk.ua, b.o); b.raw(4)
        if hv != (strihash_deprecated(n) & 0xFFFF, strcrc32(n) & 0xFFFF): bad += 1
    return same, bad, len(pk.names)


if __name__ == '__main__':
    for p in sys.argv[1:]:
        print(p, selftest(p))
