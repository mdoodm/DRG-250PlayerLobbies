"""Parse and rebuild cooked UE4.27 UStruct/UFunction exports, and add local variables to functions.

Export layout (UStruct::Serialize and friends, cooked, editor-only data filtered out):

  UObject   tagged properties, terminated by the FName None
  UField    Next                           FPackageIndex (always 0 in cooked BPs)
  UStruct   SuperStruct                    FPackageIndex
            Children                       int32 n, n FPackageIndex (UFunctions; FProperties are not UFields)
            ChildProperties                int32 n, n x (FName type, FField::Serialize)
            bytecode size (in memory)      int32
            storage size (on disk)         int32
            Script                         storage size bytes
  UFunction FunctionFlags                  uint32
            RepOffset                      int16, only with FUNC_Net
            EventGraphFunction             FPackageIndex
            EventGraphCallOffset           int32
  (UClass, UScriptStruct etc. continue with their own data, kept here as an opaque tail)

FField::Serialize: Name (FName), Flags (uint32).  FProperty adds ArrayDim (int32), ElementSize (int32),
PropertyFlags (uint64), RepIndex (uint16), RepNotifyFunc (FName), BlueprintReplicationCondition (uint8),
then type-specific data (see PROP_EXTRA).  Offset_Internal is not serialized: UStruct::Link assigns
offsets and PropertiesSize when the function is loaded, and UFunction::InitializeDerivedMembers
recomputes NumParms/ParmsSize/ReturnValueOffset from the leading CPF_Parm properties.  So a local
can be added by appending one FProperty to ChildProperties; nothing else in the export stores sizes.

FNames are kept as raw (index, number) pairs so parse -> serialize is byte-identical.

Computed property flags (CPF_ZeroConstructor, CPF_IsPlainOldData, CPF_NoDestructor,
CPF_HasGetValueTypeHash) are stripped by the cooker (an int temporary is stored with PropertyFlags 0)
and re-derived at load.  The ubergraph's persistent frame is allocated from the ubergraph function's
linked size at run time; the class only stores the 16-byte UberGraphFrame pointer property.

API:
  st = parse_struct(names, data, cls)        parse export bytes (cls: 'Function', 'BlueprintGeneratedClass', ...)
  st.serialize() == data
  ref = add_local(writer, 'ExecuteUbergraph_X', 'MyInt', 'IntProperty')
  ref = add_local(writer, 'Func', 'Loc', 'StructProperty', struct='Vector')
  ref = add_local(writer, 'Func', 'Arr', 'ArrayProperty', inner='ObjectProperty', cls='Actor')
  block = asm.Let(ref.prop(), ref.var(), asm.IntConst(5))     # ref.out() for EX_LocalOutVariable
  data, _, _ = scriptpatch.edit_function(pk, ei, insert_at=0, block=block)
  graft_script(writer, ei, data)              # bytecode edits read the original package; keep the new locals
  Locals of an ubergraph are written from event stubs with EX_LetValueOnPersistentFrame (0x64) + ref.prop().
Tests: tests/test_addlocal.py
"""
import os, struct, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(1, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '_tools'))  # uasset.py
from uasset import Buf
import asm

FUNC_NET = 0x40

