"""Find E8/E9 rel32 call/jmp sites in .text that target the given VAs."""
import re, struct, sys
import os, sys; _R = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [_R, os.path.dirname(_R), os.path.join(_R, '..', '..', '..', '_tools')]
from pe import PE
from gamepaths import EXE  # DRG_GAME_DIR overrides the default Steam path
pe = PE(EXE)
_, tva, tvsz, traw, trsz = [s for s in pe.secs if s[0] == '.text'][0]
seg = pe.d[traw:traw + trsz]
targets = {int(a, 16) - pe.base: a for a in sys.argv[1:]}
for m in re.finditer(rb'[\xe8\xe9]', seg):
    i = m.start()
    if i + 5 > len(seg): break
    tgt = tva + i + 5 + struct.unpack_from('<i', seg, i + 1)[0]
    if tgt in targets:
        print(targets[tgt], 'call' if seg[i] == 0xe8 else 'jmp', 'from va %x (file %x)' % (pe.base + tva + i, traw + i))
