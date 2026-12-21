"""UE4.27 cooked UStruct/UFunction export parsing and Kismet bytecode disassembly.

Every parsed expression records its on-disk offset (inside the .uexp) and its
in-memory offset (what jump targets and ubergraph entry points refer to).
On disk: object refs are FPackageIndex (4 bytes), property refs are FFieldPath
(int32 n, n FNames, int32 owner).  In memory both are 8-byte pointers; FNames
are 12 bytes (FScriptName: ComparisonIndex, DisplayIndex, Number).
"""
import os, struct, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(1, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '_tools'))  # uasset.py
from uasset import Package, Buf

OPS = {
    0x00: 'LocalVariable', 0x01: 'InstanceVariable', 0x02: 'DefaultVariable', 0x04: 'Return',
    0x06: 'Jump', 0x07: 'JumpIfNot', 0x09: 'Assert', 0x0B: 'Nothing', 0x0F: 'Let',
    0x12: 'ClassContext', 0x13: 'MetaCast', 0x14: 'LetBool', 0x15: 'EndParmValue',
    0x16: 'EndFunctionParms', 0x17: 'Self', 0x18: 'Skip', 0x19: 'Context', 0x1A: 'Context_FailSilent',
    0x1B: 'VirtualFunction', 0x1C: 'FinalFunction', 0x1D: 'IntConst', 0x1E: 'FloatConst',
    0x1F: 'StringConst', 0x20: 'ObjectConst', 0x21: 'NameConst', 0x22: 'RotationConst',
    0x23: 'VectorConst', 0x24: 'ByteConst', 0x25: 'IntZero', 0x26: 'IntOne', 0x27: 'True',
    0x28: 'False', 0x29: 'TextConst', 0x2A: 'NoObject', 0x2B: 'TransformConst', 0x2C: 'IntConstByte',
    0x2D: 'NoInterface', 0x2E: 'DynamicCast', 0x2F: 'StructConst', 0x30: 'EndStructConst',
    0x31: 'SetArray', 0x32: 'EndArray', 0x33: 'PropertyConst', 0x34: 'UnicodeStringConst',
    0x35: 'Int64Const', 0x36: 'UInt64Const', 0x38: 'PrimitiveCast', 0x39: 'SetSet', 0x3A: 'EndSet',
    0x3B: 'SetMap', 0x3C: 'EndMap', 0x3D: 'SetConst', 0x3E: 'EndSetConst', 0x3F: 'MapConst',
    0x40: 'EndMapConst', 0x42: 'StructMemberContext', 0x43: 'LetMulticastDelegate',
    0x44: 'LetDelegate', 0x45: 'LocalVirtualFunction', 0x46: 'LocalFinalFunction',
    0x48: 'LocalOutVariable', 0x4A: 'DeprecatedOp4A', 0x4B: 'InstanceDelegate',
    0x4C: 'PushExecutionFlow', 0x4D: 'PopExecutionFlow', 0x4E: 'ComputedJump',
    0x4F: 'PopExecutionFlowIfNot', 0x50: 'Breakpoint', 0x51: 'InterfaceContext',
    0x52: 'ObjToInterfaceCast', 0x53: 'EndOfScript', 0x54: 'CrossInterfaceCast',
    0x55: 'InterfaceToObjCast', 0x5A: 'WireTracepoint', 0x5B: 'SkipOffsetConst',
    0x5C: 'AddMulticastDelegate', 0x5D: 'ClearMulticastDelegate', 0x5E: 'Tracepoint',
    0x5F: 'LetObj', 0x60: 'LetWeakObjPtr', 0x61: 'BindDelegate', 0x62: 'RemoveMulticastDelegate',
    0x63: 'CallMulticastDelegate', 0x64: 'LetValueOnPersistentFrame', 0x65: 'ArrayConst',
    0x66: 'EndArrayConst', 0x67: 'SoftObjectConst', 0x68: 'CallMath', 0x69: 'SwitchValue',
    0x6A: 'InstrumentationEvent', 0x6B: 'ArrayGetByRef', 0x6C: 'ClassSparseDataVariable',
    0x6D: 'FieldPathConst',
}
OPC = {v: k for k, v in OPS.items()}
NO_OPERANDS = {'Nothing', 'EndParmValue', 'EndFunctionParms', 'Self', 'IntZero', 'IntOne', 'True',
               'False', 'NoObject', 'NoInterface', 'EndStructConst', 'EndArray', 'EndSet', 'EndMap',
               'EndSetConst', 'EndMapConst', 'DeprecatedOp4A', 'PopExecutionFlow', 'Breakpoint',
               'EndOfScript', 'WireTracepoint', 'Tracepoint', 'EndArrayConst'}
