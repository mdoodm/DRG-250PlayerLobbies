"""Machine-event rewards for lobbies above 4 players (called from build.py stage_all()).

What the game does (cooked Blueprints + native code in FSD-Win64-Shipping.exe, image base 0x140000000):

  * BP_RewardFrame (the reward machine of the Core Infuser and the other machine events) has 4
    ChildActorComponents Dispenser1-4 whose child actors are BP_RewardDispenser_C
    (AEventRewardDispenser).  Its BeginPlay flow calls SetupDispenser(child) for each one on every
    machine: AEventRewardFrame::RegisterDispenser (0x14175e1d0: appends to the native, non-replicated
    Dispensers array at +0x228 and sets the dispenser's DispenserFrame at +0x248), AddUnique to the
    BP array DispenserActors, the dispenser's Initialize event and an OnDispenserFinished binding.
  * When the event succeeds, AEventRewardFrame::SetDispenseRewards (0x141763060, server only) copies
    the UniqueId of every PlayerArray entry into the replicated EventPlayerIDs (+0x240) and activates
    the first min(EventPlayerIDs, Dispensers) registered dispensers (IsActivated = 1, OnOpenDispenser).
    Clients see IsActivated through OnRep_IsActivated (0x14175b100), which calls OnOpenDispenser.
  * AEventRewardDispenser::PowerUp (0x14175e080, server) hands a dispenser to the first player who
    uses it; there are 4, so a fifth player gets nothing.
  * The use check on the client, AEventRewarderUsableComponent vtable +0x420 (0x141574280), refuses
    a dispenser whose DispenserFrame is null, then asks the frame (0x14173b770): user in
    EventPlayerIDs, dispenser activated and not powered, and user owns no dispenser in the frame's
    local Dispensers array.  So every client must register a dispenser with the frame itself.

This module stages two assets (nothing at <= 4 players):

  1. BP_RewardFrame, ExecuteUbergraph, OnEventTriggered flow, inside its existing HasAuthority
     branch (the event has just started).  Before the statement after Length(ActivePlayerCharacters)
     a block is inserted that, when no extra dispensers were added yet (Length(DispenserActors) < 5),
     spawns one extra BP_RewardDispenser_C per player above 4 (Length(GameState.PlayerArray)),
     unrolled up to min(players - 4, MAX_EXTRA) times with a guard per copy:
         T = SkeletalMesh.GetSocketTransform('CoreInfuser_Base', RTS_World)
         T = MakeTransform(TransformLocation(T, slot offset), TransformRotation(T, slot yaw), (1,1,1))
         A = BeginDeferredActorSpawnFromClass(self, BP_RewardDispenser_C, T, AlwaysSpawn, owner=self)
         F = FinishSpawningActor(A, T)
         if IsValid(F): SetupDispenser(F)          (exactly what the 4 originals get)
     No new locals: the block reuses ubergraph temporaries that are always written right before
     they are read and never live across a latent action (CallFunc_RandomIntegerInRange_ReturnValue,
     CallFunc_Subtract_IntInt_ReturnValue and CallFunc_MakeTransform_ReturnValue are written again
     by the original code that follows or before their next read; BeginDeferred/FinishSpawning
     return values belong to the promotion-key spawn, which writes them before reading them).
     Struct arguments passed by const reference (TransformLocation, TransformRotation,
     BeginDeferredActorSpawnFromClass, FinishSpawningActor) always get a local variable, never a
     nested call, because the VM reads such arguments through MostRecentPropertyAddress.
     The extras are registered after the 4 originals, so SetDispenseRewards activates the originals
     first and an extra only when there are more players.
  2. BP_RewardDispenser, ExecuteUbergraph, OnOpenDispenser flow (runs when a dispenser is
     activated, on the server and through OnRep_IsActivated on clients).  Prepended:
         if (!IsValid(DispenserFrame) && IsValid(Cast<EventRewardFrame>(GetOwner()))) {
             Cast<EventRewardFrame>(GetOwner()).RegisterDispenser(self); Initialize(); }
     Originals (registered at BeginPlay) and extras on the server (registered at spawn) skip it.
     On clients it registers the replicated extras (owner = the replicated frame) so the use check
     passes, and runs Initialize (binds the reward selector), which the frame does for the originals.

Known limits: players who join after the event started get no extra dispenser (first come, first
served as before); the frame's attention light (GetLocalPlayerDispenser iterates the 4 named
components) and the client-side "all dispensers finished" lights ignore extras (cosmetic only);
extras do not follow the frame if it moves after the event started.

usage (stand-alone check, writes to a temp dir): py -I rewardfix.py [players]
"""
import math, os, struct, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.join(HERE, '..', '..', '_tools'))
import upak
from gamepaths import GAME_PAK
import kismet
import scriptpatch as sp
from asm import *
from uasset import Package
from pkgwriter import Writer

