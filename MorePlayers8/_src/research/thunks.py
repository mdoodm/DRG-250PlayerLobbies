"""For each UFunction name: find its exec thunk and list the E8 call targets inside it."""
import os, re, struct, sys
import os, sys; _R = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [_R, os.path.dirname(_R), os.path.join(_R, '..', '..', '..', '_tools')]
from pe import PE
from gamepaths import EXE  # DRG_GAME_DIR overrides the default Steam path
pe = PE(EXE)
for name in sys.argv[1:]:
    nb = name.encode() + b'\0'
    for m in re.finditer(re.escape(nb), pe.d):
        i = m.start()
        if pe.d[i - 1] != 0: continue
        for p in pe.ptrs_to(i):
            nxt = pe.q(p + 8)
            if not (pe.base < nxt < pe.base + 0x5000000) or pe.sec_of(nxt - pe.base) != '.text': continue
            off = pe.va2off(nxt)
            code = pe.d[off:off + 0x200]
            # stop at the first ret followed by int3 padding
            end = code.find(b'\xc3\xcc')
            code = code[:end + 1 if end >= 0 else 0x200]
            calls = []
            for j in range(len(code) - 4):
                if code[j] == 0xE8:
                    tgt = nxt + j + 5 + struct.unpack_from('<i', code, j + 1)[0]
                    if pe.base < tgt < pe.base + 0x4700000: calls.append(hex(tgt))
            # only report thunks (they touch Stack.Code at [rdx+20h] / [rbx+20h])
            if b'\x8b\x42\x20' in code[:16] or b'\x20' in code[:40]:
                print('%-40s thunk %x len %d calls %s' % (name, nxt, len(code), calls))
