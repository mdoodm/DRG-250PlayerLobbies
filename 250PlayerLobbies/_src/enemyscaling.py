"""Enemy scaling for 5..P players (formerly the standalone EnemyScaling8 mod), bundled into 250PlayerLobbies.

build.py calls stage(); this module writes nothing outside the staging dir except VALUES.md.

Native UDifficultyManager getters read every per-player-count difficulty array as
Data[min(PlayerCount, 4) - 1], so 5+ players get the 4-player values.  With P = the build's lobby
size (5..250), this mod:

  1. extends each such array in the DFC_* difficulty assets to P+1 entries:
       [0..3] vanilla 1-4 players, [4..P-1] values for 5..P players, [P] copy of the vanilla 4p value
  2. patches the mission game mode BP_GameMode so that, on the host, whenever the player count
     is (re)evaluated it does   Arr[3] = Arr[ N > 4 ? min(N,P)-1 : P ]   for every extended array
     of the active difficulty (N = GameMode.PlayerControllers.Num(), the count the native code uses).
     The native code only reads Arr[0..3], so the longer arrays are otherwise harmless.
     Optionally MaxActiveEnemies / MaxActiveSwarmers are scaled by EnemyCountModifier[3] / [P],
     limited to --max-active-cap.
     Hooks: ReceiveBeginPlay, WaitForGeneration (0.1 s timer while loading),
     GetDefaultPawnClassForController (every player spawn, incl. late joiners), the point where the
     OnPlayerLeave handler resumes after its 2 s delay, and RecieveEndLevel (restores vanilla).

Values (extend()):
  5..8 players (up to the knee): exactly the 8-player build's values: grown from the 3p->4p step
      (linear) or ratio, times --step-scale, then limited to v4 * N / 4 (proportional cap, unless
      --no-proportional-cap).
  beyond the knee (default 8): v_knee * f(N / knee), f = sqrt (default), 1 + ln(x)/2 (log), or the
      5-8p formula continued (linear); then min(v4 * N / 4) (proportional cap), then the hard ceiling
      v4 * --count-max-mult (enemy count) or v4 * --resist-max-mult (everything else); never below v4
      and never below the value for N-1.  Arrays that did not grow up to the knee stay flat.
  Enemy damage stays at the 4p value unless --scale-damage.

options (see build.py): --mode linear|ratio|flat, --step-scale 1.0,
                        --arrays count,resist,small,xl,damage, --no-caps,
                        --no-proportional-cap, --scale-damage, --count-curve sqrt|log|linear,
                        --knee 8, --count-max-mult 4.0, --resist-max-mult 2.5, --max-active-cap 180[,S]
"""
import math, os, re, struct, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.join(HERE, '..', '..', '_tools'))
import upak
from gamepaths import GAME_PAK, EXE
import kismet
import scriptpatch as sp
from asm import *
from uasset import Package
from pkgwriter import Writer

# set by stage(); the patch functions below read and write through these
EXTRACT = os.path.join(HERE, 'extract')
STAGING = os.path.join(HERE, 'staging')
MODDIR = os.path.dirname(HERE)
EXACT_PLAYERS = 8     # values for 5..8 players are exactly those of the 8-player build
CURVES = ('sqrt', 'log', 'linear')

GAMEMODE = 'FSD/Content/Game/BP_GameMode'
DFC = ['DFC_Haz_01_LowRisk', 'DFC_Haz_02_Challenging', 'DFC_Haz_03_Dangerous', 'DFC_Haz_04_Extreme',
       'DFC_Haz_05_Lethal', 'DFC_DeepDive_Haz_03_5_Dangerous', 'DFC_DeepDive_Haz_04_5_Extreme',
       'DFC_DeepDive_Haz_05_5_Lethal', 'DFC_Tutorial', 'DFC_Trailer']
DFC_DIR = 'FSD/Content/GameElements/Difficulty/'
GROUPS = {
    'count': ['EnemyCountModifier'],
    'resist': ['EnemyDamageResistance'],
    'small': ['SmallEnemyDamageResistance'],
    'xl': ['ExtraLargeEnemyDamageResistance', 'ExtraLargeEnemyDamageResistanceB',
           'ExtraLargeEnemyDamageResistanceC', 'ExtraLargeEnemyDamageResistanceD'],
    'damage': ['EnemyDamageModifier'],
}
ALL_ARRAYS = [a for g in ('count', 'resist', 'small', 'xl', 'damage') for a in GROUPS[g]]
# arrays get P + 1 slots: [0..3] vanilla, [4..P-1] 5..P players, [P] vanilla 4p backup

