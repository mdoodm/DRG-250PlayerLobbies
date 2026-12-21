"""Build 250PlayerLobbies_P.pak from the user's own Deep Rock Galactic install.

Steps:
  1. extract the two original assets from FSD-WindowsNoEditor.pak into _src/extract
  2. BP_SpaceRig_Gamemode.ReceiveBeginPlay: prepend
         GetFSDGameInstance(self).SetOverrideMaxPlayerCount(MAX_PLAYERS)
         KismetSystemLibrary::ExecuteConsoleCommand(self, "net.MaxPlayersOverride MAX_PLAYERS", None)
     (UFSDGameInstance::GetMaxPublicConnections() returns that override instead of 4;
      the session size, the PreLogin "server full" check and the lobby-full flag all
      read GetMaxPublicConnections. The engine's AGameSession::AtCapacity, also called from
      PreLogin, separately rejects at GameSession MaxPlayers (16 from BaseGame.ini) unless
      the cvar net.MaxPlayersOverride is > 0, in which case the cvar replaces MaxPlayers)
  3. HUD_TabPlayerList_InteractableV2: the FSDCreateSession call that re-creates the
     session from the TAB menu passes a literal 4 -> MAX_PLAYERS
  4. unless --no-enemy-scaling: stage the enemy-scaling assets (enemyscaling.py: BP_GameMode and
     the DFC_* difficulty assets; formerly the standalone EnemyScaling8 mod)
5. unless --no-ui-fixes: UI/event fixes for 5+ players (fixes4.py)
6. unless --no-spawn-fixes: spawnfix.py (escape-pod boxes grow above 12 players; nothing at <= 12)
7. unless --no-reward-fixes: rewardfix.py (extra machine-event reward dispensers for players 5+)
8. write staging/, pack everything into one pak, verify

usage: py -I build.py [max_players (5-250, default 250)] [--no-enemy-scaling] [--no-ui-fixes] [--no-spawn-fixes]
                      [--no-reward-fixes]
                      [--mode linear|ratio|flat] [--step-scale 1.0]
                      [--arrays count,resist,small,xl,damage] [--no-caps]
                      [--no-proportional-cap] [--scale-damage]
                      [--count-curve sqrt|log|linear] [--knee 8]
                      [--count-max-mult 4.0] [--resist-max-mult 2.5] [--max-active-cap 180[,SWARMERS]]
"""
import argparse, os, shutil, struct, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.join(HERE, '..', '..', '_tools'))
import upak
from gamepaths import GAME_PAK
import asm
import kismet
from uasset import Package
from pkgwriter import Writer

MAX_PLAYERS = 250    # set from the command line in main()
EXTRACT = os.path.join(HERE, 'extract')
STAGING = os.path.join(HERE, 'staging')
OUT_PAK = os.path.join(os.path.dirname(HERE), '250PlayerLobbies_P.pak')

GAMEMODE = 'FSD/Content/Game/SpaceRig/BP_SpaceRig_GamemOde'
TABLIST = 'FSD/Content/UI/Menu_Tab/HUD_TabPlayerList_InteractableV2'
# 250 is the Steam lobby member limit (k_cMaxLobbyMembers). Above 16 the engine's GameSession
# cap is lifted with net.MaxPlayersOverride (see patch_gamemode).
MIN_PLAYERS, MAX_SANE_PLAYERS, DEFAULT_PLAYERS = 5, 250, 250

GAME_UPDATED = ('The game files no longer look the way this build expects. Deep Rock Galactic has '
                'probably been updated and changed this asset. Remove 250PlayerLobbies_P.pak from your '
                'Mods folder until the build is updated for the new game version.')


class LayoutChanged(Exception):
    pass


def expect(cond, what):
    if not cond:
        raise LayoutChanged(what)


def extract(paths):
    pak = upak.Pak(GAME_PAK)
    for p in paths:
        for ext in ('.uasset', '.uexp'):
            dst = os.path.join(EXTRACT, p + ext)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            open(dst, 'wb').write(pak.read(p + ext))


def find_export(pk, name, cls):
    for i, e in enumerate(pk.exports):
        if e['name'] == name and pk.exp_class(e) == cls: return i
    raise LayoutChanged('export %s (%s) not found' % (name, cls))


def find_import(pk, name, cls=None, outer_name=None):
    for i, imp in enumerate(pk.imports):
        if imp['name'] == name and (cls is None or imp['cls'] == cls) and \
                (outer_name is None or pk.ref(imp['outer']) == outer_name):
            return -(i + 1)
    raise LayoutChanged('import %s (%s) not found' % (name, cls))


