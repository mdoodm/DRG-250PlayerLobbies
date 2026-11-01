import sys; sys.path.insert(0, '.')
from pe import PE
EXE = r'C:\Program Files (x86)\Steam\steamapps\common\Deep Rock Galactic\FSD\Binaries\Win64\FSD-Win64-Shipping.exe'
pe = PE(EXE)
for name in sys.argv[1:]:
    nb = name.encode() + b'\0'
    i = pe.d.find(nb)
    while i != -1:
        if pe.d[i - 1] == 0:
            ps = pe.ptrs_to(i)
            print(name, 'str@', hex(i), 'refs', [hex(p) for p in ps])
            for p in ps:
                nxt = pe.q(p + 8)
                print('   +8 ->', hex(nxt), pe.sec_of(nxt - pe.base) if nxt > pe.base else '', 'fileoff', hex(pe.va2off(nxt) or 0))
        i = pe.d.find(nb, i + 1)