# type-specific data after FProperty::Serialize, in order
#   'ref'   FPackageIndex (PropertyClass, MetaClass, Struct, Enum, SignatureFunction, InterfaceClass)
#   'prop'  nested property via SerializeSingleField (FName type + FField::Serialize)
#   'name'  FName (FFieldPathProperty::PropertyClass)
#   'bool'  FBoolProperty: FieldSize, ByteOffset, ByteMask, FieldMask, BoolSize, NativeBool (6 x uint8)
PROP_EXTRA = {
    'BoolProperty': ('bool',),
    'ObjectProperty': ('ref',), 'WeakObjectProperty': ('ref',), 'LazyObjectProperty': ('ref',),
    'SoftObjectProperty': ('ref',), 'ObjectPtrProperty': ('ref',),
    'ClassProperty': ('ref', 'ref'), 'SoftClassProperty': ('ref', 'ref'), 'ClassPtrProperty': ('ref', 'ref'),
    'InterfaceProperty': ('ref',), 'StructProperty': ('ref',), 'ByteProperty': ('ref',),
    'DelegateProperty': ('ref',), 'MulticastDelegateProperty': ('ref',),
    'MulticastInlineDelegateProperty': ('ref',), 'MulticastSparseDelegateProperty': ('ref',),
    'ArrayProperty': ('prop',), 'SetProperty': ('prop',), 'MapProperty': ('prop', 'prop'),
    'EnumProperty': ('ref', 'prop'), 'FieldPathProperty': ('name',),
}
PLAIN_PROPS = {'IntProperty', 'Int8Property', 'Int16Property', 'Int64Property', 'UInt16Property',
               'UInt32Property', 'UInt64Property', 'FloatProperty', 'DoubleProperty', 'StrProperty',
               'NameProperty', 'TextProperty'}

# property flags (EPropertyFlags) used below
CPF_Parm = 0x80
CPF_OutParm = 0x100
CPF_ReturnParm = 0x400


class FProp:
    """One serialized FProperty.  name/type/rep_notify are (index, number) FName pairs;
    extra holds the PROP_EXTRA values (ints, FProp, (idx, num) or 6 bytes)."""
    __slots__ = ('type', 'name', 'flags', 'array_dim', 'element_size', 'prop_flags', 'rep_index',
                 'rep_notify', 'rep_cond', 'extra')

    def copy(s):
        n = FProp()
        for a in s.__slots__: setattr(n, a, getattr(s, a))
        n.extra = [x.copy() if isinstance(x, FProp) else x for x in s.extra]
        return n


def _fname(b):
    return b.take('<ii')


def read_prop(b, typename):
    """typename(idx) -> str.  Reads the FName type and the property."""
    p = FProp()
    p.type = _fname(b)
    t = typename(p.type[0])
    if p.type[1]: raise ValueError('numbered property type name')
    if t not in PROP_EXTRA and t not in PLAIN_PROPS: raise ValueError('unknown property type %s' % t)
    p.name = _fname(b); p.flags = b.u32()
    p.array_dim, p.element_size = b.i32(), b.i32()
    p.prop_flags = b.take('<Q'); p.rep_index = b.take('<H')
    p.rep_notify = _fname(b); p.rep_cond = b.u8()
    p.extra = []
    for k in PROP_EXTRA.get(t, ()):
        if k == 'ref': p.extra.append(b.i32())
        elif k == 'prop': p.extra.append(read_prop(b, typename))
        elif k == 'name': p.extra.append(_fname(b))
        elif k == 'bool': p.extra.append(bytes(b.raw(6)))
    return p


def write_prop(p):
    out = bytearray(struct.pack('<ii', *p.type) + struct.pack('<iiIii', p.name[0], p.name[1], p.flags,
                                                                p.array_dim, p.element_size))
    out += struct.pack('<QH', p.prop_flags, p.rep_index) + struct.pack('<ii', *p.rep_notify) + bytes([p.rep_cond])
    for x in p.extra:
        if isinstance(x, FProp): out += write_prop(x)
        elif isinstance(x, tuple): out += struct.pack('<ii', *x)
        elif isinstance(x, bytes): out += x
        else: out += struct.pack('<i', x)
    return bytes(out)


def skip_tagged(b, typename):
    """Skip UObject tagged properties up to and including the terminating None."""
    while True:
        n = _fname(b)
        if typename(n[0]) == 'None': return
        t = typename(_fname(b)[0])
        size, _idx = b.i32(), b.i32()
        if t == 'StructProperty': _fname(b); b.raw(16)
        elif t == 'BoolProperty': b.u8()
        elif t in ('ByteProperty', 'EnumProperty', 'ArrayProperty', 'SetProperty'): _fname(b)
        elif t == 'MapProperty': _fname(b); _fname(b)
        if b.u8(): b.raw(16)
        b.raw(size)