FRAME = 'FSD/Content/GameElements/GameEvents/RewardDispenser/BP_RewardFrame'
DISPENSER = 'FSD/Content/GameElements/GameEvents/RewardDispenser/BP_RewardDispenser'
ASSETS = (FRAME, DISPENSER)
VANILLA_DISPENSERS = 4

# Extra dispenser slots around the machine, in spawn order.  Each dispenser is a quarter of the
# machine: its mesh sits at its own origin - 30 cm (the 4 originals are at 30 cm from the
# CoreInfuser_Base socket, yaw 0/90/180/-90, facing out) and spans about -17..+56 cm along its
# facing and +-35 cm across (SK_RewardDispenser_CoreInfuser bounds); a player uses it from the
# front (PlayerTrigger box 0..200 cm in front of its origin).  Extras face out like the originals:
#   ring 1, mesh 170 cm out, 8 slots at 45 +- 15 degrees in each quadrant, clear of the space in
#           front of the originals (first one per quadrant, then the second ones)
#   ring 2, mesh 420 cm out (beyond ring 1's PlayerTrigger boxes), 20 slots every 18 degrees,
#           ordered so any first n are spread around
RING1 = (170.0, [30, 120, 210, 300, 60, 150, 240, 330])
RING2 = (420.0, [18 * k for k in (0, 10, 5, 15, 3, 13, 8, 18, 1, 11, 6, 16, 4, 14, 9, 19, 2, 12, 7, 17)])
SLOTS = [(d, a) for d, angs in (RING1, RING2) for a in angs]
MAX_EXTRA = len(SLOTS)          # 28: up to 32 dispensers; players beyond that compete as in vanilla
ORIGIN_OUT, ORIGIN_UP = 30.0, 20.0    # the originals' RelativeLocation (30, 0, 20) rotated by yaw
SOCKET = 'CoreInfuser_Base'


class LayoutChanged(AssertionError):
    """Caught by build.main, which prints the "game probably updated" message."""


def expect(cond, what):
    if not cond:
        raise LayoutChanged(what + ' -- Deep Rock Galactic has probably been updated and changed '
                            'this asset; the event-reward fix needs updating (or build with --no-reward-fixes).')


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
    hits = [-(i + 1) for i, imp in enumerate(pk.imports) if imp['name'] == name and
            (cls is None or imp['cls'] == cls) and (outer is None or pk.ref(imp['outer']) == outer)]
    expect(len(hits) == 1, '%s: import %s (%s, %s): %d matches' % (os.path.basename(pk.path), name, cls, outer, len(hits)))
    return hits[0]


def disasm(pk, ei):
    r, sc = kismet.disasm(pk, ei)
    expect(sc.mem == r['bc_size'] and sc.b.o == r['script_off'] + r['storage_size']
           and r['parsed_end'] == r['end'], '%s does not decode to its stored size' % pk.exports[ei]['name'])
    return r, sc


def sig(sc, e):
    out = []
    def rec(x, d):
        a = ' '.join(sc.fmt_arg(k, v) for k, v, _ in x.args if k != 'skip')
        out.append(('  ' * d + x.op + (' ' + a if a else '')))
        for k in x.kids: rec(k, d + 1)
    rec(e, 0)
    return out


def expect_stmt(sc, mem, want, where):
    s = [x for x in sc.stmts if x.mem == mem]
    got = sig(sc, s[0]) if s else None
    expect(got == want, '%s @%d changed:\n  expected %s\n  found    %s' % (where, mem, want, got))
    return s[0]