PROP_ONLY = {'LocalVariable', 'InstanceVariable', 'DefaultVariable', 'LocalOutVariable',
             'PropertyConst', 'ClassSparseDataVariable'}
FUNC_NET = 0x40


class Expr:
    __slots__ = ('op', 'disk', 'mem', 'disk_end', 'mem_end', 'args', 'kids')

    def __init__(s, op, disk, mem):
        s.op, s.disk, s.mem = op, disk, mem
        s.args = []      # (kind, value, disk_off) operands
        s.kids = []

    def __repr__(s):
        return '%s@%d' % (s.op, s.mem)


class Script:
    def __init__(s, pk, start, size):
        s.pk, s.b = pk, Buf(pk.ue, start)
        s.start, s.end = start, start + size
        s.mem = 0
        s.stmts = []
        while s.b.o < s.end:
            e = s.expr()
            s.stmts.append(e)
            if e.op == 'EndOfScript': break

    # operand readers --------------------------------------------------------
    def obj(s, e):
        o = s.b.o; v = s.b.i32(); s.mem += 8
        e.args.append(('obj', v, o)); return v

    def prop(s, e):
        o = s.b.o; n = s.b.i32()
        path = [s.pk.rd_fname(s.b) for _ in range(n)]
        owner = s.b.i32(); s.mem += 8
        e.args.append(('prop', (path, owner), o)); return path

    def name(s, e):
        o = s.b.o; v = s.pk.rd_fname(s.b); s.mem += 12
        e.args.append(('name', v, o)); return v

    def raw(s, e, kind, fmt):
        o = s.b.o; v = s.b.take(fmt); s.mem += struct.calcsize(fmt)
        e.args.append((kind, v, o)); return v

    def cstr(s, e, wide):
        o = s.b.o
        if wide:
            j = o
            while s.pk.ue[j:j + 2] != b'\0\0': j += 2
            v = s.pk.ue[o:j].decode('utf-16-le'); n = j + 2 - o
        else:
            j = s.pk.ue.index(b'\0', o); v = s.pk.ue[o:j].decode('latin-1'); n = j + 1 - o
        s.b.o += n; s.mem += n
        e.args.append(('str', v, o)); return v

    def until(s, e, endop):
        while True:
            k = s.expr(); e.kids.append(k)
            if k.op == endop: return

    # expression ---------------------------------------------------------------
    def expr(s):
        o = s.b.o; code = s.b.u8()
        op = OPS.get(code)
        if op is None: raise ValueError('bad opcode %02x at disk %d mem %d' % (code, o, s.mem))
        e = Expr(op, o, s.mem); s.mem += 1
        K = e.kids.append
        if op in NO_OPERANDS: pass
        elif op in PROP_ONLY: s.prop(e)
        elif op == 'Return': K(s.expr())
        elif op == 'Jump': s.raw(e, 'skip', '<I')
        elif op == 'JumpIfNot': s.raw(e, 'skip', '<I'); K(s.expr())
        elif op == 'Assert': s.raw(e, 'u16', '<H'); s.raw(e, 'u8', '<B'); K(s.expr())
        elif op == 'Let': s.prop(e); K(s.expr()); K(s.expr())
        elif op in ('LetBool', 'LetObj', 'LetWeakObjPtr', 'LetDelegate', 'LetMulticastDelegate',
                    'AddMulticastDelegate', 'RemoveMulticastDelegate', 'ArrayGetByRef'):
            K(s.expr()); K(s.expr())
        elif op in ('ClassContext', 'Context', 'Context_FailSilent'):
            K(s.expr()); s.raw(e, 'skip', '<I'); s.prop(e); K(s.expr())
        elif op in ('MetaCast', 'DynamicCast', 'ObjToInterfaceCast', 'CrossInterfaceCast',
                    'InterfaceToObjCast'):
            s.obj(e); K(s.expr())
        elif op == 'Skip': s.raw(e, 'skip', '<I'); K(s.expr())
        elif op in ('VirtualFunction', 'LocalVirtualFunction'): s.name(e); s.until(e, 'EndFunctionParms')
        elif op in ('FinalFunction', 'LocalFinalFunction', 'CallMath', 'CallMulticastDelegate'):
            s.obj(e); s.until(e, 'EndFunctionParms')
        elif op == 'IntConst': s.raw(e, 'int', '<i')
        elif op == 'FloatConst': s.raw(e, 'float', '<f')
        elif op == 'StringConst': s.cstr(e, False)
        elif op == 'UnicodeStringConst': s.cstr(e, True)
        elif op == 'ObjectConst': s.obj(e)
        elif op == 'NameConst': s.name(e)
        elif op in ('RotationConst', 'VectorConst'): s.raw(e, 'vec', '<3f')
        elif op == 'TransformConst': s.raw(e, 'xform', '<10f')
        elif op in ('ByteConst', 'IntConstByte'): s.raw(e, 'byte', '<B')
        elif op in ('Int64Const', 'UInt64Const'): s.raw(e, 'i64', '<q')
        elif op == 'TextConst':
            t = s.raw(e, 'texttype', '<B')
            if t == 0 or t == 0xFF: pass
            elif t == 1: K(s.expr()); K(s.expr()); K(s.expr())
            elif t in (2, 3): K(s.expr())
            elif t == 4: s.obj(e); K(s.expr()); K(s.expr())
            else: raise ValueError('text type %d' % t)
        elif op == 'StructConst': s.obj(e); s.raw(e, 'int', '<i'); s.until(e, 'EndStructConst')
        elif op == 'SetArray': K(s.expr()); s.until(e, 'EndArray')
        elif op == 'SetSet': K(s.expr()); s.raw(e, 'int', '<i'); s.until(e, 'EndSet')
        elif op == 'SetMap': K(s.expr()); s.raw(e, 'int', '<i'); s.until(e, 'EndMap')
        elif op == 'SetConst': s.prop(e); s.raw(e, 'int', '<i'); s.until(e, 'EndSetConst')
        elif op == 'MapConst': s.prop(e); s.prop(e); s.raw(e, 'int', '<i'); s.until(e, 'EndMapConst')
        elif op == 'ArrayConst': s.prop(e); s.raw(e, 'int', '<i'); s.until(e, 'EndArrayConst')
        elif op == 'PrimitiveCast': s.raw(e, 'byte', '<B'); K(s.expr())
        elif op == 'StructMemberContext': s.prop(e); K(s.expr())
        elif op == 'LetValueOnPersistentFrame': s.prop(e); K(s.expr())
        elif op == 'InstanceDelegate': s.name(e)
        elif op == 'BindDelegate': s.name(e); K(s.expr()); K(s.expr())
        elif op == 'ClearMulticastDelegate': K(s.expr())
        elif op == 'PushExecutionFlow': s.raw(e, 'skip', '<I')
        elif op in ('PopExecutionFlowIfNot', 'ComputedJump', 'InterfaceContext', 'SoftObjectConst',
                    'FieldPathConst'):
            K(s.expr())
        elif op == 'SkipOffsetConst': s.raw(e, 'skip', '<I')
        elif op == 'SwitchValue':
            n = s.raw(e, 'u16', '<H'); s.raw(e, 'skip', '<I'); K(s.expr())
            for _ in range(n):
                K(s.expr()); s.raw(e, 'skip', '<I'); K(s.expr())
            K(s.expr())
        elif op == 'InstrumentationEvent':
            t = s.raw(e, 'byte', '<B')
            if t == 4: s.name(e)
        else:
            raise ValueError('unhandled ' + op)
        e.disk_end, e.mem_end = s.b.o, s.mem
        return e

    # printing -----------------------------------------------------------------
    def fmt_arg(s, kind, v):
        if kind == 'obj': return s.pk.ref(v)
        if kind == 'prop':
            path, owner = v; return '.'.join(path) or 'null'
        if kind == 'float': return '%g' % v
        return repr(v)

    def dump(s, out=sys.stdout):
        def rec(e, depth):
            a = ' '.join(s.fmt_arg(k, v) for k, v, _ in e.args)
            out.write('%6d %s%s %s\n' % (e.mem, '  ' * depth, e.op, a))
            for k in e.kids: rec(k, depth + 1)
        for st in s.stmts: rec(st, 0)


