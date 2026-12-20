"""Tiny Kismet (UE4.27) bytecode assembler.

Expressions are token lists:
  ('raw', disk_bytes, mem_size)   bytes as stored in the .uexp and their in-memory size
  ('label', name)                 position marker (zero size)
  ('abs', name)                   uint32 absolute in-memory offset of a label (CodeSkipSizeType)
In memory object/property references are 8-byte pointers and FNames are 12 bytes; on disk an
object is an FPackageIndex (4 bytes) and a property is an FFieldPath (int32 n, n FNames, int32 owner).
"""
import struct


def raw(b, mem=None): return [('raw', bytes(b), len(b) if mem is None else mem)]
def op(code): return raw([code])
def i32(v): return raw(struct.pack('<i', v))
def u32(v): return raw(struct.pack('<I', v))
def f32(v): return raw(struct.pack('<f', v))
def objref(idx): return raw(struct.pack('<i', idx), 8)


def propref(path, owner):
    """path: FNames innermost first (like FFieldPath::Path), each a name index or an (index, number)
    pair; owner: FPackageIndex of the struct that owns the first property (ResolvedOwner).
    A function local is ([local], function export index); see ustruct.add_local / LocalRef."""
    fn = lambda n: struct.pack('<ii', *n) if isinstance(n, tuple) else struct.pack('<ii', n, 0)
    b = struct.pack('<i', len(path)) + b''.join(fn(n) for n in path) + struct.pack('<i', owner)
    return raw(b, 8)


NULL_PROP = propref([], 0)


def mem(tokens):
    return sum(t[2] if t[0] == 'raw' else 4 if t[0] == 'abs' else 0 for t in tokens)


def cat(*parts):
    out = []
    for p in parts: out += p
    return out


# expressions -----------------------------------------------------------------
def Self(): return op(0x17)
def End(): return op(0x16)
def IntConst(v): return op(0x1D) + i32(v)
def FloatConst(v): return op(0x1E) + f32(v)
def ObjectConst(idx): return op(0x20) + objref(idx)
def InstanceVariable(prop): return op(0x01) + prop
def LocalVariable(prop): return op(0x00) + prop
def LocalOutVariable(prop): return op(0x48) + prop
def FinalFunction(func, *params): return op(0x1C) + objref(func) + cat(*params) + End()
def CallMath(func, *params): return op(0x68) + objref(func) + cat(*params) + End()


def Context(obj, rvalue, inner):
    """EX_Context: inner is evaluated on obj; the skip count is inner's in-memory size."""
    return op(0x19) + obj + u32(mem(inner)) + rvalue + inner


def ArrayGetByRef(arr, index): return op(0x6B) + arr + index
def Let(prop, var, value): return op(0x0F) + prop + var + value
def JumpIfNot(label, cond): return op(0x07) + [('abs', label)] + cond
def Label(name): return [('label', name)]


def assemble(tokens, base):
    """Resolve labels for a block that will start at in-memory offset `base`.
    Returns (disk_bytes, mem_size, labels)."""
    labels, pos = {}, base
    for t in tokens:
        if t[0] == 'label': labels[t[1]] = pos
        elif t[0] == 'raw': pos += t[2]
        else: pos += 4
    out = bytearray()
    for t in tokens:
        if t[0] == 'raw': out += t[1]
        elif t[0] == 'abs': out += struct.pack('<I', labels[t[1]])
    return bytes(out), pos - base, labels
