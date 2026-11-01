"""Find E8/E9 rel32 call/jmp sites in .text that target the given VAs."""
import re, struct, sys
sys.path.insert(0, '.')
from pe import PE
EXE = r'C:\Program Files (x86)\Steam\steamapps\common\Deep Rock Galactic\FSD\Binaries\Win64\FSD-Win64-Shipping.exe'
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