# reflected native properties the bytecode references: name -> (owner class, gen type, offset)
NATIVE_PROPS = {
    'EnemyCountModifier': ('DifficultySetting', 22, 0x130), 'EnemyDamageModifier': ('DifficultySetting', 22, 0x118),
    'EnemyDamageResistance': ('DifficultySetting', 22, 0xF8), 'SmallEnemyDamageResistance': ('DifficultySetting', 22, 0x108),
    'ExtraLargeEnemyDamageResistance': ('DifficultySetting', 22, 0xB8),
    'ExtraLargeEnemyDamageResistanceB': ('DifficultySetting', 22, 0xC8),
    'ExtraLargeEnemyDamageResistanceC': ('DifficultySetting', 22, 0xD8),
    'ExtraLargeEnemyDamageResistanceD': ('DifficultySetting', 22, 0xE8),
    'PlayerControllers': ('FSDGameMode', 22, 0x398), 'EnemySpawnManager': ('FSDGameMode', 18, 0x368),
    'MaxActiveEnemies': ('EnemySpawnManager', 3, 0x190), 'MaxActiveSwarmers': ('EnemySpawnManager', 3, 0x194),
}


# --- values -------------------------------------------------------------------------------
def extend(v, mode, step_scale, prop_cap=True, flat=False, players=EXACT_PLAYERS, curve='sqrt',
           knee=EXACT_PLAYERS, max_mult=None):
    """[1p..4p] vanilla -> [1p..Pp, backup of 4p] (P = players).

    Up to min(knee, 8) players: the 8-player build's values. flat: 5+p = 4p. prop_cap: no value goes
    above v4 * N / 4 (the value growing in proportion to the player count), unless v4 <= 0.
    Beyond: v_knee * f(N / knee) (curve), proportional cap, then at most v4 * max_mult, never below v4
    nor below the previous player count's value. An array that did not grow up to the knee stays flat.
    """
    v1, v2, v3, v4 = v

    def stepped(n):       # the 8-player build's formula
        k = n - 4
        if flat or mode == 'flat':
            x = v4
        elif mode == 'ratio':
            r = max(v4 / v3, 1.0) if v3 > 0 else 1.0
            x = v4 * (r ** (k * step_scale))
        else:
            x = v4 + k * max(v4 - v3, 0.0) * step_scale
        x = round(x, 4)
        if prop_cap and v4 > 0:
            x = min(x, v4 * n / 4)
        return x

    exact = min(knee, EXACT_PLAYERS)
    out, prev, vk = [], v4, v4
    for n in range(5, players + 1):
        if n <= knee or curve == 'linear':
            x = stepped(n)
        elif flat or mode == 'flat' or vk <= v4 + 1e-6:     # did not grow (v4 is a float32)
            x = v4
        elif curve == 'sqrt':
            x = vk * math.sqrt(n / knee)
        elif curve == 'log':
            x = vk * (1 + math.log(n / knee) / 2)
        else:
            raise ValueError('unknown curve %r' % curve)
        if n > exact:
            x = round(x, 4)
            if prop_cap and v4 > 0:
                x = min(x, v4 * n / 4)
            if max_mult is not None and v4 > 0:
                x = min(x, round(v4 * max_mult, 4))
            x = max(x, v4, prev)
        if n == knee:
            vk = x
        out.append(x)
        prev = x
    return [v1, v2, v3, v4] + out + [v4]


def f32(x):
    return struct.unpack('<f', struct.pack('<f', x))[0]


def cap_value(base, count, n, ceiling):
    """MaxActive* for n players the way the inserted bytecode computes it (float32, Round = floor(x+.5)):
    round(base * max(count[min(n,P)] / count[backup], 1)), at most `ceiling`; base for n <= 4.
    count is an extended EnemyCountModifier array (P + 1 entries, 1-based player counts)."""
    if n <= 4:
        return base
    p = len(count) - 1
    r = f32(max(f32(f32(count[min(n, p) - 1]) / f32(count[p])), 1.0))
    return min(int(math.floor(f32(base * r) + 0.5)), ceiling)


# --- helpers -------------------------------------------------------------------------------
def extract(paths):
    pak = upak.Pak(GAME_PAK)
    for p in paths:
        for ext in ('.uasset', '.uexp'):
            dst = os.path.join(EXTRACT, p + ext)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            open(dst, 'wb').write(pak.read(p + ext))


def find_export(pk, name, cls=None):
    hits = [i for i, e in enumerate(pk.exports) if e['name'] == name and (cls is None or pk.exp_class(e) == cls)]
    assert len(hits) == 1, (name, hits)
    return hits[0]


