"""Scan .rdata/.data for FPropertyParams-like records with Offset in a set; print name/offset."""
import os, re, struct, sys
import os, sys; _R = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [_R, os.path.dirname(_R), os.path.join(_R, '..', '..', '..', '_tools')]
from pe import PE
from gamepaths import EXE  # DRG_GAME_DIR overrides the default Steam path
pe = PE(EXE)
want = {int(x, 16) for x in sys.argv[1].split(',')}
namefilter = re.compile(sys.argv[2]) if len(sys.argv) > 2 else None
lo, hi = pe.base + 0x4661000, pe.base + 0x6101000 + 0x61fc74
for sec in ('.rdata', '.data'):
    s = [x for x in pe.secs if x[0] == sec][0]
    raw, rsz = s[3], s[4]
    d = pe.d
    for p in range(raw, raw + rsz - 48, 8):
        np_ = struct.unpack_from('<Q', d, p)[0]
        if not (lo <= np_ < hi): continue
        flags, gen, objf, dim, poff = struct.unpack_from('<QBxxxiii', d, p + 16)
        if dim != 1 or poff not in want or gen >= 0x40: continue
        o = pe.va2off(np_)
        if o is None: continue
        e = d.find(b'\0', o, o + 100)
        if e < 0: continue
        nm = d[o:e]
        if not re.fullmatch(rb'[A-Za-z_][A-Za-z0-9_]{2,80}', nm): continue
        nm = nm.decode()
        if namefilter and not namefilter.search(nm): continue
        print('%-45s off 0x%-4x gen %2d flags %x  @%x' % (nm, poff, gen, flags, p))
