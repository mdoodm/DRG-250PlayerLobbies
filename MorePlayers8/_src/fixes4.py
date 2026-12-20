"""UI and game-event fixes for lobbies above 4 players.

Blueprint code that assumes at most 4 players, patched by exact-match bytecode edits:

  1. UI_TeamDisplay (space rig HUD): "Invite friends" shows only while PlayerArray.Length < 4.
     IntConst 4 -> players, so the button stays until the lobby is really full.
  2. SCREEN_MissionComplete_Regular.SetupCharacterBar: the end-of-mission character boxes stop
     at ActiveCharacterWidgets.Length < 4.  CharactersBar is a plain HorizontalBox of 400 px wide
     boxes (WindowSizeBox) with 100 px spacers, so 5+ boxes would run off a 1920 px screen.
     The gate is raised to min(players, MAX_ENDSCREEN_BARS) and, when more than 4 boxes were
     added, a new block centres the bar and sets its RenderScale to 3.8 / count (fits 1900 px).
     1-4 players run exactly the vanilla code (the new block is skipped).
  3. CharacterSelectionSwitcher.FindEndscreenActorPos: for 4+ players it reads
     EndScreenActorPositions_Four[index]; index >= 4 is out of bounds (dwarf at the origin,
     "Accessed None" spam).  The index becomes index % Length(EndScreenActorPositions_Four), so
     extra dwarves reuse the 4 stands (they overlap; the function returns a stand actor, so there
     is no cheap way to offset them).
  4. BP_GravitySalvage.SpawnTerminals: Lerp(Solo, 4Players, (max(n, 1) - 1) / 3) with no clamp,
     so the alpha grows past 1 above 4 players.  max(n, 1) -> Clamp(n, 1, 4).

Not patched: MENU_SpaceRigTemplate.UpdatePlayerCount passes SetNumPlayers(3, ...) to a
4-icon widget whose loops are bounded by its own 4 icons, so nothing reads out of bounds;
more icons would need new widgets.

usage (stand-alone check, writes to a temp dir): py -I fixes4.py [players]
"""
import os, struct, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.join(HERE, '..', '..', '_tools'))
import upak
from gamepaths import GAME_PAK
import kismet
import scriptpatch as sp
import asm as A
from uasset import Package
from pkgwriter import Writer

TEAMDISPLAY = 'FSD/Content/UI/HUD_SpaceRig/UI_TeamDisplay'
MISSIONCOMPLETE = 'FSD/Content/UI/Menu_MIssionCompleteMK2/SCREEN_MissionComplete_Regular'
CHARSWITCHER = 'FSD/Content/Character/CharacterSelection/CharacterSelectionSwitcher'
GRAVSALVAGE = 'FSD/Content/GameElements/GameEvents/GravitySalvage/BP_GravitySalvage'
ASSETS = (TEAMDISPLAY, MISSIONCOMPLETE, CHARSWITCHER, GRAVSALVAGE)

MAX_ENDSCREEN_BARS = 8      # mission-complete character boxes; at 8 the bar is drawn at 0.475x
ENDSCREEN_FIT = 3.8         # RenderScale = FIT / count: (400 * n + 100 * (n - 1)) * 3.8 / n < 1900

KISMET_OPS = {'Context', 'ClassContext', 'Context_FailSilent'}


class LayoutChanged(AssertionError):
    """Caught by build.main, which prints the "game probably updated" message."""


def expect(cond, what):
    if not cond:
        raise LayoutChanged(what + ' -- Deep Rock Galactic has probably been updated and changed '
                            'this asset; the UI/event fixes need updating (or build with --no-ui-fixes).')


# --- package helpers ---------------------------------------------------------------------
def extract(extract_dir, paths):
    pak = upak.Pak(GAME_PAK)
    for p in paths:
        for ext in ('.uasset', '.uexp'):
            dst = os.path.join(extract_dir, p + ext)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            open(dst, 'wb').write(pak.read(p + ext))


