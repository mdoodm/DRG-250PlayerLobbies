import os, sys; _R = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [_R, os.path.dirname(_R), os.path.join(_R, '..', '..', '..', '_tools')]
from pe import PE
from gamepaths import EXE  # DRG_GAME_DIR overrides the default Steam path
pe = PE(EXE)
for a in sys.argv[1:]:
    off, n = a.split(':') if ':' in a else (a, '0xc0')
    off = int(off, 16); n = int(n, 16)
    va = pe.base + pe.off2rva(off)
    print('--- file %x  va %x' % (off, va))
    for i in range(0, n, 16):
        print('%x: %s' % (va + i, pe.d[off + i:off + i + 16].hex(' ')))