def find_import(pk, name, cls=None, outer=None):
    hits = [-(i + 1) for i, imp in enumerate(pk.imports) if imp['name'] == name and
            (cls is None or imp['cls'] == cls) and (outer is None or pk.ref(imp['outer']) == outer)]
    assert len(hits) == 1, (name, cls, outer, hits)
    return hits[0]


def float_arrays(pk, ei=0):
    return {p.name: p for p in pk.props(ei) if p.type == 'ArrayProperty' and p.sub == 'FloatProperty'}


# --- step 1: difficulty assets -------------------------------------------------------------
def patch_dfc(name, arrays, mode, step_scale, prop_cap=True, scale_damage=False, players=EXACT_PLAYERS,
              curve='sqrt', knee=EXACT_PLAYERS, count_max_mult=4.0, resist_max_mult=2.5):
    path = os.path.join(EXTRACT, DFC_DIR + name + '.uasset')
    pk = Package(path)
    have = float_arrays(pk)
    data = bytearray(pk.ue[pk.exports[0]['off'] - pk.h['total']:][:pk.exports[0]['size']])
    base = pk.exports[0]['off'] - pk.h['total']
    table = {}
    edits = []
    for a in arrays:
        p = have.get(a)
        if p is None or len(p.kids) != 4: continue
        vals = extend([k.value for k in p.kids], mode, step_scale, prop_cap=prop_cap,
                      flat=(a == 'EnemyDamageModifier' and not scale_damage), players=players, curve=curve,
                      knee=knee, max_mult=count_max_mult if a == 'EnemyCountModifier' else resist_max_mult)
        assert len(vals) == players + 1
        table[a] = vals
        new_val = struct.pack('<i', len(vals)) + struct.pack('<%df' % len(vals), *vals)
        edits.append((p.tag_off - base, p.off - base, p.size, new_val))
    if not edits: return None, {}
    for tag, off, size, new_val in sorted(edits, reverse=True):
        assert struct.unpack_from('<i', data, tag + 16)[0] == size
        struct.pack_into('<i', data, tag + 16, len(new_val))
        data[off:off + size] = new_val
    w = Writer(pk)
    w.set_export(0, data)
    out = os.path.join(STAGING, DFC_DIR + name + '.uasset')
    w.save(out)
    return out, table


