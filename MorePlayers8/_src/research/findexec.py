import os, sys; _R = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [_R, os.path.dirname(_R), os.path.join(_R, '..', '..', '..', '_tools')]
from pe import PE
from gamepaths import EXE  # DRG_GAME_DIR overrides the default Steam path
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
