"""Tiny PE helper: map RVA<->file offset, find pointers to strings, dump code bytes."""
import struct, sys, re

class PE:
    def __init__(s, path):
        s.d = open(path, 'rb').read()
        d = s.d
        pe = struct.unpack_from('<I', d, 0x3c)[0]
        nsec = struct.unpack_from('<H', d, pe + 6)[0]
        optsz = struct.unpack_from('<H', d, pe + 20)[0]
        opt = pe + 24
        s.base = struct.unpack_from('<Q', d, opt + 24)[0]
        s.secs = []
        for i in range(nsec):
            o = opt + optsz + i * 40
            name = d[o:o + 8].rstrip(b'\0').decode()
            vsz, va, rsz, raw = struct.unpack_from('<IIII', d, o + 8)
            s.secs.append((name, va, vsz, raw, rsz))

    def off2rva(s, off):
        for n, va, vsz, raw, rsz in s.secs:
            if raw <= off < raw + rsz: return va + off - raw
    def rva2off(s, rva):
        for n, va, vsz, raw, rsz in s.secs:
            if va <= rva < va + max(vsz, rsz): return raw + rva - va
    def sec_of(s, rva):
        for n, va, vsz, raw, rsz in s.secs:
            if va <= rva < va + max(vsz, rsz): return n
    def va2off(s, va): return s.rva2off(va - s.base)
    def ptrs_to(s, off):
        va = s.base + s.off2rva(off)
        pat = struct.pack('<Q', va)
        return [m.start() for m in re.finditer(re.escape(pat), s.d)]
    def q(s, off): return struct.unpack_from('<Q', s.d, off)[0]
    def cstr_at(s, off):
        e = s.d.index(b'\0', off); return s.d[off:e].decode('latin-1')

if __name__ == '__main__':
    pe = PE(sys.argv[1])
    for n in pe.secs: print(n[0], hex(n[1]), hex(n[2]), hex(n[3]), hex(n[4]))
    print('base', hex(pe.base))