class StructExport:
    """A parsed UStruct-derived export.  serialize() rebuilds the bytes."""

    def __init__(s, names, data, cls):
        s.names, s.cls = names, cls
        tn = lambda i: names[i]
        b = Buf(bytes(data))
        skip_tagged(b, tn)
        s.tagged = bytes(data[:b.o])
        s.next, s.super = b.i32(), b.i32()
        s.children = [b.i32() for _ in range(b.i32())]
        s.props = [read_prop(b, tn) for _ in range(b.i32())]
        s.bc_size, storage = b.i32(), b.i32()
        s.script = bytes(b.raw(storage))
        s.func_flags = s.rep_offset = s.eg_func = s.eg_call_off = None
        if cls == 'Function':
            s.func_flags = b.u32()
            if s.func_flags & FUNC_NET: s.rep_offset = b.take('<h')
            s.eg_func, s.eg_call_off = b.i32(), b.i32()
        s.tail = bytes(data[b.o:])        # UClass/UScriptStruct data; empty for functions

    def prop_bytes_offset(s):
        """Offset of the ChildProperties count inside the export."""
        return len(s.tagged) + 8 + 4 + 4 * len(s.children)

    def script_offset(s):
        return s.prop_bytes_offset() + 4 + sum(len(write_prop(p)) for p in s.props) + 8

    def serialize(s):
        out = bytearray(s.tagged)
        out += struct.pack('<ii', s.next, s.super)
        out += struct.pack('<i%di' % len(s.children), len(s.children), *s.children)
        out += struct.pack('<i', len(s.props)) + b''.join(write_prop(p) for p in s.props)
        out += struct.pack('<ii', s.bc_size, len(s.script)) + s.script
        if s.cls == 'Function':
            out += struct.pack('<I', s.func_flags)
            if s.func_flags & FUNC_NET: out += struct.pack('<h', s.rep_offset)
            out += struct.pack('<ii', s.eg_func, s.eg_call_off)
        return bytes(out + s.tail)

    def pname(s, fn):
        i, n = fn
        return s.names[i] if n == 0 else '%s_%d' % (s.names[i], n - 1)


def parse_struct(names, data, cls):
    return StructExport(names, data, cls)


STRUCT_CLASSES = ('Function', 'DelegateFunction', 'SparseDelegateFunction')


def is_struct_class(cls):
    return cls in STRUCT_CLASSES or cls.endswith('GeneratedClass') or cls in ('UserDefinedStruct', 'ScriptStruct')


# --- adding locals ---------------------------------------------------------------------------------
def split_name(s):
    """FName(TEXT(s)) -> (base, number): a trailing _N (no leading zero) becomes number N + 1,
    the way the cooker stores K2Node_X_1 as name 'K2Node_X', number 2."""
    i = len(s)
    while i > 0 and s[i - 1].isdigit(): i -= 1
    digits = s[i:]
    if digits and i > 1 and s[i - 1] == '_' and (len(digits) == 1 or digits[0] != '0') \
            and int(digits) < 2 ** 31 - 2:
        return s[:i - 1], int(digits) + 1
    return s, 0


class LocalRef:
    """A function-local property as an asm operand.  On disk the property operand of
    EX_LocalVariable/EX_LocalOutVariable/EX_Let/EX_LetValueOnPersistentFrame is an FFieldPath:
    int32 1, FName (index, number), int32 ResolvedOwner = the function export; 8 bytes in memory."""

    def __init__(s, owner, fname, name, ptype):
        s.owner, s.fname, s.name, s.type = owner, fname, name, ptype
        s.writer = s.template = s.export = None

    def prop(s):
        return asm.raw(struct.pack('<iiii', 1, s.fname[0], s.fname[1], s.owner), 8)

    def var(s):
        return asm.op(0x00) + s.prop()      # EX_LocalVariable

    def out(s):
        return asm.op(0x48) + s.prop()      # EX_LocalOutVariable

    def __repr__(s):
        return 'LocalRef(%s %s owner=%d)' % (s.type, s.name, s.owner)