def entry_of(pk, stub, ug):
    """Ubergraph entry point an event stub jumps to."""
    _, sc = disasm(pk, find_func(pk, stub))
    hits = [e.kids[0].args[0][1] for e in sp.walk(sc.stmts)
            if e.op == 'LocalFinalFunction' and e.args[0][1] == ug + 1 and e.kids and e.kids[0].op == 'IntConst']
    expect(len(hits) == 1, '%s no longer calls the ubergraph once' % stub)
    return hits[0]


def prop_operand(pk, sc, name, op=None):
    """Disk bytes of the FFieldPath operand the function already uses for `name`."""
    for e in sp.walk(sc.stmts):
        if op and e.op != op: continue
        for k, v, o in e.args:
            if k == 'prop' and v[0] == [name]:
                n = struct.unpack_from('<i', pk.ue, o)[0]
                return bytes(pk.ue[o:o + 4 + 8 * n + 4])
    raise LayoutChanged('%s: no %s operand for %s' % (os.path.basename(pk.path), op or 'property', name))


def local_types(pk, ei):
    """{name: (property type, struct/class name)} of a function's properties (its locals)."""
    from uasset import Buf
    b = Buf(pk.ue, kismet.struct_export(pk, ei)['props_off'])
    out = {}
    def one():
        t = pk.rd_fname(b); n = pk.rd_fname(b); b.u32()
        b.i32(); b.i32(); b.raw(8); b.raw(2); pk.rd_fname(b); b.u8()
        extra = None
        if t == 'BoolProperty': b.raw(6)
        elif t in ('ObjectProperty', 'WeakObjectProperty', 'LazyObjectProperty', 'SoftObjectProperty',
                   'InterfaceProperty', 'StructProperty', 'ByteProperty', 'DelegateProperty',
                   'MulticastDelegateProperty', 'MulticastInlineDelegateProperty', 'MulticastSparseDelegateProperty'):
            extra = pk.ref(b.i32())
        elif t in ('ClassProperty', 'SoftClassProperty'): b.i32(); b.i32()
        elif t in ('ArrayProperty', 'SetProperty'): one()
        elif t == 'MapProperty': one(); one()
        elif t == 'EnumProperty': b.i32(); one()
        elif t == 'FieldPathProperty': pk.rd_fname(b)
        return n, (t, extra)
    for _ in range(b.i32()):
        n, v = one(); out[n] = v
    return out


def field_path(w, name, owner):
    return struct.pack('<iiii', 1, w.name(name), 0, owner)


# expression helpers (asm token lists) -------------------------------------------------------
def P(b): return raw(b, 8)                               # FFieldPath operand
def N(idx): return raw(struct.pack('<ii', idx, 0), 12)   # FName operand (12 bytes in memory)
def LocalVar(pb): return op(0x00) + P(pb)
def InstVar(pb): return op(0x01) + P(pb)
def LetStruct(pb, value): return op(0x0F) + P(pb) + LocalVar(pb) + value
def LetObj(var, value): return op(0x5F) + var + value
def NameConst(idx): return op(0x21) + N(idx)
def ByteConst(v): return op(0x24) + raw([v])
def VectorConst(v): return op(0x23) + raw(struct.pack('<3f', *v))
def RotationConst(pitch, yaw, roll): return op(0x22) + raw(struct.pack('<3f', pitch, yaw, roll))
def VirtualFunction(name, *params): return op(0x1B) + N(name) + cat(*params) + End()
def LocalVirtualFunction(name, *params): return op(0x45) + N(name) + cat(*params) + End()
def DynamicCast(cls, e): return op(0x2E) + objref(cls) + e
def NoObject(): return op(0x2A)


def slot_transform(d, ang):
    """(relative location, yaw) of an extra dispenser's origin relative to the socket."""
    r = d + ORIGIN_OUT
    a = math.radians(ang)
    return (round(r * math.cos(a), 3), round(r * math.sin(a), 3), ORIGIN_UP), float(ang)


