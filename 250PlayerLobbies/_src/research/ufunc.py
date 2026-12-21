"""Find UFunction FFunctionParams by name and print owning class (from OuterFunc string), flags and param count."""
import os, re, struct, sys
import os, sys; _R = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [_R, os.path.dirname(_R), os.path.join(_R, '..', '..', '..', '_tools')]
from pe import PE
from gamepaths import EXE  # DRG_GAME_DIR overrides the default Steam path
pe = PE(EXE)
for name in sys.argv[1:]:
    nb = name.encode() + b'\0'
    found = 0
    for m in re.finditer(re.escape(nb), pe.d):
        i = m.start()
        if pe.d[i - 1] != 0: continue
        for p in pe.ptrs_to(i):
            # FFunctionParams: OuterFunc, SuperFunc, Name, OwningClassName, DelegateName, StructureSize,
            #                  PropertyArray, NumProperties(i32), ObjectFlags(i32), FunctionFlags(u32), RPCId, RPCResponseId
            if p < 16: continue
            outer, sup = pe.q(p - 16), pe.q(p - 8)
            if not (pe.base < outer < pe.base + 0x4700000) or pe.sec_of(outer - pe.base) != '.text': continue
            ssize = pe.q(p + 24)
            nprops, objf, fflags = struct.unpack_from('<iiI', pe.d, p + 40)
            if ssize > 0x10000 or not (0 <= nprops < 64): continue
            print('%-28s outer=%x structsize=%d nprops=%d flags=%08x' % (name, outer, ssize, nprops, fflags))
            found += 1
    if not found: print('%-28s NOT FOUND' % name)