def names_of(w):
    """Name map including names the writer will append."""
    return list(w.pk.names) + list(w.new_names)


def find_function(pk, func):
    hits = [i for i, e in enumerate(pk.exports) if e['name'] == func and pk.exp_class(e) == 'Function']
    if len(hits) != 1: raise KeyError('function %s: %d matches in %s' % (func, len(hits), os.path.basename(pk.path)))
    return hits[0]


CORE_STRUCTS = {   # /Script/CoreUObject structs and their ElementSize in this build
    'Vector': 12, 'Rotator': 12, 'Transform': 48, 'Vector2D': 8, 'Vector4': 16, 'Quat': 16,
    'LinearColor': 16, 'Color': 4, 'IntPoint': 8, 'IntVector': 12, 'Guid': 16, 'Box': 28,
}
ELEMENT_SIZE = {
    'IntProperty': 4, 'Int8Property': 1, 'Int16Property': 2, 'Int64Property': 8, 'UInt16Property': 2,
    'UInt32Property': 4, 'UInt64Property': 8, 'FloatProperty': 4, 'DoubleProperty': 8,
    'StrProperty': 16, 'NameProperty': 12, 'TextProperty': 24, 'BoolProperty': 1, 'ByteProperty': 1,
    'EnumProperty': 1, 'ObjectProperty': 8, 'ClassProperty': 8, 'WeakObjectProperty': 8,
    'SoftObjectProperty': 48, 'SoftClassProperty': 48, 'InterfaceProperty': 16, 'ArrayProperty': 16,
    'SetProperty': 80,
}
REF_KINDS = {
    'class': ('Class', 'BlueprintGeneratedClass', 'WidgetBlueprintGeneratedClass', 'AnimBlueprintGeneratedClass'),
    'struct': ('ScriptStruct', 'UserDefinedStruct'),
    'enum': ('Enum', 'UserDefinedEnum'),
}


def import_package(pk, idx):
    """Outermost package name of an import (FPackageIndex < 0)."""
    while idx < 0:
        imp = pk.imports[-idx - 1]
        if imp['outer'] == 0: return imp['name']
        idx = imp['outer']
    return None


def resolve_ref(w, v, kind):
    """FPackageIndex of a class/struct/enum given as an index or as the name of an existing
    import/export.  Missing /Script/CoreUObject structs (Vector, Transform, ...) are imported."""
    if isinstance(v, int): return v
    pk, want = w.pk, REF_KINDS[kind]
    hits = [-(i + 1) for i, imp in enumerate(pk.imports) if imp['name'] == v and imp['cls'] in want]
    hits += [i + 1 for i, e in enumerate(pk.exports) if e['name'] == v and pk.exp_class(e) in want]
    if hits: return hits[0]
    if kind == 'struct' and v in CORE_STRUCTS:
        core = w.add_import('/Script/CoreUObject', 'Package', 0, '/Script/CoreUObject')
        return w.add_import('/Script/CoreUObject', 'ScriptStruct', core, v)
    raise KeyError('%s %s is not imported by %s; add it with Writer.add_import and pass the index'
                   % (kind, v, os.path.basename(pk.path)))


