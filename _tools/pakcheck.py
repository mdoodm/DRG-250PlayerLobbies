"""Validate a v11 pak the way UE 4.27's FPakFile::LoadIndexInternal reads it.

Checks footer, primary index SHA1, path-hash index (every file's FNV64 path
hash resolves to its own entry), full directory index layout (UnrealPak
conventions: "Dir/Sub/" keys, root "/", all parents present), every inline
entry header, and data SHA1.  Optionally compares contents to a staging dir.

usage: py -I pakcheck.py <pak> [staging_dir]
"""
import hashlib, os, struct, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import upak


def check(path, staging=None):
    errs = []
    f = open(path, 'rb'); data = f.read()
    d = data[-upak.FOOTER:]
    magic, ver, ioff, isz = struct.unpack_from('<IiQQ', d, 17)
    if magic != upak.MAGIC or ver != 11: errs.append('bad footer')
    prim = data[ioff:ioff + isz]
    if hashlib.sha1(prim).digest() != d[41:61]: errs.append('primary index hash mismatch')
    r = upak.R(prim)
    mount = r.fstr(); n = r.i32(); seed = r.u64()
    if not r.i32(): errs.append('no path hash index')
    po, ps, ph = r.u64(), r.u64(), r.raw(20)
    if not r.i32(): errs.append('no full directory index')
    fo, fs, fh = r.u64(), r.u64(), r.raw(20)
    enc = r.raw(r.i32()); nfiles = r.i32()
    if r.o != len(prim): errs.append('trailing bytes in primary index')
    if hashlib.sha1(data[po:po + ps]).digest() != ph: errs.append('PHI hash mismatch')
    if hashlib.sha1(data[fo:fo + fs]).digest() != fh: errs.append('FDI hash mismatch')
    # full directory index
    fr = upak.R(data[fo:fo + fs]); dirs = {}
    for _ in range(fr.i32()):
        dn = fr.fstr(); dirs[dn] = [(fr.fstr(), fr.i32()) for _ in range(fr.i32())]
    if fr.o != fs: errs.append('trailing bytes in FDI')
    files = {}
    for dn, fl in dirs.items():
        if dn != '/' and (dn.startswith('/') or not dn.endswith('/')):
            errs.append('bad dir key %r' % dn)
        if dn != '/':
            parent = dn[:-1].rpartition('/')[0]
            parent = parent + '/' if parent else '/'
            if parent not in dirs: errs.append('missing parent dir %r' % parent)
        for fn, loc in fl:
            files[fn if dn == '/' else dn + fn] = loc
    if len(files) != n: errs.append('NumEntries %d != files %d' % (n, len(files)))
    # path hash index
    pr = upak.R(data[po:po + ps]); phi = {}
    for _ in range(pr.i32()):
        h = pr.u64(); phi[h] = pr.i32()
    pr.i32()
    for p, loc in files.items():
        h = upak.fnv64_path(p, seed)
        if phi.get(h) != loc: errs.append('PHI lookup failed for ' + p)
    # entries
    for p, loc in sorted(files.items()):
        e = upak.decode_entry(upak.R(enc, loc)) if loc >= 0 else None
        if e is None: errs.append('non-encoded entry ' + p); continue
        hdr = data[e['off']:e['off'] + 53]
        off, size, usize, meth = struct.unpack_from('<QQQI', hdr)
        if (off, size, usize, meth) != (0, e['size'], e['usize'], e['meth']):
            errs.append('inline header mismatch ' + p)
        body = data[e['off'] + 53:e['off'] + 53 + e['usize']]
        if hashlib.sha1(body).digest() != hdr[28:48]: errs.append('data hash mismatch ' + p)
        if staging:
            sp = os.path.join(staging, *p.split('/'))
            if open(sp, 'rb').read() != body: errs.append('content differs from staging ' + p)
    print('%s: mount=%s files=%d dirs=%d seed=%#x' % (os.path.basename(path), mount, n, len(dirs), seed))
    for e in errs: print('  ERROR', e)
    print('  OK' if not errs else '  %d errors' % len(errs))
    return not errs


if __name__ == '__main__':
    sys.exit(0 if check(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None) else 1)