def find_func(pk, name):
    hits = [i for i, e in enumerate(pk.exports) if e['name'] == name and pk.exp_class(e) == 'Function']
    expect(len(hits) == 1, '%s: function %s not found' % (os.path.basename(pk.path), name))
    return hits[0]


def find_import(pk, name, cls=None, outer=None):
    for i, imp in enumerate(pk.imports):
        if imp['name'] == name and (cls is None or imp['cls'] == cls) and \
                (outer is None or pk.ref(imp['outer']) == outer):
            return -(i + 1)
    expect(False, '%s: import %s not found' % (os.path.basename(pk.path), name))


def math_func(pk, w, name):
    """KismetMathLibrary function import (added if the asset doesn't import it yet)."""
    return w.add_import('/Script/CoreUObject', 'Function', find_import(pk, 'KismetMathLibrary', 'Class'), name)


def disasm(pk, ei):
    r, sc = kismet.disasm(pk, ei)
    expect(sc.mem == r['bc_size'] and sc.b.o == r['script_off'] + r['storage_size']
           and r['parsed_end'] == r['end'], '%s does not decode to its stored size' % pk.exports[ei]['name'])
    return r, sc


def stmt_at(sc, mem):
    for s in sc.stmts:
        if s.mem == mem: return s
    return None


def sig(sc, e):
    """Readable structural form of an expression: [(depth, op, args)] with names resolved."""
    out = []
    def rec(x, d):
        out.append((d, x.op, tuple(sc.fmt_arg(k, v) for k, v, _ in x.args)))
        for k in x.kids: rec(k, d + 1)
    rec(e, 0)
    return out


def expect_stmt(sc, mem, want, where):
    """Statement at `mem` must have exactly the structure `want` (list of 'op args' strings)."""
    s = stmt_at(sc, mem)
    got = ['%s %s' % (op, ' '.join(a)) if a else op for d, op, a in sig(sc, s)] if s else None
    expect(got == want, '%s @%d changed:\n  expected %s\n  found    %s' % (where, mem, want, got))
    return s


def copy_expr(pk, e):
    """An existing expression as asm tokens (byte-identical, same in-memory size)."""
    return A.raw(pk.ue[e.disk:e.disk_end], e.mem_end - e.mem)


def dump(pk, ei, lo=0, hi=1 << 30, out=sys.stdout):
    r, sc = disasm(pk, ei)
    out.write('  %s  mem=%d disk=%d\n' % (pk.exports[ei]['name'], r['bc_size'], r['storage_size']))
    for s in sc.stmts:
        if lo <= s.mem <= hi:
            def rec(x, d):
                out.write('  %6d %s%s %s\n' % (x.mem, '  ' * d, x.op, ' '.join(sc.fmt_arg(k, v) for k, v, _ in x.args)))
                for k in x.kids: rec(k, d + 1)
            rec(s, 0)


def replace_expr(pk, ei, target, tokens):
    """New export bytes with expression `target` replaced by `tokens` (no labels).

    Fixes everything that depends on in-memory sizes: absolute code offsets past the target,
    the skip count of every Context whose skipped part contains the target, and the stored
    bytecode sizes.  Only for functions that are not ubergraphs (no entry points to remap)."""
    expect(not pk.exports[ei]['name'].startswith('ExecuteUbergraph'), 'replace_expr on an ubergraph')
    e = pk.exports[ei]
    start = e['off'] - pk.h['total']
    data = bytearray(pk.ue[start:start + e['size']])
    r, sc = disasm(pk, ei)
    so = r['script_off']
    new_disk, new_mem, _ = A.assemble(tokens, target.mem)
    delta = new_mem - (target.mem_end - target.mem)
    script = bytearray(pk.ue[so:so + r['storage_size']])
    for off, v in sp.abs_fields(sc):
        if v > target.mem:
            assert v >= target.mem_end, 'code offset into the replaced expression'
            struct.pack_into('<I', script, off - so, v + delta)
    for x in sp.walk(sc.stmts):
        if x.op in KISMET_OPS:
            inner = x.kids[1]
            if inner.mem <= target.mem < inner.mem_end:
                k, v, off = [a for a in x.args if a[0] == 'skip'][0]
                assert v == inner.mem_end - inner.mem
                struct.pack_into('<I', script, off - so, v + delta)
        elif x.op == 'Skip':
            expect(not (x.mem < target.mem < x.mem_end), 'EX_Skip around the replaced expression')
    a, b = target.disk - so, target.disk_end - so
    script = script[:a] + new_disk + script[b:]
    new = data[:so - start] + script + data[r['tail_off'] - start:]
    struct.pack_into('<ii', new, r['bc_size_off'] - start, r['bc_size'] + delta, r['storage_size'] + len(new_disk) - (b - a))
    return bytes(new), delta