def read_props_list(pk, b):
    """Skip a serialized FProperty list (UStruct::ChildProperties)."""
    def one():
        t = pk.rd_fname(b)
        pk.rd_fname(b); b.u32()                    # FField name, flags
        b.i32(); b.i32(); b.raw(8); b.raw(2)       # ArrayDim, ElementSize, PropertyFlags, RepIndex
        pk.rd_fname(b); b.u8()                     # RepNotifyFunc, BlueprintReplicationCondition
        if t == 'BoolProperty': b.raw(6)
        elif t in ('ObjectProperty', 'WeakObjectProperty', 'LazyObjectProperty', 'SoftObjectProperty',
                   'InterfaceProperty', 'StructProperty', 'ByteProperty', 'DelegateProperty',
                   'MulticastDelegateProperty', 'MulticastInlineDelegateProperty',
                   'MulticastSparseDelegateProperty', 'ObjectPtrProperty'):
            b.i32()
        elif t in ('ClassProperty', 'SoftClassProperty', 'ClassPtrProperty'): b.i32(); b.i32()
        elif t in ('ArrayProperty', 'SetProperty'): one()
        elif t == 'MapProperty': one(); one()
        elif t == 'EnumProperty': b.i32(); one()
        elif t == 'FieldPathProperty': pk.rd_fname(b)
        return t
    n = b.i32()
    for _ in range(n): one()
    return n


