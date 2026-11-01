"""Minimal UE4.27 pak (v11) reader/writer, stdlib only.

Reader: lists and extracts entries (zlib or stored).
Writer: builds an uncompressed v11 pak with encoded entries, path-hash index
and full directory index, like the stock UnrealPak output.

usage:
  py -I upak.py list  <pak> [substring]
  py -I upak.py get   <pak> <outdir> <substring-or-@listfile>...
  py -I upak.py pack  <srcdir> <out.pak> [mount=../../../]
"""
import hashlib, os, struct, sys, zlib

MAGIC = 0x5A6F12E1
FOOTER = 221


class R:
    def __init__(s, b, o=0): s.b, s.o = b, o
    def u8(s): v = s.b[s.o]; s.o += 1; return v
    def u32(s): v = struct.unpack_from('<I', s.b, s.o)[0]; s.o += 4; return v
    def i32(s): v = struct.unpack_from('<i', s.b, s.o)[0]; s.o += 4; return v
    def u64(s): v = struct.unpack_from('<Q', s.b, s.o)[0]; s.o += 8; return v
    def raw(s, n): v = s.b[s.o:s.o + n]; s.o += n; return v
    def fstr(s):
        n = s.i32()
        if n == 0: return ''
        if n < 0:
            v = s.raw(-n * 2).decode('utf-16-le'); return v[:-1]
        return s.raw(n)[:-1].decode('latin-1')


def read_entry(r):
    off, size, usize, meth = r.u64(), r.u64(), r.u64(), r.u32()
    r.raw(20)
    blocks = []
    if meth:
        for _ in range(r.u32()):
            blocks.append((r.u64(), r.u64()))
    r.u8(); r.u32()
    return dict(off=off, size=size, usize=usize, meth=meth, blocks=blocks)


def decode_entry(r):
    v = r.u32()
    bs = r.u32() if (v & 0x3f) == 0x3f else (v & 0x3f) << 11
    meth = (v >> 23) & 0x3f
    off = r.u32() if v & (1 << 31) else r.u64()
    usize = r.u32() if v & (1 << 30) else r.u64()
    size = (r.u32() if v & (1 << 29) else r.u64()) if meth else usize
    enc = bool(v & (1 << 22))
    n = (v >> 6) & 0xffff
    hdr = 53 + (4 + 16 * n if meth else 0)
    blocks = []
    if n == 1 and not enc:
        blocks = [(hdr, hdr + size)]
    else:
        cur = hdr
        for _ in range(n):
            b = r.u32(); blocks.append((cur, cur + b)); cur += b
    return dict(off=off, size=size, usize=usize, meth=meth, blocks=blocks, rel=True, bs=bs)


class Pak:
    def __init__(s, path):
        s.f = open(path, 'rb')
        s.f.seek(0, 2); end = s.f.tell()
        s.f.seek(end - FOOTER); d = s.f.read(FOOTER)
        magic, ver, ioff, isz = struct.unpack_from('<IiQQ', d, 17)
        assert magic == MAGIC and ver == 11, (hex(magic), ver)
        assert d[16] == 0, 'encrypted index'
        s.methods = [d[61 + i * 32:93 + i * 32].rstrip(b'\0').decode() for i in range(5)]
        s.f.seek(ioff); r = R(s.f.read(isz))
        s.mount = r.fstr(); r.i32(); r.u64()
        if r.i32(): r.u64(); r.u64(); r.raw(20)
        assert r.i32(), 'no full directory index'
        fdi_off, fdi_sz = r.u64(), r.u64(); r.raw(20)
        enc = r.raw(r.i32())
        files = [read_entry(r) for _ in range(r.i32())]
        s.f.seek(fdi_off); fr = R(s.f.read(fdi_sz))
        s.entries = {}
        for _ in range(fr.i32()):
            dname = fr.fstr()
            for _ in range(fr.i32()):
                fname = fr.fstr(); loc = fr.i32()
                path = (dname + fname).lstrip('/')
                s.entries[path] = files[-loc - 1] if loc < 0 else decode_entry(R(enc, loc))

    def read(s, path):
        e = s.entries[path]
        if not e['meth']:
            s.f.seek(e['off'] + 53); return s.f.read(e['usize'])
        assert s.methods[e['meth'] - 1] == 'Zlib', s.methods
        out = []
        for a, b in e['blocks']:
            if e.get('rel'): a, b = a + e['off'], b + e['off']
            s.f.seek(a); out.append(zlib.decompress(s.f.read(b - a)))
        data = b''.join(out)
        assert len(data) == e['usize'], path
        return data