def show(title, pk, ei, lo, hi):
    print('  %s:' % title)
    dump(pk, ei, lo, hi)


# --- 1. UI_TeamDisplay: Invite Friends button ----------------------------------------------
def fix_teamdisplay(staging, extract_dir, players, verbose):
    pk = Package(os.path.join(extract_dir, TEAMDISPLAY + '.uasset'))
    ei = find_func(pk, 'ExecuteUbergraph_UI_TeamDisplay')
    r, sc = disasm(pk, ei)
    hits = []
    for s in sc.stmts:
        if s.op != 'LetBool': continue
        c = s.kids[1]
        if c.op == 'CallMath' and pk.ref(c.args[0][1]) == 'Less_IntInt' and \
                c.kids[0].op == 'LocalVariable' and sc.fmt_arg(*c.kids[0].args[0][:2]) == 'CallFunc_Array_Length_ReturnValue' \
                and c.kids[1].op == 'IntConst' and c.kids[1].args[0][1] == 4:
            hits.append((s, c.kids[1]))
    expect(len(hits) == 1, 'UI_TeamDisplay: expected one Less_IntInt(PlayerArray length, 4), found %d' % len(hits))
    s, k = hits[0]
    prev = [x for x in sc.stmts if x.mem_end == s.mem]
    expect(prev and 'PlayerArray' in [a for _, _, aa in sig(sc, prev[0]) for a in aa],
           'UI_TeamDisplay: the < 4 test no longer follows Length(PlayerArray)')
    if verbose: show('UI_TeamDisplay before', pk, ei, prev[0].mem, s.mem)
    struct.pack_into('<i', pk.ue, k.args[0][2], players)       # IntConst: value fits any player count
    out = os.path.join(staging, TEAMDISPLAY + '.uasset')
    pk.save(out)
    pk2 = Package(out); ei2 = find_func(pk2, 'ExecuteUbergraph_UI_TeamDisplay')
    _, sc2 = disasm(pk2, ei2)
    expect_stmt(sc2, s.mem, ['LetBool', 'LocalVariable CallFunc_Less_IntInt_ReturnValue', 'CallMath Less_IntInt',
                             'LocalVariable CallFunc_Array_Length_ReturnValue', 'IntConst %d' % players,
                             'EndFunctionParms'], 'UI_TeamDisplay after')
    if verbose: show('UI_TeamDisplay after', pk2, ei2, s.mem, s.mem)
    return out


