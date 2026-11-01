"""Find RIP-relative lea/mov instructions in .text that reference a given file offset."""
import re, struct, sys
sys.path.insert(0, '.')
from pe import PE
EXE = r'C:\Program Files (x86)\Steam\steamapps\common\Deep Rock Galactic\FSD\Binaries\Win64\FSD-Win64-Shipping.exe'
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