def make_prop(w, ptype, info):
    """A new FProperty with type data and type defaults (FField flags RF_Public, PropertyFlags 0:
    the stripped form the cooker writes for temporaries; computed flags are re-derived at load)."""
    if ptype not in ELEMENT_SIZE and ptype != 'StructProperty':
        raise ValueError('add_local: unsupported type %s' % ptype)
    p = FProp()
    p.type = (w.name(ptype), 0)
    p.name = (w.name('None'), 0); p.flags = 1
    p.array_dim = 1; p.element_size = ELEMENT_SIZE.get(ptype, 0); p.prop_flags = 0; p.rep_index = 0
    p.rep_notify = (w.name('None'), 0); p.rep_cond = 0
    p.extra = []
    if ptype == 'BoolProperty': p.extra = [bytes([1, 0, 1, 0xFF, 1, 1])]
    elif ptype in ('ObjectProperty', 'WeakObjectProperty', 'SoftObjectProperty', 'InterfaceProperty'):
        p.extra = [resolve_ref(w, info['cls'], 'class')]
    elif ptype in ('ClassProperty', 'SoftClassProperty'):
        p.extra = [resolve_ref(w, info.get('cls', 'Class'), 'class'), resolve_ref(w, info['meta'], 'class')]
    elif ptype == 'StructProperty':
        s = info['struct']
        p.extra = [resolve_ref(w, s, 'struct')]
        p.element_size = info.get('element_size') or CORE_STRUCTS.get(s if isinstance(s, str) else '', 0)
    elif ptype == 'ByteProperty':
        p.extra = [resolve_ref(w, info['enum'], 'enum') if info.get('enum') else 0]
    elif ptype == 'EnumProperty':
        u = make_prop(w, 'ByteProperty', {}); u.name = (w.name('UnderlyingType'), 0)
        p.extra = [resolve_ref(w, info['enum'], 'enum'), u]
    elif ptype in ('ArrayProperty', 'SetProperty'):
        sub = dict(info); itype = sub.pop('inner')
        p.extra = [make_prop(w, itype, sub)]
    return p


def type_signature(names, p):
    """Type tree with type references: what an existing property must share to serve as template."""
    return (names[p.type[0]],) + tuple(type_signature(names, x) if isinstance(x, FProp) else x
                                       for x in p.extra if not isinstance(x, bytes))


def find_template(w, func_ei, sig):
    """Existing non-parameter function local with the same type signature.  Among all of them the
    most common serialized form (ElementSize, PropertyFlags, FField flags, inner data) wins, so a
    one-off flag such as CPF_ConstParm on a single call-result temporary is not copied; ties go to
    the same function, then functions of the same kind (ubergraph or regular).
    Returns (export index, FProp, name) or None."""
    pk, names = w.pk, names_of(w)
    ug = pk.exports[func_ei]['name'].startswith('ExecuteUbergraph_')
    forms = {}
    for i, e in enumerate(pk.exports):
        if pk.exp_class(e) != 'Function': continue
        rank = 0 if i == func_ei else 1 if e['name'].startswith('ExecuteUbergraph_') == ug else 2
        st = parse_struct(names, w.export_bytes(i), 'Function')
        for p in st.props:
            if p.prop_flags & (CPF_Parm | CPF_OutParm | CPF_ReturnParm) or type_signature(names, p) != sig:
                continue
            q = p.copy(); _rename(q, (0, 0))
            f = forms.setdefault(write_prop(q), [0, 3, None])
            f[0] += 1
            if rank < f[1]: f[1], f[2] = rank, (i, p, st.pname(p.name))
    if not forms: return None
    return max(forms.values(), key=lambda f: (f[0], -f[1]))[2]


def _rename(p, name):
    p.name = name
    if len(p.extra) == 1 and isinstance(p.extra[0], FProp):
        p.extra[0].name = name             # array/set inner carries the outer's name


def _type_refs(p):
    for x in p.extra:
        if isinstance(x, FProp): yield from _type_refs(x)
        elif isinstance(x, int) and x: yield x


