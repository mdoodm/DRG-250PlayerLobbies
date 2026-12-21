"""Find RIP-relative lea/mov instructions in .text that reference a given file offset."""
import re, struct, sys
import os, sys; _R = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [_R, os.path.dirname(_R), os.path.join(_R, '..', '..', '..', '_tools')]
from pe import PE
from gamepaths import EXE  # DRG_GAME_DIR overrides the default Steam path
pe = PE(EXE)
text = [s for s in pe.secs if s[0] == '.text'][0]
_, tva, tvsz, traw, trsz = text
d = pe.d
targets = {pe.off2rva(int(a, 16)): a for a in sys.argv[1:]}
rx = re.compile(rb'[\x48\x4c][\x8d\x8b][\x05\x0d\x15\x1d\x25\x2d\x35\x3d]', re.S)
seg = d[traw:traw + trsz]
for m in rx.finditer(seg):
    i = m.start()
    disp = struct.unpack_from('<i', seg, i + 3)[0]
    tgt = tva + i + 7 + disp
    if tgt in targets:
        print(targets[tgt], 'ref at va %x (file %x)' % (pe.base + tva + i, traw + i))
