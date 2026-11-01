import struct,sys
p=sys.argv[1]
f=open(p,'rb'); f.seek(0,2); n=f.tell()
f.seek(n-221); d=f.read(221)
guid=d[:16]; enc=d[16]; magic,ver,ioff,isz=struct.unpack_from('<IiQQ',d,17)
print(hex(magic),ver,ioff,isz,'enc',enc)
names=[d[61+i*32:61+(i+1)*32].rstrip(b'\0') for i in range(5)]
print(names)