def fnv64_path(path, seed):
    h = (0xcbf29ce484222325 + seed) & 0xFFFFFFFFFFFFFFFF
    for b in path.lower().encode('utf-16-le'):
        h ^= b; h = (h * 0x100000001b3) & 0xFFFFFFFFFFFFFFFF
    return h


def fstr_w(s):
    b = s.encode('ascii') + b'\0'
    return struct.pack('<i', len(b)) + b


def pack(srcdir, out, mount='../../../'):
    files = []
    for root, _, names in os.walk(srcdir):
        for n in names:
            full = os.path.join(root, n)
            files.append((os.path.relpath(full, srcdir).replace('\\', '/'), full))
    files.sort()
    body = bytearray(); recs = []
    for rel, full in files:
        data = open(full, 'rb').read()
        off = len(body)
        sha = hashlib.sha1(data).digest()
        body += struct.pack('<QQQI', 0, len(data), len(data), 0) + sha + b'\0' + struct.pack('<I', 0)
        body += data
        recs.append((rel, off, len(data)))
    assert len(body) < 2 ** 32
    enc = bytearray(); locs = {}
    for rel, off, n in recs:
        locs[rel] = len(enc)
        enc += struct.pack('<III', (1 << 31) | (1 << 30), off, n)
    seed = 0
    phi = struct.pack('<i', len(recs))
    for rel, _, _ in recs:
        phi += struct.pack('<Qi', fnv64_path(rel, seed), locs[rel])
    phi += struct.pack('<i', 0)
    # directory keys as UnrealPak writes them: "FSD/Content/X/", root is "/"
    dirs = {}
    for rel, _, _ in recs:
        d, _, fn = rel.rpartition('/')
        dirs.setdefault(d + '/' if d else '/', []).append(fn)
        # every parent directory must exist in the full directory index
        parts = d.split('/') if d else []
        for i in range(len(parts)):
            dirs.setdefault('/'.join(parts[:i]) + '/' if i else '/', [])
    fdi = struct.pack('<i', len(dirs))
    for d in sorted(dirs):
        fdi += fstr_w(d) + struct.pack('<i', len(dirs[d]))
        for fn in dirs[d]:
            full = fn if d == '/' else d + fn
            fdi += fstr_w(fn) + struct.pack('<i', locs[full])
    index_off = len(body)
    # primary index size is needed to place the secondary indexes after it
    def primary(phi_off, fdi_off):
        p = fstr_w(mount) + struct.pack('<iQ', len(recs), seed)
        p += struct.pack('<iQQ', 1, phi_off, len(phi)) + hashlib.sha1(phi).digest()
        p += struct.pack('<iQQ', 1, fdi_off, len(fdi)) + hashlib.sha1(fdi).digest()
        p += struct.pack('<i', len(enc)) + enc + struct.pack('<i', 0)
        return p
    plen = len(primary(0, 0))
    phi_off = index_off + plen
    fdi_off = phi_off + len(phi)
    prim = primary(phi_off, fdi_off)
    footer = bytes(16) + b'\0' + struct.pack('<IiQQ', MAGIC, 11, index_off, len(prim))
    footer += hashlib.sha1(prim).digest()
    footer += b''.join(n.ljust(32, b'\0') for n in [b'', b'', b'', b'', b''])
    assert len(footer) == FOOTER
    with open(out, 'wb') as f:
        f.write(body); f.write(prim); f.write(phi); f.write(fdi); f.write(footer)
    return [r[0] for r in recs]


if __name__ == '__main__':
    cmd = sys.argv[1]
    if cmd == 'list':
        p = Pak(sys.argv[2]); sub = sys.argv[3].lower() if len(sys.argv) > 3 else ''
        print('mount', p.mount, file=sys.stderr)
        for k in p.entries:
            if sub in k.lower(): print(k)
    elif cmd == 'get':
        p = Pak(sys.argv[2]); outdir = sys.argv[3]; want = []
        for a in sys.argv[4:]:
            want += open(a[1:]).read().split() if a.startswith('@') else [a]
        n = 0
        exact = [w for w in want if w in p.entries]
        subs = [w.lower() for w in want if w not in p.entries]
        for k in p.entries:
            if k in exact or any(w in k.lower() for w in subs):
                dst = os.path.join(outdir, k); os.makedirs(os.path.dirname(dst), exist_ok=True)
                open(dst, 'wb').write(p.read(k)); n += 1
        print('extracted', n)
    elif cmd == 'pack':
        for r in pack(sys.argv[2], sys.argv[3], *(sys.argv[4:5])): print(r)