def patch_gamemode():
    pk = Package(os.path.join(EXTRACT, GAMEMODE + '.uasset'))
    w = Writer(pk)
    ei = find_export(pk, 'ReceiveBeginPlay', 'Function')
    get_gi = find_import(pk, 'GetFSDGameInstance', 'Function', 'GameFunctionLibrary')
    gfl = find_import(pk, 'GameFunctionLibrary', 'Class')
    gi_cls = find_import(pk, 'FSDGameInstance', 'Class')
    set_ovr = w.add_import('/Script/CoreUObject', 'Function', gi_cls, 'SetOverrideMaxPlayerCount')
    ksl = find_import(pk, 'KismetSystemLibrary', 'Class')
    exec_cmd = w.add_import('/Script/CoreUObject', 'Function', ksl, 'ExecuteConsoleCommand')

    r = kismet.struct_export(pk, ei)
    expect(r['eg_func'] == 0, 'ReceiveBeginPlay now uses the event-graph fast call; the inserted call would be skipped')
    start = pk.exports[ei]['off'] - pk.h['total']
    data = w.export_bytes(ei)
    old_script = bytes(data[r['script_off'] - start:r['tail_off'] - start])
    expect(old_script == bytes.fromhex('4601000000' '1d2f0a0000' '16040b53'),
           'BP_SpaceRig_GamemOde.ReceiveBeginPlay bytecode changed: %s' % old_script.hex())

    # GetFSDGameInstance(self).SetOverrideMaxPlayerCount(N)
    set_cap = asm.Context(asm.CallMath(get_gi, asm.Self()), asm.NULL_PROP,
                          asm.FinalFunction(set_ovr, asm.IntConst(MAX_PLAYERS)))
    # KismetSystemLibrary::ExecuteConsoleCommand(self, "net.MaxPlayersOverride N", None), encoded the
    # way the cooker emits it in the game's own Blueprints (e.g. BP_DropPod_Landing "Slomo 1"):
    # EX_CallMath, EX_Self, EX_StringConst (ANSI, NUL-terminated, same size in memory), EX_NoObject.
    # AGameSession::AtCapacity (PreLogin) uses this cvar instead of GameSession MaxPlayers (16) when > 0.
    cmd = ('net.MaxPlayersOverride %d' % MAX_PLAYERS).encode('ascii') + b'\0'
    set_cvar = asm.CallMath(exec_cmd, asm.Self(), asm.op(0x1F) + asm.raw(cmd), asm.op(0x2A))
    ins, ins_mem, _ = asm.assemble(set_cap + set_cvar, 0)

    rel = r['script_off'] - start
    new = data[:rel] + ins + data[rel:]
    bo = r['bc_size_off'] - start
    struct.pack_into('<ii', new, bo, r['bc_size'] + ins_mem, r['storage_size'] + len(ins))
    w.set_export(ei, new)
    # mirror what the cooker records for function imports used by bytecode
    w.add_deps(ei, 1, [set_ovr, get_gi, gfl, gi_cls, exec_cmd, ksl])
    out = os.path.join(STAGING, GAMEMODE + '.uasset')
    w.save(out)
    return out


def patch_tablist():
    pk = Package(os.path.join(EXTRACT, TABLIST + '.uasset'))
    hits = []
    for i, e in enumerate(pk.exports):
        if pk.exp_class(e) != 'Function': continue
        r, sc = kismet.disasm(pk, i)
        def rec(x):
            if x.op == 'CallMath' and pk.ref(x.args[0][1]) == 'FSDCreateSession':
                pc = x.kids[2]             # (WorldContext, PlayerController, PublicConnections, ...)
                if pc.op == 'IntConst' and pc.args[0][1] == 4:
                    hits.append(pc.args[0][2])
            for k in x.kids: rec(k)
        for st in sc.stmts: rec(st)
    expect(len(hits) == 1, 'expected exactly one FSDCreateSession(..., 4, ...) call in %s, found %d'
           % (TABLIST.rsplit('/', 1)[1], len(hits)))
    struct.pack_into('<i', pk.ue, hits[0], MAX_PLAYERS)
    out = os.path.join(STAGING, TABLIST + '.uasset')
    pk.save(out)
    return out


def verify_asset(path):
    """Every export parses; every function's bytecode decodes to exactly its stored sizes;
    export data is contiguous and the header agrees with the .uexp."""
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