# --- 1. BP_RewardFrame: spawn and register the extra dispensers -------------------------------
FRAME_ANCHORS = {
    3083: ['JumpIfNot', '  LocalVariable CallFunc_HasAuthority_ReturnValue_1'],
    3097: ['LetObj', '  LocalVariable CallFunc_GetFSDGameState_ReturnValue', '  CallMath GetFSDGameState',
           '    Self', '    EndFunctionParms'],
    3118: ['Let CallFunc_Array_Length_ReturnValue', '  LocalVariable CallFunc_Array_Length_ReturnValue',
           '  Context CallFunc_Array_Length_ReturnValue', '    ObjectConst Default__KismetArrayLibrary',
           '    FinalFunction Array_Length', '      Context ActivePlayerCharacters',
           '        LocalVariable CallFunc_GetFSDGameState_ReturnValue', '        InstanceVariable ActivePlayerCharacters',
           '      EndFunctionParms'],
    3199: ['Let CallFunc_Subtract_IntInt_ReturnValue', '  LocalVariable CallFunc_Subtract_IntInt_ReturnValue',
           '  CallMath Subtract_IntInt', '    LocalVariable CallFunc_Array_Length_ReturnValue', '    IntConst 1',
           '    EndFunctionParms'],
}
FRAME_INSERT = 3199