def add_local(writer, func, prop_name, prop_type, **typeinfo):
    """Append a local variable to UFunction `func` and return a LocalRef for bytecode.

    writer:    pkgwriter.Writer (a uasset.Package is wrapped in a new Writer, see ref.writer)
    func:      function export name (e.g. 'ExecuteUbergraph_BP_Foo') or export index
    prop_type: IntProperty FloatProperty BoolProperty StrProperty NameProperty TextProperty
               ObjectProperty(cls=) ClassProperty(meta=) StructProperty(struct=[, element_size=])
               ByteProperty([enum=]) EnumProperty(enum=) ArrayProperty/SetProperty(inner=, + inner's info)
               cls/meta/struct/enum: package index, or name of an existing import/export;
               CoreUObject structs (Vector, Rotator, Transform, ...) are imported when missing.

    PropertyFlags, FField flags, ElementSize and inner-property data are copied from an existing
    local of the same type (and same class/struct/enum) in the asset, so the new property looks like
    one the cooker wrote; ref.template names the copied local (None: type defaults were used).
    The property is appended after all existing ones (UFunction::InitializeDerivedMembers counts
    parameters only up to the first non-CPF_Parm property).  Type imports outside /Script/CoreUObject
    are added to the function's preload dependencies the way the cooker records them
    (structs/enums: SerializationBeforeSerialization, classes: CreateBeforeSerialization).
    """
    from pkgwriter import Writer
    w = writer if isinstance(writer, Writer) else Writer(writer)
    pk = w.pk
    ei = find_function(pk, func) if isinstance(func, str) else func
    st = parse_struct(names_of(w), w.export_bytes(ei), 'Function')
    if any(st.pname(p.name) == prop_name for p in st.props):
        raise ValueError('%s already has a property %s' % (pk.exports[ei]['name'], prop_name))
    newp = make_prop(w, prop_type, typeinfo)
    tpl = find_template(w, ei, type_signature(names_of(w), newp))
    template = None
    if tpl is not None:
        newp = tpl[1].copy()
        template = '%s.%s' % (pk.exports[tpl[0]]['name'], tpl[2])
    elif newp.element_size == 0:
        raise ValueError('add_local: ElementSize of %s unknown; pass element_size=' % prop_type)
    base, num = split_name(prop_name)
    fname = (w.name(base), num)
    _rename(newp, fname)
    st.names = names_of(w)
    st.props.append(newp)
    w.set_export(ei, st.serialize())
    # preload dependencies for the property's type objects
    deps = export_deps(w, ei)
    for r in _type_refs(newp):
        if r < 0 and -r - 1 >= len(pk.imports): continue          # import added just now: CoreUObject
        if r < 0 and import_package(pk, r) == '/Script/CoreUObject': continue
        cls = pk.imports[-r - 1]['cls'] if r < 0 else pk.exp_class(pk.exports[r - 1])
        g = 0 if cls in REF_KINDS['struct'] + REF_KINDS['enum'] else 1
        if r not in deps[g]:
            w.add_deps(ei, g, [r]); deps[g].append(r)
    ref = LocalRef(ei + 1, fname, prop_name, prop_type)
    ref.writer, ref.template, ref.export = w, template, ei
    return ref


def export_deps(w, ei):
    """Preload dependency groups of an export, including pending Writer additions."""
    pk = w.pk; h = pk.h
    pre = struct.unpack_from('<%di' % h['pre_count'], pk.ua, h['pre_off'])
    first, *cnt = struct.unpack_from('<5i', pk.ua, pk.exports[ei]['hdr_off'] + 84)
    groups, p = [], first
    for c in cnt:
        groups.append(list(pre[p:p + c]) if first >= 0 else []); p += c
    for g, idxs in w.extra_deps.get(ei, {}).items():
        groups[g] += idxs
    return groups


def graft_script(w, ei, edited):
    """Bytecode tools (scriptpatch.edit_function, fixes4.replace_expr) work on the original package
    and return whole export bytes.  After add_local changed the same export in the writer, take
    only the bytecode (sizes + script) from `edited` and put it into the writer's version."""
    names = names_of(w)
    cur = parse_struct(names, w.export_bytes(ei), 'Function')
    new = parse_struct(names, edited, 'Function')
    cur.bc_size, cur.script = new.bc_size, new.script
    w.set_export(ei, cur.serialize())


def function_props(pk, ei, data=None, names=None):
    """Parsed StructExport of a function export (from the package, or from given bytes)."""
    e = pk.exports[ei]
    if data is None:
        st = e['off'] - pk.h['total']; data = pk.ue[st:st + e['size']]
    return parse_struct(names or pk.names, bytes(data), 'Function')