def parse_args(argv):
    ap = argparse.ArgumentParser(description='Build 250PlayerLobbies_P.pak (lobby cap + enemy scaling).')
    ap.add_argument('players', nargs='?', type=int, default=DEFAULT_PLAYERS,
                    help='lobby size, %d-%d (default %d; 250 is the Steam lobby limit)'
                         % (MIN_PLAYERS, MAX_SANE_PLAYERS, DEFAULT_PLAYERS))
    ap.add_argument('--no-enemy-scaling', action='store_true',
                    help='lobby cap only; leave BP_GameMode and the difficulty assets vanilla')
    ap.add_argument('--no-ui-fixes', action='store_true',
                    help="leave the 4-player UI/event assets vanilla (fixes4.py)")
    ap.add_argument('--no-spawn-fixes', action='store_true',
                    help='leave the drop pod assets vanilla (spawnfix.py widens the escape-pod '
                         'boxes above 12 players)')
    ap.add_argument('--no-reward-fixes', action='store_true',
                    help='leave the event reward machine vanilla (rewardfix.py adds a dispenser per player '
                         'above 4, up to 32)')
    es = ap.add_argument_group('enemy scaling')
    es.add_argument('--mode', choices=('linear', 'ratio', 'flat'), default='linear',
                    help='linear: keep adding the 3p->4p step; ratio: keep multiplying by the 3p->4p ratio '
                         '(still limited by the proportional cap); flat: 5+ players = 4p')
    es.add_argument('--step-scale', type=float, default=1.0, help='multiply the per-player step beyond 4')
    es.add_argument('--arrays', default='count,resist,small,xl,damage',
                    help='comma list of count, resist, small, xl, damage')
    es.add_argument('--no-proportional-cap', action='store_true',
                    help='allow 5+ player values above 4p value x N / 4 (applied after --step-scale, in every mode)')
    es.add_argument('--scale-damage', action='store_true',
                    help='scale enemy damage for 5+ players too, limited like the resistances '
                         '(default: 5+ players use the 4p value)')
    es.add_argument('--no-caps', action='store_true', help="don't scale MaxActiveEnemies/MaxActiveSwarmers")
    es.add_argument('--count-curve', choices=('sqrt', 'log', 'linear'), default='sqrt',
                    help='growth beyond the knee: sqrt (value at knee x sqrt(N/knee), default), log (gentler: '
                         'x (1 + ln(N/knee)/2)), linear (the 5-8p formula continued); always limited by the caps')
    es.add_argument('--knee', type=int, default=8,
                    help='player count where the 5-8p formula hands over to --count-curve (default 8)')
    es.add_argument('--count-max-mult', type=float, default=4.0,
                    help='beyond the knee, enemy count is at most 4p value x this (default 4.0)')
    es.add_argument('--resist-max-mult', type=float, default=2.5,
                    help='beyond the knee, resistances (and damage with --scale-damage) are at most '
                         '4p value x this (default 2.5)')
    es.add_argument('--max-active-cap', default='180', metavar='N[,SWARMERS]',
                    help='ceiling for the scaled MaxActiveEnemies (and MaxActiveSwarmers, or give both as '
                         'E,S); default 180')
    a = ap.parse_args(argv)
    if not MIN_PLAYERS <= a.players <= MAX_SANE_PLAYERS:
        ap.error('players must be between %d and %d (4 is vanilla), got %d'
                 % (MIN_PLAYERS, MAX_SANE_PLAYERS, a.players))
    if not a.no_enemy_scaling:
        import enemyscaling
        try:
            enemyscaling.parse_arrays(a.arrays)
            a.max_active_cap = enemyscaling.parse_active_cap(a.max_active_cap)
        except ValueError as e:
            ap.error(str(e))
        if a.knee < 4:
            ap.error('--knee must be 4 or more, got %d' % a.knee)
        if min(a.max_active_cap) < 60:
            ap.error('--max-active-cap must be at least 60 (the vanilla MaxActiveEnemies/MaxActiveSwarmers)')
        if a.count_max_mult < 1 or a.resist_max_mult < 1:
            ap.error('--count-max-mult and --resist-max-mult must be at least 1')
    return a