# --- 2. SCREEN_MissionComplete_Regular.SetupCharacterBar -----------------------------------
def fix_missioncomplete(staging, extract_dir, players, verbose):
    pk = Package(os.path.join(extract_dir, MISSIONCOMPLETE + '.uasset'))
    w = Writer(pk)
    ei = find_func(pk, 'SetupCharacterBar')
    r, sc = disasm(pk, ei)
    expect(r['bc_size'] == 1309, 'SetupCharacterBar size changed (%d)' % r['bc_size'])
    gate = expect_stmt(sc, 561, ['LetBool', 'LocalVariable CallFunc_Less_IntInt_ReturnValue_1',
                                 'CallMath Less_IntInt', 'LocalVariable CallFunc_Array_Length_ReturnValue_1',
                                 'IntConst 4', 'EndFunctionParms'], 'SetupCharacterBar gate')
    expect_stmt(sc, 502, ['Let CallFunc_Array_Length_ReturnValue_1', 'LocalVariable CallFunc_Array_Length_ReturnValue_1',
                          'Context 19 CallFunc_Array_Length_ReturnValue_1', 'ObjectConst Default__KismetArrayLibrary',
                          'FinalFunction Array_Length', 'InstanceVariable ActiveCharacterWidgets', 'EndFunctionParms'],
                'SetupCharacterBar gate length')
    expect_stmt(sc, 766, ['LetObj', 'LocalVariable CallFunc_AddChildToHorizontalBox_ReturnValue',
                          'Context 19 CallFunc_AddChildToHorizontalBox_ReturnValue', 'InstanceVariable CharactersBar',
                          'FinalFunction AddChildToHorizontalBox', 'LocalVariable Widget', 'EndFunctionParms'],
                'SetupCharacterBar add')
    ln = expect_stmt(sc, 1005, ['Let CallFunc_Array_Length_ReturnValue_2', 'LocalVariable CallFunc_Array_Length_ReturnValue_2',
                                'Context 19 CallFunc_Array_Length_ReturnValue_2', 'ObjectConst Default__KismetArrayLibrary',
                                'FinalFunction Array_Length', 'InstanceVariable ActiveCharacterWidgets', 'EndFunctionParms'],
                     'SetupCharacterBar count')
    expect_stmt(sc, 1064, ['LetBool', 'LocalVariable CallFunc_Less_IntInt_ReturnValue_2', 'CallMath Less_IntInt',
                           'LocalVariable CallFunc_Array_Length_ReturnValue_2', 'IntConst 4', 'EndFunctionParms'],
                'SetupCharacterBar centre test')
    tb = expect_stmt(sc, 1098, ['LetBool', 'LocalVariable Temp_bool_Variable', 'LocalVariable CallFunc_Less_IntInt_ReturnValue_2'],
                     'SetupCharacterBar centre flag')
    slot = expect_stmt(sc, 1117, ['LetObj', 'LocalVariable CallFunc_SlotAsVerticalBoxSlot_ReturnValue',
                                  'CallMath SlotAsVerticalBoxSlot', 'InstanceVariable CharactersBar', 'EndFunctionParms'],
                       'SetupCharacterBar slot')
    expect([pk.ref(a[1]) for a in [x for x in sp.walk([stmt_at(sc, 1146)]) if x.op == 'FinalFunction'][0].args] ==
           ['SetHorizontalAlignment'], 'SetupCharacterBar: alignment call moved')
    if verbose:
        show('SetupCharacterBar before (gate)', pk, ei, 561, 561)
        show('SetupCharacterBar before (around the insert point)', pk, ei, 1098, 1146)

    cap = min(players, MAX_ENDSCREEN_BARS)
    struct.pack_into('<i', pk.ue, gate.kids[1].kids[1].args[0][2], cap)

    widget = find_import(pk, 'Widget', 'Class', '/Script/UMG')
    set_scale = w.add_import('/Script/CoreUObject', 'Function', widget, 'SetRenderScale')
    divide = math_func(pk, w, 'Divide_FloatFloat')
    to_float = math_func(pk, w, 'Conv_IntToFloat')
    greater = math_func(pk, w, 'Greater_IntInt')
    vec2 = find_import(pk, 'Vector2D', 'ScriptStruct')
    count = copy_expr(pk, ln.kids[0])                        # LocalVariable CallFunc_Array_Length_ReturnValue_2
    bar = copy_expr(pk, slot.kids[1].kids[0])                # InstanceVariable CharactersBar
    scale = A.CallMath(divide, A.FloatConst(ENDSCREEN_FIT), A.CallMath(to_float, count))
    call = A.FinalFunction(set_scale, A.op(0x2F) + A.objref(vec2) + A.i32(8) + scale + scale + A.op(0x30))
    call_mem = A.mem(call)
    block = A.cat(
        A.JumpIfNot('vanilla', A.CallMath(greater, count, A.IntConst(4))),
        A.op(0x14) + copy_expr(pk, tb.kids[0]) + A.op(0x27),            # LetBool Temp_bool_Variable = True (centre)
        A.Context(bar, A.NULL_PROP, call),
        A.Label('vanilla'))
    data, blk_mem, labels = sp.edit_function(pk, ei, insert_at=1117, block=block)
    w.set_export(ei, data)
    w.add_deps(ei, 1, [set_scale, divide, to_float, greater, widget])
    out = os.path.join(staging, MISSIONCOMPLETE + '.uasset')
    w.save(out)

    pk2 = Package(out); ei2 = find_func(pk2, 'SetupCharacterBar')
    sp.check_insertion(pk, ei, pk2, ei2, 1117, blk_mem)
    _, sc2 = disasm(pk2, ei2)
    expect_stmt(sc2, 561, ['LetBool', 'LocalVariable CallFunc_Less_IntInt_ReturnValue_1', 'CallMath Less_IntInt',
                           'LocalVariable CallFunc_Array_Length_ReturnValue_1', 'IntConst %d' % cap, 'EndFunctionParms'],
                'SetupCharacterBar gate after')
    cnt = 'LocalVariable CallFunc_Array_Length_ReturnValue_2'
    sc_ = ['CallMath Divide_FloatFloat', 'FloatConst %g' % ENDSCREEN_FIT, 'CallMath Conv_IntToFloat', cnt,
           'EndFunctionParms', 'EndFunctionParms']
    expect_stmt(sc2, 1117, ['JumpIfNot %d' % (1117 + blk_mem), 'CallMath Greater_IntInt', cnt, 'IntConst 4',
                            'EndFunctionParms'], 'SetupCharacterBar block')
    expect_stmt(sc2, labels['vanilla'], ['LetObj', 'LocalVariable CallFunc_SlotAsVerticalBoxSlot_ReturnValue',
                                         'CallMath SlotAsVerticalBoxSlot', 'InstanceVariable CharactersBar',
                                         'EndFunctionParms'], 'SetupCharacterBar after block')
    s3 = [s for s in sc2.stmts if 1117 < s.mem < labels['vanilla']]
    got = [['%s %s' % (op, ' '.join(a)) if a else op for d, op, a in sig(sc2, s)] for s in s3]
    want = [['LetBool', 'LocalVariable Temp_bool_Variable', 'True'],
            ['Context %d null' % call_mem, 'InstanceVariable CharactersBar', 'FinalFunction SetRenderScale', 'StructConst Vector2D 8']
            + sc_ + sc_ + ['EndStructConst', 'EndFunctionParms']]
    expect(got == want, 'SetupCharacterBar block decodes differently:\n%s' % got)
    if verbose:
        show('SetupCharacterBar after (gate)', pk2, ei2, 561, 561)
        show('SetupCharacterBar after (new block, then vanilla)', pk2, ei2, 1098, labels['vanilla'])
    return out


