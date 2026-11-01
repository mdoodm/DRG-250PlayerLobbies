import re, sys
d = open(sys.argv[1], 'rb').read()
pat = sys.argv[2].encode()
rx_a = re.compile(rb'[\x20-\x7e]{4,200}')
seen = set()
for m in rx_a.finditer(d):
    s = m.group()
    if re.search(pat, s, re.I) and s not in seen:
        seen.add(s); print('A %08x %s' % (m.start(), s.decode()))
rx_w = re.compile(rb'(?:[\x20-\x7e]\x00){4,200}')
for m in rx_w.finditer(d):
    s = m.group().decode('utf-16-le').encode()
    if re.search(pat, s, re.I) and (b'W' + s) not in seen:
        seen.add(b'W' + s); print('W %08x %s' % (m.start(), s.decode()))