# --- step 2: mission game mode -------------------------------------------------------------
class GM:
    def __init__(s, pk, w, players):
        s.pk, s.w = pk, w
        s.maxp = players          # highest scaled player count = index of the vanilla 4p backup slot
        fsd = find_import(pk, '/Script/FSD', 'Package')
        s.fsdgm = find_import(pk, 'FSDGameMode', 'Class')
        s.esm = find_import(pk, 'EnemySpawnManager', 'Class')
        s.dman = w.add_import('/Script/CoreUObject', 'Class', fsd, 'DifficultyManager')
        s.dset = w.add_import('/Script/CoreUObject', 'Class', fsd, 'DifficultySetting')
        kal = find_import(pk, 'KismetArrayLibrary', 'Class')
        kml = find_import(pk, 'KismetMathLibrary', 'Class')
        s.kal_cdo = find_import(pk, 'Default__KismetArrayLibrary')
        F = lambda outer, n: w.add_import('/Script/CoreUObject', 'Function', outer, n)
        s.get_dm = F(s.fsdgm, 'GetDifficultyManager')
        s.get_cd = F(s.dman, 'GetCurrentDifficulty')
        s.arr_len = F(kal, 'Array_Length')
        s.greater = F(kml, 'Greater_IntInt'); s.select = F(kml, 'SelectInt'); s.min = F(kml, 'Min')
        s.sub = F(kml, 'Subtract_IntInt'); s.fmax = F(kml, 'FMax'); s.div = F(kml, 'Divide_FloatFloat')
        s.mul = F(kml, 'Multiply_IntFloat'); s.round = F(kml, 'Round')
        s.neq = F(kml, 'NotEqual_FloatFloat'); s.bor = F(kml, 'BooleanOR')
        s.deps = [s.get_dm, s.get_cd, s.arr_len, s.greater, s.select, s.min, s.sub, s.fmax, s.div, s.mul,
                  s.round, s.neq, s.bor, s.dman, s.dset, s.fsdgm, s.esm, kal, kml, s.kal_cdo]

    def P(s, names, owner):
        return propref([s.w.name(n) for n in names], owner)

    def D(s):          # Self.GetDifficultyManager().GetCurrentDifficulty()
        return Context(FinalFunction(s.get_dm), NULL_PROP, FinalFunction(s.get_cd))

    def A(s, arr):     # <difficulty>.Arr  (l-value)
        return Context(s.D(), s.P([arr], s.dset), InstanceVariable(s.P([arr], s.dset)))

    def LEN(s, arr_expr):
        return Context(ObjectConst(s.kal_cdo), NULL_PROP, FinalFunction(s.arr_len, arr_expr))

    def N(s):          # Self.PlayerControllers.Num()
        return s.LEN(InstanceVariable(s.P(['PlayerControllers'], s.fsdgm)))

    def IDX(s):        # N > 4 ? min(N, P) - 1 : P
        return CallMath(s.select, CallMath(s.sub, CallMath(s.min, s.N(), IntConst(s.maxp)), IntConst(1)),
                        IntConst(s.maxp), CallMath(s.greater, s.N(), IntConst(4)))

    def block(s, tag, arrays, restore=False, caps=None):
        t = []
        if caps and not restore:
            # Concurrent-enemy caps. Runs before the array copies below, so EnemyCountModifier[3] still
            # holds the value from the previous hook. Writes only when N > 4, or when the previous
            # hook had scaled (slot 4 != vanilla backup) and the caps must go back to base. With 1-4
            # players and nothing scaled, the caps (and any runtime change to them) are left alone.
            #   cap = min(round(base * max(ECM[IDX] / ECM[P], 1)), ceiling)
            lbl = '%s_caps' % tag
            ecm = 'EnemyCountModifier'
            t += JumpIfNot(lbl, CallMath(s.greater, s.LEN(s.A(ecm)), IntConst(s.maxp)))
            t += JumpIfNot(lbl, CallMath(s.bor, CallMath(s.greater, s.N(), IntConst(4)),
                                         CallMath(s.neq, ArrayGetByRef(s.A(ecm), IntConst(3)),
                                                  ArrayGetByRef(s.A(ecm), IntConst(s.maxp)))))
            ratio = CallMath(s.fmax, CallMath(s.div, ArrayGetByRef(s.A(ecm), s.IDX()),
                                              ArrayGetByRef(s.A(ecm), IntConst(s.maxp))), FloatConst(1.0))
            for name, base, ceiling in caps:
                var = Context(InstanceVariable(s.P(['EnemySpawnManager'], s.fsdgm)), s.P([name], s.esm),
                              InstanceVariable(s.P([name], s.esm)))
                t += Let(s.P([name], s.esm), var,
                         CallMath(s.min, CallMath(s.round, CallMath(s.mul, IntConst(base), ratio)),
                                  IntConst(ceiling)))
            t += Label(lbl)
        for i, a in enumerate(arrays):
            lbl = '%s_%d' % (tag, i)
            t += JumpIfNot(lbl, CallMath(s.greater, s.LEN(s.A(a)), IntConst(s.maxp)))
            t += Let(s.P([a, a], s.dset), ArrayGetByRef(s.A(a), IntConst(3)),
                     ArrayGetByRef(s.A(a), IntConst(s.maxp) if restore else s.IDX()))
            t += Label(lbl)
        return t


def leave_resume_point(pk, ug, sc_ug):
    """Ubergraph offset where the OnPlayerLeave handler resumes after its RetriggerableDelay."""
    ei = find_export(pk, 'OnPlayerLeave', 'Function')
    _, sc = kismet.disasm(pk, ei)
    why = ('BP_GameMode.OnPlayerLeave no longer looks as expected (%s); '
           'the game probably updated, so the player-leave hook point is unknown')
    entry = [v for o, v in sp.entry_fields(pk, sc, ug)]
    assert len(entry) == 1, why % ('%d ubergraph entries' % len(entry))
    st = {s.mem: s for s in sc_ug.stmts}.get(entry[0])
    assert st is not None and st.op == 'CallMath' and pk.ref(st.args[0][1]) == 'RetriggerableDelay',         why % 'no RetriggerableDelay at its entry'
    lai = [k for k in st.kids if k.op == 'StructConst']
    assert lai and pk.ref(lai[0].args[0][1]) == 'LatentActionInfo', why % 'no LatentActionInfo'
    link = lai[0].kids[0]
    assert link.op == 'SkipOffsetConst', why % 'no resume offset'
    return link.args[0][1]


