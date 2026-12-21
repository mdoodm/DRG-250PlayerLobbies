"""Tests for ustruct.py: UStruct/UFunction export round trip and adding function locals.

Offline only: reads the game's pak, writes to a temp dir, never starts the game.

  py -I tests/test_addlocal.py              round trip + add-local patch + pak check
  py -I tests/test_addlocal.py --regression also rebuild the mod at 8 and 250 players from the
                                            base commit and from this tree and compare the paks
  py -I tests/test_addlocal.py --keep       keep the temp dir
"""
import hashlib, os, random, shutil, struct, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.dirname(HERE)
TOOLS = os.path.join(SRC, '..', '..', '_tools')
sys.path[:0] = [SRC, TOOLS]
import upak, pakcheck
from gamepaths import GAME_PAK
import asm as A
import kismet
import scriptpatch as sp
import ustruct as U
from uasset import Package
from pkgwriter import Writer

NAMED = [
    'FSD/Content/Game/BP_GameMode',
    'FSD/Content/GameElements/GameEvents/RewardDispenser/BP_RewardFrame',
    'FSD/Content/GameElements/GameEvents/RewardDispenser/BP_RewardDispenser',
    'FSD/Content/Character/CharacterSelection/CharacterSelectionSwitcher',
    'FSD/Content/Character/BP_PlayerCharacter',
    'FSD/Content/Game/BP_PlayerController',
    'FSD/Content/Game/BP_GameState',
    'FSD/Content/Game/SpaceRig/BP_SpaceRig_GamemOde',
    'FSD/Content/UI/HUD_SpaceRig/UI_TeamDisplay',
    'FSD/Content/GameElements/GameEvents/GravitySalvage/BP_GravitySalvage',
    'FSD/Content/UI/Menu_MIssionCompleteMK2/SCREEN_MissionComplete_Regular',
    'FSD/Content/LevelElements/Droppod/BP_DropPod_Landing',
    'FSD/Content/UI/Menu_Tab/HUD_TabPlayerList_InteractableV2',
]
N_RANDOM = 40          # plus this many Blueprint assets picked with a fixed seed
SUBJECT = 'FSD/Content/Character/CharacterSelection/CharacterSelectionSwitcher'
BASE_REV = 'c714118'   # last commit before ustruct.py; the regression build compares against it


def extract(pak, paths, out):
    for p in paths:
        for ext in ('.uasset', '.uexp'):
            d = os.path.join(out, p + ext)
            os.makedirs(os.path.dirname(d), exist_ok=True)
            open(d, 'wb').write(pak.read(p + ext))
    return [os.path.join(out, p + '.uasset') for p in paths]


def pick_assets(pak):
    bps = sorted(p[:-7] for p in pak.entries if p.endswith('.uasset') and p.startswith('FSD/Content/')
                 and os.path.basename(p).split('_')[0] in ('BP', 'WND', 'UI', 'ITM', 'WPN', 'HUD'))
    rnd = random.Random(1234)
    return NAMED + [p for p in rnd.sample(bps, N_RANDOM + len(NAMED)) if p not in NAMED][:N_RANDOM]


def export_bytes(pk, i):
    e = pk.exports[i]; st = e['off'] - pk.h['total']
    return bytes(pk.ue[st:st + e['size']])