# --- 3. CharacterSelectionSwitcher.FindEndscreenActorPos -----------------------------------
def fix_endscreen(staging, extract_dir, players, verbose):
    pk = Package(os.path.join(extract_dir, CHARSWITCHER + '.uasset'))
    w = Writer(pk)
    ei = find_func(pk, 'FindEndscreenActorPos')
    r, sc = disasm(pk, ei)
    st = expect_stmt(sc, 389, ['Context 37 null', 'ObjectConst Default__KismetArrayLibrary', 'FinalFunction Array_Get',
                               'InstanceVariable EndScreenActorPositions_Four', 'LocalVariable index',
                               'LocalVariable CallFunc_Array_Get_Item', 'EndFunctionParms'],
                     'FindEndscreenActorPos 4+ case')
    expect(r['bc_size'] == 470 and stmt_at(sc, 467) is not None and stmt_at(sc, 467).op == 'Return',
           'FindEndscreenActorPos layout changed')
    for m, n in ((0, 1), (127, 2), (258, 3)):
        s = stmt_at(sc, m)
        expect(s is not None and sig(sc, s)[2][1] == 'CallMath' and sig(sc, s)[4] == (2, 'IntConst', (repr(n),)),
               'FindEndscreenActorPos: %d-player case moved' % n)
    if verbose: show('FindEndscreenActorPos before', pk, ei, 389, 470)
    arr_lib, get = st.kids[0], st.kids[1]
    four, index = get.kids[0], get.kids[1]
    percent = math_func(pk, w, 'Percent_IntInt')
    length = find_import(pk, 'Array_Length', 'Function', 'KismetArrayLibrary')
    new_index = A.CallMath(percent, copy_expr(pk, index),
                           A.Context(copy_expr(pk, arr_lib), A.NULL_PROP,
                                     A.FinalFunction(length, copy_expr(pk, four))))
    data, delta = replace_expr(pk, ei, index, new_index)
    w.set_export(ei, data)
    w.add_deps(ei, 1, [percent])
    out = os.path.join(staging, CHARSWITCHER + '.uasset')
    w.save(out)

    pk2 = Package(out); ei2 = find_func(pk2, 'FindEndscreenActorPos')
    r2, sc2 = disasm(pk2, ei2)
    expect(r2['bc_size'] == 470 + delta, 'FindEndscreenActorPos size')
    for m in (0, 127, 258):            # earlier statements unchanged apart from the Jump target
        a = [x for x in sig(sc, stmt_at(sc, m))]; b = [x for x in sig(sc2, stmt_at(sc2, m))]
        expect(a == b, 'FindEndscreenActorPos statement %d changed' % m)
    jumps = [x.args[0][1] for x in sp.walk(sc2.stmts) if x.op == 'Jump']
    expect(jumps == [467 + delta] * 3 and stmt_at(sc2, 467 + delta).op == 'Return', 'jumps not remapped: %s' % jumps)
    expect_stmt(sc2, 389, ['Context %d null' % (37 + delta), 'ObjectConst Default__KismetArrayLibrary',
                           'FinalFunction Array_Get', 'InstanceVariable EndScreenActorPositions_Four',
                           'CallMath Percent_IntInt', 'LocalVariable index', 'Context 19 null',
                           'ObjectConst Default__KismetArrayLibrary', 'FinalFunction Array_Length',
                           'InstanceVariable EndScreenActorPositions_Four', 'EndFunctionParms', 'EndFunctionParms',
                           'LocalVariable CallFunc_Array_Get_Item', 'EndFunctionParms'], 'FindEndscreenActorPos after')
    if verbose: show('FindEndscreenActorPos after', pk2, ei2, 389, 470 + delta)
    return out