def patch_gamemode(arrays, caps_on, players, max_active_cap=(180, 180)):
    path = os.path.join(EXTRACT, GAMEMODE + '.uasset')
    pk = Package(path)
    w = Writer(pk)
    g = GM(pk, w, players)
    ug = find_export(pk, 'ExecuteUbergraph_BP_GameMode', 'Function')
    _, sc_ug = kismet.disasm(pk, ug)
    resume = leave_resume_point(pk, ug, sc_ug)

    caps = []
    if caps_on:
        esm_tmpl = find_export(pk, 'EnemySpawnManager', 'EnemySpawnManager')
        ceil = dict(zip(('MaxActiveEnemies', 'MaxActiveSwarmers'), max_active_cap))
        for p in pk.props(esm_tmpl):
            if p.name in ceil and p.type == 'IntProperty':
                if ceil[p.name] < p.value:
                    raise ValueError('--max-active-cap: the %s ceiling %d is below its vanilla value %d'
                                     % (p.name, ceil[p.name], p.value))
                caps.append((p.name, p.value, ceil[p.name]))

    edits = {}
    # H4: ubergraph, where OnPlayerLeave resumes (2 s after a player left)
    blk = g.block('leave', arrays, caps=caps)
    data, ug_mem, _ = sp.edit_function(pk, ug, insert_at=resume, block=blk)
    edits[ug] = ('ExecuteUbergraph_BP_GameMode', resume, ug_mem, None)
    w.set_export(ug, data)
    shift = lambda v: v + ug_mem if v > resume else v

    hooks = {'ReceiveBeginPlay': ('begin', False), 'WaitForGeneration': ('gen', False),
             'RecieveEndLevel': ('end', True)}
    for i, e in enumerate(pk.exports):
        if pk.exp_class(e) != 'Function' or i == ug: continue
        _, sc = kismet.disasm(pk, i)
        has_entry = bool(sp.entry_fields(pk, sc, ug))
        if e['name'] in hooks:
            tag, restore = hooks[e['name']]
            blk = g.block(tag, arrays, restore=restore, caps=None if restore else caps)
            data, m, _ = sp.edit_function(pk, i, insert_at=0, block=blk, entry_map=shift if has_entry else None,
                                          ubergraph_index=ug)
            edits[i] = (e['name'], 0, m, shift if has_entry else None)
        elif e['name'] == 'GetDefaultPawnClassForController':
            blk = g.block('spawn', arrays, caps=caps)
            data, m, _ = sp.edit_function(pk, i, insert_at=0, block=blk)
            edits[i] = (e['name'], 0, m, None)
        elif has_entry:
            data, m, _ = sp.edit_function(pk, i, entry_map=shift, ubergraph_index=ug)
            edits[i] = (e['name'], None, 0, shift)
        else:
            continue
        w.set_export(i, data)
    want = set(hooks) | {'GetDefaultPawnClassForController', 'ExecuteUbergraph_BP_GameMode'}
    done = {name for name, at, m, emap in edits.values() if m}
    assert done == want, ('BP_GameMode: could not hook %s; the game probably updated and these functions '
                          'were renamed or removed' % ', '.join(sorted(want - done)))
    for i, (name, at, m, emap) in edits.items():
        if m:
            w.add_deps(i, 1, g.deps)
    out = os.path.join(STAGING, GAMEMODE + '.uasset')
    w.save(out)
    return out, pk, edits, ug, resume, caps


# --- verification ----------------------------------------------------------------------------
def verify_asset(path):
    pk = Package(path)
    h = pk.h
    cur = h['total']
    for e in sorted(pk.exports, key=lambda e: e['off']):
        assert e['off'] == cur, (e['name'], e['off'], cur); cur += e['size']
    assert cur - h['total'] + 4 == len(pk.ue) and pk.ue[-4:] == b'\xc1\x83\x2a\x9e'
    assert h['bulk_off'] == cur
    nf = 0
    for i, e in enumerate(pk.exports):
        if pk.exp_class(e) == 'Function':
            r, sc = kismet.disasm(pk, i)
            assert sc.mem == r['bc_size'] and sc.b.o == r['script_off'] + r['storage_size'], e['name']
            assert r['parsed_end'] == r['end'], e['name']
            nf += 1
        elif not pk.exp_class(e).endswith('GeneratedClass'):
            assert pk.props(i) is not None, e['name']
    return pk, nf