# --- 1. round trip -----------------------------------------------------------------------------
def test_roundtrip(files):
    """parse -> serialize is byte-identical for every UStruct export; the parsed layout agrees with
    kismet.struct_export (script offset, sizes) for every function."""
    count, by_cls, nprops, ntypes = 0, {}, 0, set()
    for f in files:
        pk = Package(f)
        for i, e in enumerate(pk.exports):
            cls = pk.exp_class(e)
            if not U.is_struct_class(cls): continue
            data = export_bytes(pk, i)
            st = U.parse_struct(pk.names, data, cls)
            assert st.serialize() == data, ('round trip', f, e['name'])
            if cls == 'Function':
                r = kismet.struct_export(pk, i)
                base = e['off'] - pk.h['total']
                assert r['script_off'] - base == st.script_offset(), (f, e['name'])
                assert (r['bc_size'], r['storage_size']) == (st.bc_size, len(st.script))
                assert (r['func_flags'], r['eg_func'], r['eg_call_off']) == (st.func_flags, st.eg_func, st.eg_call_off)
                assert st.tail == b'', (f, e['name'], 'function tail')
                # parameters always come before locals (InitializeDerivedMembers relies on it)
                parm = [bool(p.prop_flags & U.CPF_Parm) for p in st.props]
                assert parm == sorted(parm, reverse=True), (f, e['name'], 'parm after local')
            nprops += len(st.props)
            ntypes |= {pk.names[p.type[0]] for p in st.props}
            by_cls[cls] = by_cls.get(cls, 0) + 1; count += 1
    print('round trip OK: %d assets, %d UStruct exports %s, %d properties, %d property types'
          % (len(files), count, by_cls, nprops, len(ntypes)))
    print('  types:', ' '.join(sorted(t.replace('Property', '') for t in ntypes)))
    return count


# --- 2. add locals + use them -----------------------------------------------------------------------
def sig(sc, e):
    out = []
    def rec(x):
        out.append(('%s %s' % (x.op, ' '.join(sc.fmt_arg(k, v) for k, v, _ in x.args))).strip())
        for k in x.kids: rec(k)
    rec(e)
    return out


def stmt_at(sc, mem):
    return [s for s in sc.stmts if s.mem == mem][0]