def struct_export(pk, ei):
    """Parse a UStruct-derived export.  Returns dict with script location and tail fields."""
    e = pk.exports[ei]
    start = e['off'] - pk.h['total']; end = start + e['size']
    b = Buf(pk.ue, start)
    pk.read_tagged(b, end)
    r = dict(next_off=b.o); b.i32()                 # UField::Next
    r['super'] = b.i32()
    r['children_off'] = b.o
    r['children'] = [b.i32() for _ in range(b.i32())]
    r['props_off'] = b.o
    read_props_list(pk, b)
    r['bc_size_off'] = b.o
    r['bc_size'], r['storage_size'] = b.i32(), b.i32()
    r['script_off'] = b.o
    b.o += r['storage_size']
    r['tail_off'] = b.o
    cls = pk.exp_class(e)
    if cls == 'Function':
        r['func_flags'] = b.u32()
        if r['func_flags'] & FUNC_NET: b.raw(2)
        r['eg_off'] = b.o
        r['eg_func'], r['eg_call_off'] = b.i32(), b.i32()
    r['end'] = end
    r['parsed_end'] = b.o
    return r


def disasm(pk, ei):
    r = struct_export(pk, ei)
    sc = Script(pk, r['script_off'], r['storage_size'])
    return r, sc


if __name__ == '__main__':
    pk = Package(sys.argv[1])
    flt = sys.argv[2] if len(sys.argv) > 2 else None
    for i, e in enumerate(pk.exports):
        if pk.exp_class(e) != 'Function': continue
        if flt and flt not in e['name']: continue
        r, sc = disasm(pk, i)
        ok = 'OK' if (sc.mem == r['bc_size'] and sc.b.o == r['script_off'] + r['storage_size']
                      and r['parsed_end'] == r['end']) else 'MISMATCH'
        print('=== %d %s  mem=%d/%d disk=%d  eg=%s@%d  flags=%x  %s' % (
            i + 1, e['name'], sc.mem, r['bc_size'], r['storage_size'], pk.ref(r['eg_func']),
            r['eg_call_off'], r['func_flags'], ok))
        sc.dump()