def verify_exe(pk_new, used_props, used_funcs):
    """FFieldPath property names and function imports must exist as reflected natives in the exe."""
    sys.path.insert(0, HERE)
    d = open(EXE, 'rb').read()
    pe_off = struct.unpack_from('<I', d, 0x3c)[0]
    nsec = struct.unpack_from('<H', d, pe_off + 6)[0]; optsz = struct.unpack_from('<H', d, pe_off + 20)[0]
    base = struct.unpack_from('<Q', d, pe_off + 24 + 24)[0]
    secs = []
    for i in range(nsec):
        o = pe_off + 24 + optsz + i * 40
        vsz, va, rsz, raw_ = struct.unpack_from('<IIII', d, o + 8); secs.append((va, vsz, raw_, rsz))
    def off2va(off):
        for va, vsz, raw_, rsz in secs:
            if raw_ <= off < raw_ + rsz: return base + va + off - raw_
    def ptrs(off):
        return [m.start() for m in re.finditer(re.escape(struct.pack('<Q', off2va(off))), d)]
    def strs(name):
        b = name.encode() + b'\0'
        return [m.start() for m in re.finditer(re.escape(b), d) if d[m.start() - 1] == 0]
    for name, (owner, gen, offset) in NATIVE_PROPS.items():
        if name not in used_props: continue
        ok = False
        for s in strs(name):
            for p in ptrs(s):
                flags, g, objf, dim, poff = struct.unpack_from('<QBxxxiii', d, p + 16)
                if dim == 1 and g == gen and poff == offset: ok = True
        assert ok, ('property not found in exe', name)
    for fname in used_funcs:
        ok = False
        for s in strs(fname):
            for p in ptrs(s):
                if p >= 16 and struct.unpack_from('<Q', d, p - 16)[0] > base:
                    nprops = struct.unpack_from('<i', d, p + 40)[0]
                    if 0 < nprops < 64: ok = True
        assert ok, ('UFunction not found in exe', fname)


def parse_arrays(spec):
    groups = [g.strip() for g in spec.split(',') if g.strip()]
    bad = [g for g in groups if g not in GROUPS]
    if bad or not groups:
        raise ValueError('--arrays: unknown group(s) %s; choose from %s' % (bad, ','.join(GROUPS)))
    arrays = [x for g in groups for x in GROUPS[g]]
    return [x for x in ALL_ARRAYS if x in arrays]


def parse_active_cap(spec):
    """'180' -> (180, 180); '180,240' -> (MaxActiveEnemies 180, MaxActiveSwarmers 240)."""
    try:
        vals = [int(x) for x in str(spec).split(',')]
    except ValueError:
        vals = []
    if len(vals) == 1:
        vals *= 2
    if len(vals) != 2 or min(vals) < 1:
        raise ValueError('--max-active-cap takes a positive integer, or two as ENEMIES,SWARMERS; got %r' % spec)
    return tuple(vals)


def check_curve(vals, arr, players, prop_cap, knee, count_max_mult, resist_max_mult, base=None):
    """Beyond min(knee, 8) players: never below v4, non-decreasing, and within the proportional cap
    and the hard ceiling (or flat at the knee value when the knee value is already above the ceiling).
    `base` (the old 9-slot build's values) must match entries 1..8 exactly when given."""
    v4 = vals[3]
    mult = count_max_mult if arr == 'EnemyCountModifier' else resist_max_mult
    exact = min(knee, EXACT_PLAYERS)
    eps = 1e-5
    assert len(vals) == players + 1 and f32(vals[players]) == f32(v4), (arr, 'backup slot')
    for n in range(exact + 1, players + 1):
        x, prev = vals[n - 1], vals[n - 2]
        assert x >= v4 - eps and x >= prev - eps, (arr, n, 'below v4 or decreasing', x, prev)
        if v4 > 0 and x > prev + eps:
            assert x <= round(v4 * mult, 4) + eps, (arr, n, 'above hard ceiling', x)
            if prop_cap:
                assert x <= v4 * n / 4 + eps, (arr, n, 'above proportional cap', x)