def patch_frame(staging, extract_dir, players):
    n_extra = min(players - VANILLA_DISPENSERS, MAX_EXTRA)
    pk = Package(os.path.join(extract_dir, FRAME + '.uasset'))
    w = Writer(pk)
    ug = find_func(pk, 'ExecuteUbergraph_BP_RewardFrame')
    r, sc = disasm(pk, ug)
    expect(entry_of(pk, 'OnEventTriggered', ug) == 3006, 'OnEventTriggered entry point moved')
    for m, want in FRAME_ANCHORS.items():
        expect_stmt(sc, m, want, 'BP_RewardFrame OnEventTriggered')
    expect([s for s in sc.stmts if s.mem == 3083][0].args[0][1] == 3427, 'HasAuthority branch changed')
    # SetupDispenser still registers the dispenser natively first
    _, ssc = disasm(pk, find_func(pk, 'SetupDispenser'))
    expect(sig(ssc, ssc.stmts[0]) == ['FinalFunction RegisterDispenser', '  LocalVariable dispenser', '  EndFunctionParms'],
           'SetupDispenser no longer starts with RegisterDispenser(dispenser)')
    # the locals the block borrows keep their types
    types = local_types(pk, ug)
    for nm, want in (('CallFunc_RandomIntegerInRange_ReturnValue', ('IntProperty', None)),
                     ('CallFunc_Subtract_IntInt_ReturnValue', ('IntProperty', None)),
                     ('CallFunc_GetFSDGameState_ReturnValue', ('ObjectProperty', 'FSDGameState')),
                     ('CallFunc_MakeTransform_ReturnValue', ('StructProperty', 'Transform')),
                     ('CallFunc_BeginDeferredActorSpawnFromClass_ReturnValue', ('ObjectProperty', 'Actor')),
                     ('CallFunc_FinishSpawningActor_ReturnValue', ('ObjectProperty', 'BP_ReturningPromotionKey_C'))):
        expect(types.get(nm) == want, 'ubergraph local %s is now %s' % (nm, types.get(nm)))
    lv = {nm: prop_operand(pk, sc, nm) for nm in (
        'CallFunc_RandomIntegerInRange_ReturnValue', 'CallFunc_Subtract_IntInt_ReturnValue',
        'CallFunc_GetFSDGameState_ReturnValue', 'CallFunc_MakeTransform_ReturnValue',
        'CallFunc_BeginDeferredActorSpawnFromClass_ReturnValue', 'CallFunc_FinishSpawningActor_ReturnValue')}
    skel = prop_operand(pk, sc, 'SkeletalMesh', 'InstanceVariable')
    _, asc = disasm(pk, find_func(pk, 'AllDispensersFinished'))
    disp_actors = prop_operand(pk, asc, 'DispenserActors', 'InstanceVariable')

    kml = find_import(pk, 'KismetMathLibrary', 'Class')
    imp = dict(
        kal_cdo=find_import(pk, 'Default__KismetArrayLibrary'),
        length=find_import(pk, 'Array_Length', 'Function', 'KismetArrayLibrary'),
        less=find_import(pk, 'Less_IntInt', 'Function', 'KismetMathLibrary'),
        make_xf=find_import(pk, 'MakeTransform', 'Function', 'KismetMathLibrary'),
        begin=find_import(pk, 'BeginDeferredActorSpawnFromClass', 'Function', 'GameplayStatics'),
        finish=find_import(pk, 'FinishSpawningActor', 'Function', 'GameplayStatics'),
        isvalid=find_import(pk, 'IsValid', 'Function', 'KismetSystemLibrary'),
        disp_cls=find_import(pk, 'BP_RewardDispenser_C', 'BlueprintGeneratedClass'),
        xf_loc=w.add_import('/Script/CoreUObject', 'Function', kml, 'TransformLocation'),
        xf_rot=w.add_import('/Script/CoreUObject', 'Function', kml, 'TransformRotation'),
        gsb=w.add_import('/Script/CoreUObject', 'Class', find_import(pk, '/Script/Engine', 'Package'), 'GameStateBase'),
    )
    player_array = field_path(w, 'PlayerArray', imp['gsb'])
    expect(SOCKET in pk.name_idx and 'SetupDispenser' in pk.name_idx, 'socket/function names missing')
    n_socket, n_setup, n_getxf = pk.name_idx[SOCKET], pk.name_idx['SetupDispenser'], w.name('GetSocketTransform')

    cnt, players_n, xf = (lv['CallFunc_RandomIntegerInRange_ReturnValue'], lv['CallFunc_Subtract_IntInt_ReturnValue'],
                          lv['CallFunc_MakeTransform_ReturnValue'])
    spawned, finished = lv['CallFunc_BeginDeferredActorSpawnFromClass_ReturnValue'], lv['CallFunc_FinishSpawningActor_ReturnValue']
    length = lambda dst, arr: LetStruct(dst, Context(ObjectConst(imp['kal_cdo']), P(dst), FinalFunction(imp['length'], arr)))
    block = cat(
        # run once: only while the frame has no more than its own 4 dispensers
        length(cnt, InstVar(disp_actors)),
        JumpIfNot('done', CallMath(imp['less'], LocalVar(cnt), IntConst(VANILLA_DISPENSERS + 1))),
        length(players_n, Context(LocalVar(lv['CallFunc_GetFSDGameState_ReturnValue']), P(player_array), InstVar(player_array))))
    slots = []
    for i in range(n_extra):
        loc, yaw = slot_transform(*SLOTS[i])
        slots.append((loc, yaw))
        block += cat(
            JumpIfNot('done', CallMath(imp['less'], IntConst(VANILLA_DISPENSERS + i), LocalVar(players_n))),
            LetStruct(xf, Context(InstVar(skel), P(xf), VirtualFunction(n_getxf, NameConst(n_socket), ByteConst(0)))),
            LetStruct(xf, CallMath(imp['make_xf'],
                                   CallMath(imp['xf_loc'], LocalVar(xf), VectorConst(loc)),
                                   CallMath(imp['xf_rot'], LocalVar(xf), RotationConst(0.0, yaw, 0.0)),
                                   VectorConst((1.0, 1.0, 1.0)))),
            LetObj(LocalVar(spawned), CallMath(imp['begin'], Self(), ObjectConst(imp['disp_cls']), LocalVar(xf),
                                               ByteConst(1), Self())),
            LetObj(LocalVar(finished), CallMath(imp['finish'], LocalVar(spawned), LocalVar(xf))),
            JumpIfNot('next%d' % i, CallMath(imp['isvalid'], LocalVar(finished))),
            LocalVirtualFunction(n_setup, LocalVar(finished)),
            Label('next%d' % i))
    block += Label('done')
    data, blk_mem, labels = sp.edit_function(pk, ug, insert_at=FRAME_INSERT, block=block)
    w.set_export(ug, data)
    remap_entries(pk, w, ug, FRAME_INSERT, blk_mem)
    copy_ends = [labels['next%d' % i] for i in range(n_extra)]
    w.add_deps(ug, 1, [imp['xf_loc'], imp['xf_rot'], kml, imp['gsb']])
    out = os.path.join(staging, FRAME + '.uasset')
    w.save(out)
    return out, pk, dict(ug=ug, blk_mem=blk_mem, n_extra=n_extra, slots=slots, copy_ends=copy_ends)


# --- 2. BP_RewardDispenser: register with the frame on clients when activated -----------------
DISP_ANCHORS = {
    2517: ['Jump'],
    2522: ['Context null', '  InstanceVariable SkeletalMesh', "  VirtualFunction 'SetComponentTickEnabled'",
           '    True', '    EndFunctionParms'],
}
DISP_INSERT = 2522