def stage_all(a):
    extract([GAMEMODE, TABLIST])
    if os.path.isdir(STAGING):
        shutil.rmtree(STAGING)
    a_out = patch_gamemode()
    b_out = patch_tablist()
    for p in (a_out, b_out):
        pk, nf = verify_asset(p)
        print('verified', os.path.relpath(p, STAGING), 'exports', len(pk.exports), 'functions', nf)
    # show the patched code
    pk = Package(a_out)
    ei = find_export(pk, 'ReceiveBeginPlay', 'Function')
    r, sc = kismet.disasm(pk, ei)
    print('ReceiveBeginPlay mem=%d disk=%d' % (r['bc_size'], r['storage_size'])); sc.dump()

    lobby = {os.path.relpath(p, STAGING).replace(os.sep, '/').lower() for p in (a_out, b_out)}
    if a.no_enemy_scaling:
        print('enemy scaling: off (--no-enemy-scaling)')
    else:
        import enemyscaling
        es_outs = enemyscaling.stage(STAGING, EXTRACT, mode=a.mode, step_scale=a.step_scale,
                                     arrays=a.arrays, caps_on=not a.no_caps,
                                     prop_cap=not a.no_proportional_cap, scale_damage=a.scale_damage,
                                     players=a.players, curve=a.count_curve, knee=a.knee,
                                     count_max_mult=a.count_max_mult, resist_max_mult=a.resist_max_mult,
                                     max_active_cap=a.max_active_cap)
        es = {os.path.relpath(p, STAGING).replace(os.sep, '/').lower() for p in es_outs}
        assert not (lobby & es), ('lobby-cap and enemy-scaling assets overlap', lobby & es)
        print('enemy scaling: staged', len(es_outs), 'assets; VALUES.md updated')
        lobby |= es
    if a.no_ui_fixes:
        print('UI/event fixes: off (--no-ui-fixes)')
    else:
        import fixes4
        fx_outs = fixes4.stage(STAGING, EXTRACT, MAX_PLAYERS)
        for p in fx_outs:
            pk, nf = verify_asset(p)
            print('verified', os.path.relpath(p, STAGING), 'exports', len(pk.exports), 'functions', nf)
        fx = {os.path.relpath(p, STAGING).replace(os.sep, '/').lower() for p in fx_outs}
        assert not (lobby & fx), ('UI/event fixes overlap other staged assets', lobby & fx)
        print('UI/event fixes: staged', len(fx_outs), 'assets')
        lobby |= fx

    if a.no_spawn_fixes:
        print('spawn fixes: off (--no-spawn-fixes)')
    else:
        import spawnfix
        sf_outs = spawnfix.stage(STAGING, EXTRACT, MAX_PLAYERS)
        for p in sf_outs:
            if p.endswith('.uasset'):
                pk, nf = verify_asset(p)
                print('verified', os.path.relpath(p, STAGING), 'exports', len(pk.exports), 'functions', nf)
        sf = {os.path.relpath(p, STAGING).replace(os.sep, '/').lower() for p in sf_outs}
        assert not (lobby & sf), ('spawn-fix assets overlap other staged assets', lobby & sf)
        lobby |= sf

    if a.no_reward_fixes:
        print('event reward fixes: off (--no-reward-fixes)')
    else:
        import rewardfix
        rf_outs = rewardfix.stage(STAGING, EXTRACT, MAX_PLAYERS)
        for p in rf_outs:
            pk, nf = verify_asset(p)
            print('verified', os.path.relpath(p, STAGING), 'exports', len(pk.exports), 'functions', nf)
        rf = {os.path.relpath(p, STAGING).replace(os.sep, '/').lower() for p in rf_outs}
        assert not (lobby & rf), ('event-reward assets overlap other staged assets', lobby & rf)
        print('event reward fixes: staged', len(rf_outs), 'assets')


def main(argv=None):
    global MAX_PLAYERS
    a = parse_args(sys.argv[1:] if argv is None else argv)
    MAX_PLAYERS = a.players
    print('lobby size: %d players (output file %s)' % (MAX_PLAYERS, os.path.basename(OUT_PAK)))
    try:
        stage_all(a)
    except (LayoutChanged, AssertionError, KeyError, IndexError) as e:
        import traceback; traceback.print_exc()
        sys.exit('\nBUILD FAILED: %s: %s\n%s' % (type(e).__name__, e, GAME_UPDATED))

    files = upak.pack(STAGING, OUT_PAK)
    print('packed', OUT_PAK, len(files), 'files')
    for f in files:
        print('  ', f)
    rp = upak.Pak(OUT_PAK)
    for f in files:
        assert rp.read(f) == open(os.path.join(STAGING, f), 'rb').read(), f
    print('pak read-back OK:', len(files), 'files')
    import pakcheck
    if not pakcheck.check(OUT_PAK, STAGING):
        sys.exit('BUILD FAILED: pakcheck found errors in ' + OUT_PAK)


if __name__ == '__main__':
    main()