def test_patch(src_uasset, tmp):
    pk = Package(src_uasset)
    w = Writer(pk)
    func = 'FindEndscreenActorPos'
    ug = 'ExecuteUbergraph_CharacterSelectionSwitcher'
    stub = 'OnForgingDone'
    fi, ui, si = (U.find_function(pk, n) for n in (func, ug, stub))
    def plist(st): return [(st.pname(p.name), st.names[p.type[0]]) for p in st.props]
    before = {n: plist(U.function_props(pk, i)) for n, i in ((func, fi), (ug, ui))}
    n_imports = len(pk.imports)

    # locals in a regular function
    li = U.add_local(w, func, 'AddLocal_Int', 'IntProperty')
    lv = U.add_local(w, func, 'AddLocal_Vec', 'StructProperty', struct='Vector')
    lt = U.add_local(w, func, 'AddLocal_Xform_1', 'StructProperty', struct='Transform')
    # a CoreUObject struct the asset does not import yet: the import is added
    have = {imp['name'] for imp in pk.imports}
    missing = [n for n in ('Rotator', 'LinearColor', 'Vector2D', 'Quat') if n not in have][0]
    lm = U.add_local(w, func, 'AddLocal_New', 'StructProperty', struct=missing)
    ls =U.add_local(w, func, 'AddLocal_Str', 'StrProperty')
    lb = U.add_local(w, func, 'AddLocal_Bool', 'BoolProperty')
    lf = U.add_local(w, func, 'AddLocal_Float', 'FloatProperty')
    lo = U.add_local(w, func, 'AddLocal_Actor', 'ObjectProperty', cls='Actor')
    la = U.add_local(w, func, 'AddLocal_Actors', 'ArrayProperty', inner='ObjectProperty', cls='Actor')
    lai = U.add_local(w, func, 'AddLocal_Ints', 'ArrayProperty', inner='IntProperty')
    lav = U.add_local(w, func, 'AddLocal_Vecs', 'ArrayProperty', inner='StructProperty', struct='Vector')
    # a local in the ubergraph (persistent frame)
    lu = U.add_local(w, ug, 'AddLocal_UberInt', 'IntProperty')
    refs = [li, lv, lt, lm, ls, lb, lf, lo, la, lai, lav, lu]
    for r in refs:
        print('  added %-18s %-15s owner=%d fname=%s template=%s' % (r.name, r.type, r.owner, r.fname, r.template))
    assert lt.fname == (w.name('AddLocal_Xform'), 2), lt.fname      # numbered FName, like the cooker
    try:
        U.add_local(w, func, 'AddLocal_Int', 'IntProperty'); raise AssertionError('duplicate accepted')
    except ValueError:
        pass

    # bytecode: at the start of the function
    #   Let AddLocal_Int = 5 ; Let AddLocal_Vec = (1, 2, 3) ; AddLocal_Bool = True ; AddLocal_Float = 0.5
    vec = A.op(0x23) + A.raw(struct.pack('<3f', 1.0, 2.0, 3.0))
    block = A.cat(A.Let(li.prop(), li.var(), A.IntConst(5)),
                  A.Let(lv.prop(), lv.var(), vec),
                  A.op(0x14) + lb.var() + A.op(0x27),                       # LetBool
                  A.Let(lf.prop(), A.LocalVariable(lf.prop()), A.FloatConst(0.5)))
    data, blk_mem, _ = sp.edit_function(pk, fi, insert_at=0, block=block)
    U.graft_script(w, fi, data)
    # ubergraph: before EndOfScript (keeps every entry point); stub: write the persistent frame
    r_ug, sc_ug = kismet.disasm(pk, ui)
    eos = [s for s in sc_ug.stmts if s.op == 'EndOfScript'][0].mem
    data, ug_mem, _ = sp.edit_function(pk, ui, insert_at=eos, block=A.Let(lu.prop(), lu.var(), A.IntConst(7)))
    U.graft_script(w, ui, data)
    assert kismet.struct_export(pk, si)['eg_func'] == 0, 'stub uses the event-graph fast call'
    persist = A.op(0x64) + lu.prop() + A.IntConst(9)                     # LetValueOnPersistentFrame
    data, st_mem, _ = sp.edit_function(pk, si, insert_at=0, block=persist)
    w.set_export(si, data)

    out = os.path.join(tmp, 'staging', SUBJECT + '.uasset')
    w.save(out)

    # re-parse everything
    import build
    pk2, nf = build.verify_asset(out)
    print('  verify_asset OK: %d exports, %d functions decode to their exact stored sizes' % (len(pk2.exports), nf))
    for i, e in enumerate(pk2.exports):
        cls = pk2.exp_class(e)
        if U.is_struct_class(cls):
            d = export_bytes(pk2, i)
            assert U.parse_struct(pk2.names, d, cls).serialize() == d, e['name']
    assert len(pk2.imports) == n_imports + 1 and pk2.imports[-1]['name'] == missing \
        and pk2.imports[-1]['cls'] == 'ScriptStruct' \
        and pk2.ref(pk2.imports[-1]['outer']) == '/Script/CoreUObject', pk2.imports[-3:]
    print('  new import: %s (ScriptStruct in /Script/CoreUObject)' % missing)

    # properties: old ones unchanged, new ones appended with template flags
    for n, i in ((func, fi), (ug, ui)):
        st = U.function_props(pk2, i)
        got = [(st.pname(p.name), pk2.names[p.type[0]]) for p in st.props]
        new = [(r.name, r.type) for r in refs if r.export == i]
        assert got == before[n] + new, (n, got[-12:])
        for p in st.props[len(before[n]):]:
            if pk2.names[p.type[0]] == 'ArrayProperty':
                assert p.extra[0].name == p.name, 'array inner name'
        print('  %s: %d properties (%d new):' % (n, len(got), len(new)))
        for p in st.props[len(before[n]):]:
            inner = p.extra[0] if p.extra and isinstance(p.extra[0], U.FProp) else None
            print('     %-18s %-15s ElementSize=%-3d PropertyFlags=%#x FieldFlags=%d%s' % (
                st.pname(p.name), pk2.names[p.type[0]], p.element_size, p.prop_flags, p.flags,
                ' inner=%s/%d/%#x' % (pk2.names[inner.type[0]], inner.element_size, inner.prop_flags) if inner else ''))
    # template flags equal an existing local's flags of the same type
    pk0 = Package(src_uasset)
    flags0 = {}
    for i, e in enumerate(pk0.exports):
        if pk0.exp_class(e) != 'Function': continue
        st0 = U.function_props(pk0, i)
        for p in st0.props:
            flags0.setdefault(U.type_signature(pk0.names, p), set()).add((p.element_size, p.prop_flags, p.flags))
    st = U.function_props(pk2, fi)
    for p in st.props[len(before[func]):]:
        s = U.type_signature(pk2.names, p)
        if s in flags0:
            assert (p.element_size, p.prop_flags, p.flags) in flags0[s], st.pname(p.name)

    # bytecode decodes and references the new locals (FFieldPath: [name], owner = function export)
    r2, sc2 = kismet.disasm(pk2, fi)
    want = [['Let AddLocal_Int', 'LocalVariable AddLocal_Int', 'IntConst 5'],
            ['Let AddLocal_Vec', 'LocalVariable AddLocal_Vec', "VectorConst (1.0, 2.0, 3.0)"],
            ['LetBool', 'LocalVariable AddLocal_Bool', 'True'],
            ['Let AddLocal_Float', 'LocalVariable AddLocal_Float', 'FloatConst 0.5']]
    got = [sig(sc2, s) for s in sc2.stmts[:4]]
    assert got == want, got
    for x in sp.walk(sc2.stmts[:4]):
        for k, v, o in x.args:
            if k == 'prop': assert v[1] == fi + 1 and len(v[0]) == 1, v
    sp.check_insertion(pk0, fi, pk2, fi, 0, blk_mem)
    sp.check_insertion(pk0, ui, pk2, ui, eos, ug_mem)
    sp.check_insertion(pk0, si, pk2, si, 0, st_mem)
    r3, sc3 = kismet.disasm(pk2, ui)
    assert sig(sc3, stmt_at(sc3, eos)) == ['Let AddLocal_UberInt', 'LocalVariable AddLocal_UberInt', 'IntConst 7']
    r4, sc4 = kismet.disasm(pk2, si)
    s4 = sc4.stmts[0]
    assert sig(sc4, s4) == ['LetValueOnPersistentFrame AddLocal_UberInt', 'IntConst 9'] and s4.args[0][1][1] == ui + 1
    print('  bytecode %s (mem %d -> %d):' % (func, r2['bc_size'] - blk_mem, r2['bc_size']))
    for s in sc2.stmts[:4]:
        print('     %4d %s' % (s.mem, ' | '.join(sig(sc2, s))))
    print('  bytecode %s @%d: %s' % (ug, eos, ' | '.join(sig(sc3, stmt_at(sc3, eos)))))
    print('  bytecode %s @0: %s (owner export %d = %s)' % (stub, ' | '.join(sig(sc4, s4)), ui + 1, ug))

    # LocalOutVariable encodes the same FFieldPath (decoded standalone; not placed in the function)
    tok = A.cat(A.Let(li.prop(), li.out(), A.IntConst(1)), A.op(0x53))
    blob, mem, _ = A.assemble(tok, 0)
    pk2.ue = bytearray(blob)
    sc5 = kismet.Script(pk2, 0, len(blob))
    assert sig(sc5, sc5.stmts[0]) == ['Let AddLocal_Int', 'LocalOutVariable AddLocal_Int', 'IntConst 1'] and sc5.mem == mem
    assert sc5.stmts[0].kids[0].args[0][1] == (['AddLocal_Int'], fi + 1)
    print('  LocalOutVariable decodes: %s' % ' | '.join(sig(sc5, sc5.stmts[0])))

    # preload deps: the Actor class import (used by the new ObjectProperty) is in group 1
    actor = U.resolve_ref(Writer(pk0), 'Actor', 'class')
    assert actor in U.export_deps(Writer(Package(out)), fi)[1]

    # pack the patched asset into a temp pak and check it
    pak = os.path.join(tmp, 'addlocal_test.pak')
    files = upak.pack(os.path.join(tmp, 'staging'), pak)
    assert pakcheck.check(pak, os.path.join(tmp, 'staging')), 'pakcheck'
    print('  packed %s (%d files), pakcheck OK' % (os.path.basename(pak), len(files)))