def patch_dispenser(staging, extract_dir):
    pk = Package(os.path.join(extract_dir, DISPENSER + '.uasset'))
    w = Writer(pk)
    ug = find_func(pk, 'ExecuteUbergraph_BP_RewardDispenser')
    r, sc = disasm(pk, ug)
    expect(entry_of(pk, 'OnOpenDispenser', ug) == 2522, 'OnOpenDispenser entry point moved')
    expect(entry_of(pk, 'Initialize', ug) == 2517, 'Initialize entry point moved')
    for m, want in DISP_ANCHORS.items():
        expect_stmt(sc, m, want, 'BP_RewardDispenser')
    expect([s for s in sc.stmts if s.mem == 2517][0].args[0][1] == 15, 'Initialize no longer jumps to 15')
    erd = find_import(pk, 'EventRewardDispenser', 'Class')
    expect(prop_operand(pk, sc, 'IsActivated', 'InstanceVariable')[-4:] == struct.pack('<i', erd),
           'native dispenser properties are no longer owned by EventRewardDispenser')
    script_pkg = find_import(pk, '/Script/FSD', 'Package')
    actor = find_import(pk, 'Actor', 'Class', '/Script/Engine')
    frame_cls = w.add_import('/Script/CoreUObject', 'Class', script_pkg, 'EventRewardFrame')
    register = w.add_import('/Script/CoreUObject', 'Function', frame_cls, 'RegisterDispenser')
    get_owner = w.add_import('/Script/CoreUObject', 'Function', actor, 'GetOwner')
    isvalid = find_import(pk, 'IsValid', 'Function', 'KismetSystemLibrary')
    not_b = find_import(pk, 'Not_PreBool', 'Function', 'KismetMathLibrary')
    expect('Initialize' in pk.name_idx, 'Initialize name missing')
    disp_frame = field_path(w, 'DispenserFrame', erd)
    owner_frame = DynamicCast(frame_cls, FinalFunction(get_owner))
    block = cat(
        JumpIfNot('skip', CallMath(not_b, CallMath(isvalid, InstVar(disp_frame)))),
        JumpIfNot('skip', CallMath(isvalid, owner_frame)),
        Context(owner_frame, NULL_PROP, FinalFunction(register, Self())),
        LocalVirtualFunction(pk.name_idx['Initialize']),
        Label('skip'))
    data, blk_mem, _ = sp.edit_function(pk, ug, insert_at=DISP_INSERT, block=block)
    w.set_export(ug, data)
    remap_entries(pk, w, ug, DISP_INSERT, blk_mem)
    w.add_deps(ug, 1, [register, frame_cls, get_owner, actor])
    out = os.path.join(staging, DISPENSER + '.uasset')
    w.save(out)
    return out, pk, dict(ug=ug, blk_mem=blk_mem)


# --- verification / display ---------------------------------------------------------------
def remap_entries(pk, w, ug, insert_at, blk_mem):
    """Shift ubergraph entry points that lie after the insertion (event stubs are separate
    functions).  An entry exactly at insert_at keeps pointing at the new block."""
    changed = []
    for i, e in enumerate(pk.exports):
        if pk.exp_class(e) != 'Function' or i == ug: continue
        _, sc = disasm(pk, i)
        if any(v > insert_at for _, v in sp.entry_fields(pk, sc, ug)):
            data, _, _ = sp.edit_function(pk, i, entry_map=lambda v: v + blk_mem if v > insert_at else v,
                                          ubergraph_index=ug)
            w.set_export(i, data)
            changed.append(i)
    return changed


def dump_range(pk, ei, lo, hi, title):
    r, sc = disasm(pk, ei)
    print('  %s: %s mem=%d disk=%d' % (title, pk.exports[ei]['name'], r['bc_size'], r['storage_size']))
    for s in sc.stmts:
        if lo <= s.mem < hi:
            def rec(x, d):
                print('  %6d %s%s %s' % (x.mem, '  ' * d, x.op, ' '.join(sc.fmt_arg(k, v) for k, v, _ in x.args)))
                for k in x.kids: rec(k, d + 1)
            rec(s, 0)