# --- 4. BP_GravitySalvage.SpawnTerminals -----------------------------------------------------
def fix_gravsalvage(staging, extract_dir, players, verbose):
    pk = Package(os.path.join(extract_dir, GRAVSALVAGE + '.uasset'))
    w = Writer(pk)
    ei = find_func(pk, 'SpawnTerminals')
    r, sc = disasm(pk, ei)
    st = expect_stmt(sc, 247, ['Let CallFunc_Max_ReturnValue', 'LocalVariable CallFunc_Max_ReturnValue',
                               'CallMath Max', 'LocalVariable CallFunc_Array_Length_ReturnValue', 'IntConst 1',
                               'EndFunctionParms'], 'SpawnTerminals max(n, 1)')
    expect_stmt(sc, 166, ['Let CallFunc_Array_Length_ReturnValue', 'LocalVariable CallFunc_Array_Length_ReturnValue',
                          'Context 41 CallFunc_Array_Length_ReturnValue', 'ObjectConst Default__KismetArrayLibrary',
                          'FinalFunction Array_Length', 'Context 9 PlayerArray', 'LocalVariable CallFunc_GetGameState_ReturnValue',
                          'InstanceVariable PlayerArray', 'EndFunctionParms'], 'SpawnTerminals player count')
    expect_stmt(sc, 289, ['Let CallFunc_Subtract_IntInt_ReturnValue_1', 'LocalVariable CallFunc_Subtract_IntInt_ReturnValue_1',
                          'CallMath Subtract_IntInt', 'LocalVariable CallFunc_Max_ReturnValue', 'IntConst 1',
                          'EndFunctionParms'], 'SpawnTerminals n - 1')
    expect_stmt(sc, 368, ['Let CallFunc_Divide_FloatFloat_ReturnValue', 'LocalVariable CallFunc_Divide_FloatFloat_ReturnValue',
                          'CallMath Divide_FloatFloat', 'LocalVariable CallFunc_Conv_IntToFloat_ReturnValue',
                          'FloatConst 3', 'EndFunctionParms'], 'SpawnTerminals / 3')
    if verbose: show('SpawnTerminals before', pk, ei, 166, 368)
    call = st.kids[1]
    clamp = math_func(pk, w, 'Clamp')
    new = A.CallMath(clamp, copy_expr(pk, call.kids[0]), A.IntConst(1), A.IntConst(4))
    data, delta = replace_expr(pk, ei, call, new)
    w.set_export(ei, data)
    w.add_deps(ei, 1, [clamp])
    out = os.path.join(staging, GRAVSALVAGE + '.uasset')
    w.save(out)

    pk2 = Package(out); ei2 = find_func(pk2, 'SpawnTerminals')
    r2, sc2 = disasm(pk2, ei2)
    expect(r2['bc_size'] == r['bc_size'] + delta, 'SpawnTerminals size')
    expect_stmt(sc2, 247, ['Let CallFunc_Max_ReturnValue', 'LocalVariable CallFunc_Max_ReturnValue', 'CallMath Clamp',
                           'LocalVariable CallFunc_Array_Length_ReturnValue', 'IntConst 1', 'IntConst 4',
                           'EndFunctionParms'], 'SpawnTerminals after')
    # every later statement is the same code, moved by delta
    old = {s.mem: s for s in sc.stmts}; newm = {s.mem: s for s in sc2.stmts}
    for m, s in old.items():
        if m == 247: continue
        m2 = m + delta if m > 247 else m
        expect(m2 in newm, 'SpawnTerminals: statement %d lost' % m)
        a = sp.statement_signature(sc, s); b = sp.statement_signature(sc2, newm[m2])
        expect(a == b, 'SpawnTerminals: statement %d changed' % m)
    old_abs = sorted(v + (delta if v > 247 else 0) for _, v in sp.abs_fields(sc))
    expect(old_abs == sorted(v for _, v in sp.abs_fields(sc2)), 'SpawnTerminals: code offsets not remapped')
    if verbose: show('SpawnTerminals after', pk2, ei2, 247, 289 + delta)
    return out


def stage(staging_dir, extract_dir, players, verbose=True):
    """Extract, patch and save the four assets into staging_dir; returns their .uasset paths."""
    expect(players >= 5, 'fixes4 is for 5+ players')
    extract(extract_dir, ASSETS)
    return [f(staging_dir, extract_dir, players, verbose)
            for f in (fix_teamdisplay, fix_missioncomplete, fix_endscreen, fix_gravsalvage)]


if __name__ == '__main__':
    import tempfile
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 8
    tmp = tempfile.mkdtemp(prefix='fixes4_')
    import build
    for p in stage(os.path.join(tmp, 'staging'), os.path.join(tmp, 'extract'), n):
        pk, nf = build.verify_asset(p)
        print('verified', os.path.relpath(p, tmp), 'exports', len(pk.exports), 'functions', nf)
    print('players', n, 'OK; output in', tmp)