def stage(staging, extract_dir, mode='linear', step_scale=1.0, arrays='count,resist,small,xl,damage',
          caps_on=True, prop_cap=True, scale_damage=False, values_md=os.path.join(MODDIR, 'VALUES.md'),
          players=EXACT_PLAYERS, curve='sqrt', knee=EXACT_PLAYERS, count_max_mult=4.0, resist_max_mult=2.5,
          max_active_cap=(180, 180)):
    """Extract, patch and verify the enemy-scaling assets into `staging` (which the caller owns and
    cleans). players = the lobby size P (5..250). Returns the staged .uasset paths. Also rewrites
    `values_md`."""
    global EXTRACT, STAGING
    EXTRACT, STAGING = extract_dir, staging
    if mode not in ('linear', 'ratio', 'flat'):
        raise ValueError('--mode must be linear, ratio or flat')
    if curve not in CURVES:
        raise ValueError('--count-curve must be one of ' + ', '.join(CURVES))
    if not 5 <= players <= 250:
        raise ValueError('enemy scaling supports 5..250 players, got %d' % players)
    if knee < 4:
        raise ValueError('--knee must be 4 or more')
    if count_max_mult < 1 or resist_max_mult < 1:
        raise ValueError('--count-max-mult and --resist-max-mult must be at least 1')
    if isinstance(max_active_cap, (int, str)):
        max_active_cap = parse_active_cap(max_active_cap)
    arrays = parse_arrays(arrays)

    extract([GAMEMODE] + [DFC_DIR + n for n in DFC])

    tables, outs = {}, []
    for n in DFC:
        out, table = patch_dfc(n, arrays, mode, step_scale, prop_cap, scale_damage, players=players, curve=curve,
                               knee=knee, count_max_mult=count_max_mult, resist_max_mult=resist_max_mult)
        if out:
            outs.append(out); tables[n] = table
    gm_out, gm_old, edits, ug, resume, caps = patch_gamemode(arrays, caps_on, players, max_active_cap)
    outs.append(gm_out)

    # structural checks on every staged asset
    for p in outs:
        pk, nf = verify_asset(p)
    # difficulty assets: extended arrays read back exactly; everything else unchanged
    for n in tables:
        old = Package(os.path.join(EXTRACT, DFC_DIR + n + '.uasset'))
        new = Package(os.path.join(STAGING, DFC_DIR + n + '.uasset'))
        oa, na = {}, {}
        for nm, p in old.walk(old.props(0)): oa[nm] = p.value
        for nm, p in new.walk(new.props(0)): na[nm] = p.value
        for arr, vals in tables[n].items():
            got = [k.value for k in float_arrays(new)[arr].kids]
            assert len(got) == players + 1 and all(abs(x - y) < 1e-6 for x, y in zip(got, vals)), (n, arr, got)
            assert got[3] == got[players] and all(abs(got[i] - oa['%s[%d]' % (arr, i)]) < 1e-9 for i in range(4))
            check_curve(got, arr, players, prop_cap, knee, count_max_mult, resist_max_mult)
        for k, v in oa.items():
            if any(k == x or k.startswith(x + '[') for x in tables[n]): continue
            assert na.get(k) == v, (n, k)
    # game mode: every edited function keeps its old code intact and all offsets remapped
    gm_new = Package(gm_out)
    for i, (name, at, m, emap) in edits.items():
        sp.check_insertion(gm_old, i, gm_new, i, at, m, entry_map=emap, ubergraph_index=ug)
    _, sc_ug = kismet.disasm(gm_new, ug)
    starts = {s.mem for s in sc_ug.stmts}
    for i, e in enumerate(gm_new.exports):
        if gm_new.exp_class(e) == 'Function' and i != ug:
            _, sc = kismet.disasm(gm_new, i)
            for o, v in sp.entry_fields(gm_new, sc, ug):
                assert v in starts, ('entry not on statement', e['name'], v)
    # the inserted blocks decode to the intended statement pattern
    expect = ['JumpIfNot', 'Let'] * len(arrays)
    for i, (name, at, m, emap) in edits.items():
        if not m: continue
        _, sc = kismet.disasm(gm_new, i)
        blk = [s for s in sc.stmts if at <= s.mem < at + m]
        ops = [s.op for s in blk]
        restore = name == 'RecieveEndLevel'
        want = ([] if restore or not caps else ['JumpIfNot', 'JumpIfNot'] + ['Let'] * len(caps)) + expect
        assert ops == want, (name, ops)
        for s in blk:
            if s.op == 'JumpIfNot':
                tgt = s.args[0][1]
                assert tgt in {x.mem for x in sc.stmts}, (name, 'guard target')
    used_props = set(arrays) | {'PlayerControllers'} | ({'EnemySpawnManager'} | {c[0] for c in caps} if caps else set())
    verify_exe(gm_new, used_props, ['GetDifficultyManager', 'GetCurrentDifficulty', 'Array_Length', 'Greater_IntInt',
                                    'SelectInt', 'Min', 'Subtract_IntInt', 'FMax', 'Divide_FloatFloat',
                                    'Multiply_IntFloat', 'Round', 'NotEqual_FloatFloat', 'BooleanOR'])

    # report
    print('enemy scaling: players=%d mode=%s step-scale=%g curve=%s knee=%d max-mult count=%g resist=%g '
          'arrays=%s caps=%s' % (players, mode, step_scale, curve, knee, count_max_mult, resist_max_mult,
                                 ','.join(arrays), caps))
    print('OnPlayerLeave resume point: ubergraph offset %d' % resume)
    for i, (name, at, m, emap) in sorted(edits.items()):
        print('  edited %-36s insert@%-5s +%d bytes%s' % (name, at, m, '  (entry points remapped)' if emap else ''))
    write_values(tables, dict(mode=mode, step_scale=step_scale, arrays=arrays, caps=caps, prop_cap=prop_cap,
                              scale_damage=scale_damage, players=players, curve=curve, knee=knee,
                              count_max_mult=count_max_mult, resist_max_mult=resist_max_mult), values_md)
    return outs


