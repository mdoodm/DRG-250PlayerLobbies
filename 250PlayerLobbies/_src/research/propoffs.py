"""List reflected properties (FPropertyParams) whose name strings lie in [a, b): name -> offset."""
import os, re, struct, sys
import os, sys; _R = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [_R, os.path.dirname(_R), os.path.join(_R, '..', '..', '..', '_tools')]
from pe import PE
from gamepaths import EXE  # DRG_GAME_DIR overrides the default Steam path
pe = PE(EXE)
a, b = int(sys.argv[1], 16), int(sys.argv[2], 16)
for m in re.finditer(rb'(?<=\x00)[A-Za-z_][A-Za-z0-9_]{2,80}\x00', pe.d[a:b]):
    off = a + m.start(); name = m.group()[:-1].decode()
    for p in pe.ptrs_to(off):
        if pe.sec_of(pe.off2rva(p)) not in ('.rdata', '.data'): continue
        flags, gen, objf, dim, poff = struct.unpack_from('<QBxxxiii', pe.d, p + 16)
        if dim == 1 and 0 <= poff < 0x4000 and gen < 0x40:
            print('%-45s offset 0x%-5x gen %2d propflags %x' % (name, poff, gen, flags))