def test_split_name():
    cases = {'Foo': ('Foo', 0), 'Foo_0': ('Foo', 1), 'Foo_12': ('Foo', 13), 'Foo_012': ('Foo_012', 0),
             'Foo1': ('Foo1', 0), '_1': ('_1', 0), 'A_B_3': ('A_B', 4)}
    for s, want in cases.items():
        assert U.split_name(s) == want, (s, U.split_name(s))


# --- 3. regression: the shipped build is unchanged --------------------------------------------------
MOD_DIR, PAK_NAME = '250PlayerLobbies', '250PlayerLobbies_P.pak'
OLD_MOD_DIR, OLD_PAK_NAME = 'MorePlayers8', 'MorePlayers8_P.pak'   # layout at BASE_REV, before the rename


def build_pak(tree, players, mod_dir=MOD_DIR, pak_name=PAK_NAME):
    r = subprocess.run([sys.executable, '-I', 'build.py', str(players)], cwd=os.path.join(tree, mod_dir, '_src'),
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
    return open(os.path.join(tree, mod_dir, pak_name), 'rb').read()


def copy_tree(dst):
    root = os.path.normpath(os.path.join(SRC, '..', '..'))
    for d in (MOD_DIR + '/_src', '_tools'):
        for f in os.listdir(os.path.join(root, d)):
            if f.endswith('.py'):
                os.makedirs(os.path.join(dst, d), exist_ok=True)
                shutil.copy(os.path.join(root, d, f), os.path.join(dst, d, f))
    shutil.copy(os.path.join(root, MOD_DIR, 'VALUES.md'), os.path.join(dst, MOD_DIR, 'VALUES.md'))


def test_regression(tmp):
    root = os.path.normpath(os.path.join(SRC, '..', '..'))
    base, cur = os.path.join(tmp, 'base'), os.path.join(tmp, 'cur')
    os.makedirs(base)
    arc = subprocess.run(['git', 'archive', BASE_REV, OLD_MOD_DIR, '_tools'], cwd=root, capture_output=True, check=True).stdout
    import io, tarfile
    tarfile.open(fileobj=io.BytesIO(arc)).extractall(base, filter='data')
    copy_tree(cur)
    for n in (8, 250):
        a, b = build_pak(base, n, OLD_MOD_DIR, OLD_PAK_NAME), build_pak(cur, n)
        ha, hb = hashlib.sha256(a).hexdigest(), hashlib.sha256(b).hexdigest()
        print('  %3d players: base %s  this tree %s  %s' % (n, ha[:16], hb[:16], 'IDENTICAL' if a == b else 'DIFFERENT'))
        assert a == b, 'build at %d players changed' % n


def main():
    keep = '--keep' in sys.argv
    tmp = tempfile.mkdtemp(prefix='addlocal_')
    try:
        pak = upak.Pak(GAME_PAK)
        paths = pick_assets(pak)
        files = extract(pak, paths, os.path.join(tmp, 'extract'))
        test_split_name()
        print('[1] round trip')
        test_roundtrip(files)
        print('[2] add locals to %s (throwaway copy)' % os.path.basename(SUBJECT))
        test_patch(os.path.join(tmp, 'extract', SUBJECT + '.uasset'), tmp)
        if '--regression' in sys.argv:
            print('[3] regression: build at 8 and 250 players, base %s vs this tree' % BASE_REV)
            test_regression(tmp)
        print('ALL OK')
    finally:
        if keep: print('temp dir kept:', tmp)
        else: shutil.rmtree(tmp, ignore_errors=True)


if __name__ == '__main__':
    main()