REPORT_COLUMNS = [1, 2, 3, 4, 5, 6, 7, 8, 12, 16, 24, 32, 48, 64, 96, 128, 192, 250]
SHORT = {'EnemyCountModifier': 'Enemy count', 'EnemyDamageResistance': 'Enemy resistance',
         'SmallEnemyDamageResistance': 'Small-enemy resistance',
         'ExtraLargeEnemyDamageResistance': 'XL resistance', 'ExtraLargeEnemyDamageResistanceB': 'XL resistance B',
         'ExtraLargeEnemyDamageResistanceC': 'XL resistance C', 'ExtraLargeEnemyDamageResistanceD': 'XL resistance D',
         'EnemyDamageModifier': 'Enemy damage'}


def write_values(tables, o, path):
    P = o['players']
    cols = [c for c in REPORT_COLUMNS if c <= P] + ([P] if P not in REPORT_COLUMNS else [])
    curve_txt = {'sqrt': 'value at the knee x sqrt(N / knee)', 'log': 'value at the knee x (1 + ln(N / knee) / 2)',
                 'linear': 'the 5-8 player formula continued'}[o['curve']]
    lines = ['# 250PlayerLobbies enemy-scaling values', '',
             'Build options: %d players, mode `%s`, step scale `%g`, curve `%s`, knee %d, count ceiling %g x 4p, '
             'resistance ceiling %g x 4p, proportional cap: %s, enemy damage scaled: %s, enemy caps scaled: %s. '
             'Arrays: %s.' %
             (P, o['mode'], o['step_scale'], o['curve'], o['knee'], o['count_max_mult'], o['resist_max_mult'],
              'yes' if o['prop_cap'] else 'no', 'yes' if o['scale_damage'] else 'no (5+ players use the 4p value)',
              'yes' if o['caps'] else 'no', ', '.join('`%s`' % a for a in o['arrays'])), '',
             'Columns 1-4 are vanilla. The other columns are what this mod uses for that many players '
             '(only a selection of player counts is shown above 8).', '',
             'How the values are made:', '',
             '- **5 to %d players:** the same values as the 8-player build. The 3p->4p step (mode `%s`) keeps '
             'going%s.' % (min(o['knee'], EXACT_PLAYERS), o['mode'],
                           ', but no value goes above 4p value x N / 4' if o['prop_cap'] else ''),
             '- **Above %d players:** %s%s, then at most 4p value x %g for enemy count and 4p value x %g for '
             'everything else. A value never drops below the 4p value or below the value for one player fewer. '
             'Arrays that do not grow up to the knee (such as small-enemy resistance) stay flat.' %
             (min(o['knee'], EXACT_PLAYERS), curve_txt,
              ', no more than 4p value x N / 4' if o['prop_cap'] else '',
              o['count_max_mult'], o['resist_max_mult']), '']
    head = '| Array | ' + ' | '.join('%dp' % c for c in cols) + ' |'
    sep = '|---|' + '---|' * len(cols)
    for n, table in tables.items():
        lines += ['## ' + n, '', head, sep]
        for arr in o['arrays']:
            if arr in table:
                v = table[arr]
                lines.append('| %s | %s |' % (SHORT[arr], ' | '.join('%g' % round(v[c - 1], 4) for c in cols)))
        lines.append('')
    caps = o['caps']
    if caps:
        lines += ['## Concurrent-enemy caps', '',
                  'BP_GameMode\'s EnemySpawnManager caps for N > 4 players: round(base x enemy count[N] / '
                  'enemy count[4]), never below base and never above the ceiling. ' +
                  ', '.join('%s: base %d, ceiling %d' % c for c in caps) + '. With 1-4 players the caps are not '
                  'touched, except that they are set back to base when the count drops from 5+ to 4 or fewer. ' +
                  ('Each cell shows the value used for both caps.' if len({(b, c) for _, b, c in caps}) == 1 else
                   'Each cell is %s.' % ' / '.join(c[0] for c in caps)), '',
                  '| Difficulty | ' + ' | '.join('%dp' % c for c in cols if c >= 4) + ' |',
                  '|---|' + '---|' * len([c for c in cols if c >= 4])]
        for n, table in tables.items():
            cnt = table.get('EnemyCountModifier')
            if not cnt:
                continue
            cells = []
            for c in cols:
                if c < 4: continue
                vals = [cap_value(base, cnt, c, ceil) for _, base, ceil in caps]
                cells.append(' / '.join('%d' % x for x in vals) if len(set(vals)) > 1 else '%d' % vals[0])
            lines.append('| %s | %s |' % (n, ' | '.join(cells)))
        lines.append('')
    open(path, 'w', encoding='utf-8').write('\n'.join(lines))