def stage(staging_dir, extract_dir, players, verbose=True):
    """Extract, patch and verify the two reward assets into staging_dir; returns the staged
    .uasset paths (none at <= 4 players)."""
    if players <= VANILLA_DISPENSERS:
        print('event rewards: %d players fit the 4 vanilla dispensers; nothing staged' % players)
        return []
    extract(extract_dir, ASSETS)
    outs = []
    for name, fn, args in (('frame', patch_frame, (players,)), ('dispenser', patch_dispenser, ())):
        out, old_pk, e = fn(staging_dir, extract_dir, *args)
        new = Package(out)
        ins = FRAME_INSERT if name == 'frame' else DISP_INSERT
        for i, ex in enumerate(new.exports):     # no event-graph fast calls (their offsets would move)
            if new.exp_class(ex) == 'Function':
                expect(kismet.struct_export(new, i)['eg_func'] == 0, '%s uses an event-graph fast call' % ex['name'])
        _, osc = disasm(old_pk, e['ug'])
        expect(ins not in [v for _, v in sp.abs_fields(osc)], '%s: a jump lands on the insertion point' % name)
        sp.check_insertion(old_pk, e['ug'], new, e['ug'], ins, e['blk_mem'])
        # every event stub enters at the same statement as before: entries after the insertion
        # point moved with their statements, an entry at it (OnOpenDispenser) now runs the block
        shift = lambda v: v + e['blk_mem'] if v > ins else v
        for i, ex in enumerate(old_pk.exports):
            if old_pk.exp_class(ex) != 'Function' or i == e['ug']: continue
            _, s_old = disasm(old_pk, i); _, s_new = disasm(new, i)
            a = [shift(v) for _, v in sp.entry_fields(old_pk, s_old, e['ug'])]
            b = [v for _, v in sp.entry_fields(new, s_new, e['ug'])]
            expect(a == b, 'entry points of %s not remapped: %s %s' % (ex['name'], a, b))
            if a:     # stubs: identical apart from the entry IntConst
                expect([sp.statement_signature(s_old, x, True) for x in s_old.stmts] ==
                       [sp.statement_signature(s_new, x, True) for x in s_new.stmts], '%s changed' % ex['name'])
                if a != [v for _, v in sp.entry_fields(old_pk, s_old, e['ug'])]:
                    e.setdefault('stubs', []).append((ex['name'], [v for _, v in sp.entry_fields(old_pk, s_old, e['ug'])], b))
            else:
                expect(bytes(old_pk.ue[old_pk.exports[i]['off'] - old_pk.h['total']:][:old_pk.exports[i]['size']]) ==
                       bytes(new.ue[new.exports[i]['off'] - new.h['total']:][:new.exports[i]['size']]), '%s changed' % ex['name'])
        outs.append((name, out, old_pk, new, e, ins))
    for name, out, old_pk, new, e, ins in outs:
        if name == 'frame':
            print('event rewards: up to %d extra dispensers (players - 4, at most %d), spawned on the server '
                  'when the event starts' % (e['n_extra'], MAX_EXTRA))
            for i, (loc, yaw) in enumerate(e['slots']):
                print('    extra %2d: socket-relative (%.1f, %.1f, %.1f) yaw %.0f' % ((i + 1,) + loc + (yaw,)))
        for stub, a, b in e.get('stubs', []):
            print('  %s stub %s: ubergraph entry %s -> %s' % (name, stub, a, b))
        if verbose:
            dump_range(old_pk, e['ug'], ins, ins + 1, '%s before (statement at %d)' % (name, ins))
            end = ins + e['blk_mem']
            first = e.get('copy_ends', [end])[0]
            dump_range(new, e['ug'], ins, first, '%s after (+%d bytes)' % (name, e['blk_mem']))
            if first != end:
                print('  ... %d more copies of the spawn step (next slot each), then:' % (len(e['copy_ends']) - 1))
            dump_range(new, e['ug'], end, end + 1, '%s moved statement' % name)
    return [o[1] for o in outs]


if __name__ == '__main__':
    import tempfile
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 8
    tmp = tempfile.mkdtemp(prefix='rewardfix_')
    import build
    for p in stage(os.path.join(tmp, 'staging'), os.path.join(tmp, 'extract'), n):
        pk, nf = build.verify_asset(p)
        print('verified', os.path.relpath(p, tmp), 'exports', len(pk.exports), 'functions', nf)
    print('players', n, 'OK; output in', tmp)
