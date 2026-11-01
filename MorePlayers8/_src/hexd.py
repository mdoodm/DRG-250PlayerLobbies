import sys; sys.path.insert(0, '.')
from pe import PE
EXE = r'C:\Program Files (x86)\Steam\steamapps\common\Deep Rock Galactic\FSD\Binaries\Win64\FSD-Win64-Shipping.exe'
pe = PE(EXE)
for a in sys.argv[1:]:
    off, n = a.split(':') if ':' in a else (a, '0xc0')
    off = int(off, 16); n = int(n, 16)
    va = pe.base + pe.off2rva(off)
    print('--- file %x  va %x' % (off, va))
    for i in range(0, n, 16):
        print('%x: %s' % (va + i, pe.d[off + i:off + i + 16].hex(' ')))
