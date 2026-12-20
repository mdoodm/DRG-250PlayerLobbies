"""Spawn / extraction fixes for lobbies above vanilla size (called from build.py stage_all()).

What the game does with more players than it was built for (from the cooked Blueprints and the
native code in FSD-Win64-Shipping.exe; see the research notes in the commit message):

  * Spawning: AFSDGameMode::GetPlayerStart(Controller) gives each controller the first
    AFSDPlayerStart whose UsedBy is empty.  When every start is taken it returns a RANDOM
    APlayerStart from the level (never null), so extra players spawn on top of an occupied start.
    BP_PlayerCharacter spawns with AdjustIfPossibleButAlwaysSpawn, so the spawn never fails.
    In the landing pod, BP_DropPod_Landing.FindSpawnPoint falls back to Spawn1 for anyone who
    doesn't own one of the 4 starts, so players 5+ ride down snapped onto Spawn1.  Nothing to fix
    here for correctness (everyone spawns); see README notes.

  * Extraction: BP_DropPod_Escape_Base.LockCharactersInPod (run when the pod lifts off) marks
    every PlayerCharacter overlapping InSidePodArea as escaped.  Players outside the box are left
    behind.  The native "all dwarves inside" check (ADropPod tick, DwarfCheckerBox =
    AllDwarves_LiftOff_Ready) only makes the pod leave early; the return timer still launches it.
    InSidePodArea is about 5.2 x 3.1 m of floor; dwarves block each other (PlayerCharacter
    collision profile blocks Pawn, capsule radius 35 cm), so only so many fit.

This module widens, in the escape pods only, InSidePodArea and AllDwarves_LiftOff_Ready in X/Y
by sqrt(players / POD_CAPACITY), so the floor area that counts as "inside" grows with the lobby:
  * AllDwarves_LiftOff_Ready is a component of BP_DropPod_Escape_Base: its RelativeScale3D is
    edited in place (data only).
  * InSidePodArea is inherited from BP_DropPod_Base (also used by the landing and rig pods), so
    BP_DropPod_Escape_Base.UserConstructionScript gets one prepended statement
        InSidePodArea.SetRelativeScale3D(<scaled vector>)
    which only runs for escape pods (no escape-pod subclass has its own construction script).
At players <= POD_CAPACITY nothing is staged and the vanilla assets are used.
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

DROPPOD_BASE = 'FSD/Content/LevelElements/Droppod/BP_DropPod_Base'
ESCAPE_BASE = 'FSD/Content/LevelElements/Droppod/BP_DropPod_Escape_Base'

# Dwarves that fit in the vanilla InSidePodArea (estimate: ~16 m2 box floor, partly walls, seats
# and the drill; 70 cm capsules that block each other).  Above this the escape boxes grow.
POD_CAPACITY = 12

# vanilla template values the patch expects (the build fails if the game changed them)
VANILLA_INSIDE_SCALE = (8.185452461242676, 4.911271095275879, 6.103516101837158)
VANILLA_LIFTOFF_SCALE = (6.323066234588623, 2.357410430908203, 4.8828125)


class LayoutChanged(Exception):
    pass


def expect(cond, what):
    if not cond:
        raise LayoutChanged(what)


def scale_factor(players):
    return math.sqrt(players / POD_CAPACITY) if players > POD_CAPACITY else 1.0


def extract(extract_dir, paths):
    pak = upak.Pak(GAME_PAK)
    for p in paths:
        for ext in ('.uasset', '.uexp'):
            dst = os.path.join(extract_dir, p + ext)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            open(dst, 'wb').write(pak.read(p + ext))


def find_export(pk, name, cls=None):
    hits = [i for i, e in enumerate(pk.exports) if e['name'] == name and (cls is None or pk.exp_class(e) == cls)]
    expect(len(hits) == 1, 'export %s (%s): %d matches' % (name, cls, len(hits)))
    return hits[0]


def find_import(pk, name, cls=None, outer=None):
    hits = [-(i + 1) for i, imp in enumerate(pk.imports) if imp['name'] == name and
            (cls is None or imp['cls'] == cls) and (outer is None or pk.ref(imp['outer']) == outer)]
    expect(len(hits) == 1, 'import %s (%s, %s): %d matches' % (name, cls, outer, len(hits)))
    return hits[0]


def scale_prop(pk, ei):
    """(x, y, z) FloatProperty records of RelativeScale3D on export ei."""
    ps = {nm: p for nm, p in pk.walk(pk.props(ei))}
    axes = [ps.get('RelativeScale3D.' + a) for a in 'xyz']
    expect(all(p is not None and p.type == 'FloatProperty' and p.size == 4 for p in axes),
           '%s has no RelativeScale3D' % pk.exports[ei]['name'])
    return axes


def close(a, b):
    return all(abs(x - y) < 1e-4 for x, y in zip(a, b))


def inside_area_path(pk):
    """The FFieldPath operand (disk bytes) LockCharactersInPod uses for InstanceVariable InSidePodArea."""
    ei = find_export(pk, 'LockCharactersInPod', 'Function')
    r, sc = kismet.disasm(pk, ei)
    for e in sp.walk(sc.stmts):
        if e.op == 'InstanceVariable' and e.args[0][1][0] == ['InSidePodArea']:
            o = e.args[0][2]
            n = struct.unpack_from('<i', pk.ue, o)[0]
            return bytes(pk.ue[o:o + 4 + 8 * n + 4])
    raise LayoutChanged('LockCharactersInPod no longer reads InSidePodArea; the escape check changed')


def patch_escape(staging, extract_dir, players):
    f = scale_factor(players)
    base = Package(os.path.join(extract_dir, DROPPOD_BASE + '.uasset'))
    ins_tmpl = find_export(base, 'InSidePodArea_GEN_VARIABLE', 'BoxComponent')
    ins_old = tuple(p.value for p in scale_prop(base, ins_tmpl))
    expect(close(ins_old, VANILLA_INSIDE_SCALE), 'BP_DropPod_Base InSidePodArea scale changed: %s' % (ins_old,))
    ins_new = (ins_old[0] * f, ins_old[1] * f, ins_old[2])

    pk = Package(os.path.join(extract_dir, ESCAPE_BASE + '.uasset'))
    # 1. AllDwarves_LiftOff_Ready template: in-place float edit
    lo_tmpl = find_export(pk, 'AllDwarves_LiftOff_Ready_GEN_VARIABLE', 'BoxComponent')
    lo_axes = scale_prop(pk, lo_tmpl)
    lo_old = tuple(p.value for p in lo_axes)
    expect(close(lo_old, VANILLA_LIFTOFF_SCALE), 'AllDwarves_LiftOff_Ready scale changed: %s' % (lo_old,))
    lo_new = (lo_old[0] * f, lo_old[1] * f, lo_old[2])
    for p, v in zip(lo_axes, lo_new):
        pk.set_float(p, v)

    # 2. UserConstructionScript: prepend InSidePodArea.SetRelativeScale3D(ins_new)
    w = Writer(pk)
    ucs = find_export(pk, 'UserConstructionScript', 'Function')
    r = kismet.struct_export(pk, ucs)
    expect(r['eg_func'] == 0, 'UserConstructionScript uses the event-graph fast call')
    _, sc = kismet.disasm(pk, ucs)
    expect(sc.stmts[0].op == 'LetObj' and sc.stmts[-2].op == 'Return',
           'BP_DropPod_Escape_Base.UserConstructionScript changed shape')
    scene = find_import(pk, 'SceneComponent', 'Class')
    set_scale = w.add_import('/Script/CoreUObject', 'Function', scene, 'SetRelativeScale3D')
    ivar = op(0x01) + raw(inside_area_path(pk), 8)
    vec = op(0x23) + raw(struct.pack('<3f', *ins_new))
    block = Context(ivar, NULL_PROP, FinalFunction(set_scale, vec))
    data, blk_mem, _ = sp.edit_function(pk, ucs, insert_at=0, block=block)
    w.set_export(ucs, data)
    w.add_deps(ucs, 1, [set_scale, scene])
    out = os.path.join(staging, ESCAPE_BASE + '.uasset')
    w.save(out)
    edits = {'f': f, 'ucs': ucs, 'blk_mem': blk_mem, 'lo_tmpl': lo_tmpl,
             'lo': (lo_old, lo_new), 'inside': (ins_old, ins_new)}
    return out, pk, edits


def verify_escape(old_pk, out, e):
    new = Package(out)
    sc_new = sp.check_insertion(old_pk, e['ucs'], new, e['ucs'], 0, e['blk_mem'])
    st = sc_new.stmts[0]
    expect(st.op == 'Context' and st.kids[0].op == 'InstanceVariable' and st.kids[1].op == 'FinalFunction'
           and new.ref(st.kids[1].args[0][1]) == 'SetRelativeScale3D', 'inserted statement decodes wrong')
    vec = st.kids[1].kids[0]
    expect(vec.op == 'VectorConst' and close(vec.args[0][1], e['inside'][1]), 'inserted vector wrong')
    got = tuple(p.value for p in scale_prop(new, e['lo_tmpl']))
    expect(close(got, e['lo'][1]), 'AllDwarves_LiftOff_Ready read-back %s' % (got,))
    # everything else in the asset's tagged properties is unchanged
    old_props = {(i, nm): p.value for i, nm, p in Package(os.path.join(EXTRACT_DIR, ESCAPE_BASE + '.uasset')).all_props()}
    new_props = {(i, nm): p.value for i, nm, p in new.all_props()}
    expect(old_props.keys() == new_props.keys(), 'property set changed')
    diff = sorted(k for k in old_props if old_props[k] != new_props[k])
    want = sorted((e['lo_tmpl'], 'RelativeScale3D' + s) for s in ('', '.x', '.y'))
    expect(diff == want, 'unexpected property changes: %s' % diff)
    return sc_new


EXTRACT_DIR = None


def stage(staging_dir, extract_dir, players):
    """Extract, patch and verify the spawn/extraction assets into `staging_dir` (owned and cleaned by
    the caller).  Returns the staged .uasset paths (none when players <= POD_CAPACITY)."""
    global EXTRACT_DIR
    EXTRACT_DIR = extract_dir
    if players <= POD_CAPACITY:
        print('spawn fixes: %d players fit the vanilla escape pod (<= %d); nothing staged' % (players, POD_CAPACITY))
        return []
    extract(extract_dir, [DROPPOD_BASE, ESCAPE_BASE])
    out, old_pk, e = patch_escape(staging_dir, extract_dir, players)
    sc = verify_escape(old_pk, out, e)
    fmt = lambda v: '(%.3f, %.3f, %.3f)' % v
    print('spawn fixes: escape pod boxes x/y scaled by sqrt(%d/%d) = %.3f' % (players, POD_CAPACITY, e['f']))
    print('  AllDwarves_LiftOff_Ready.RelativeScale3D %s -> %s' % (fmt(e['lo'][0]), fmt(e['lo'][1])))
    print('  InSidePodArea scale (via UserConstructionScript) %s -> %s' % (fmt(e['inside'][0]), fmt(e['inside'][1])))
    print('  extents (cm, box 32 x scale): InSidePodArea %s -> %s' % (
        fmt(tuple(32 * v for v in e['inside'][0])), fmt(tuple(32 * v for v in e['inside'][1]))))
    print('  UserConstructionScript +%d bytes; new statement:' % e['blk_mem'])
    new = Package(out)
    r, sc2 = kismet.disasm(new, e['ucs'])
    print('  UserConstructionScript mem=%d disk=%d' % (r['bc_size'], r['storage_size']))
    sc2.stmts = sc2.stmts[:1]
    sc2.dump()
    return [out]
