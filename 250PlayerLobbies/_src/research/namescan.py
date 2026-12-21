"""Scan the name map of every .uasset in a pak; print names matching a regex."""
import re, struct, sys, zlib
import os, sys; _R = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [_R, os.path.dirname(_R), os.path.join(_R, '..', '..', '..', '_tools')]
import upak

pak = upak.Pak(sys.argv[1])
rx = re.compile(sys.argv[2], re.I)
out = open(sys.argv[3], 'w', encoding='utf-8')
n = 0
for path, e in pak.entries.items():
    if not path.endswith('.uasset'):
        continue
    try:
        d = pak.read(path)
    except Exception as ex:
        print('ERR', path, ex, file=sys.stderr); continue
    n += 1
    try:
        o = 28
        fl = struct.unpack_from('<i', d, o)[0]; o += 4 + fl  # folder name
        o += 4  # package flags
        cnt, off = struct.unpack_from('<ii', d, o)
        o = off; names = []
        for _ in range(cnt):
            ln = struct.unpack_from('<i', d, o)[0]; o += 4
            if ln < 0:
                s = d[o:o - ln * 2].decode('utf-16-le')[:-1]; o += -ln * 2
            else:
                s = d[o:o + ln - 1].decode('latin-1'); o += ln
            o += 4
            names.append(s)
    except Exception as ex:
        print('PARSE', path, ex, file=sys.stderr); continue
    hits = [s for s in names if rx.search(s)]
    if hits:
        out.write(path + '\t' + '|'.join(hits) + '\n')
print('scanned', n, file=sys.stderr)
