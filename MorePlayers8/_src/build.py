"""Build MorePlayers8_P.pak from the user's own Deep Rock Galactic install.

Steps:
  1. extract the two original assets from FSD-WindowsNoEditor.pak into _src/extract
  2. BP_SpaceRig_Gamemode.ReceiveBeginPlay: prepend
         GetFSDGameInstance(self).SetOverrideMaxPlayerCount(MAX_PLAYERS)
     (UFSDGameInstance::GetMaxPublicConnections() returns that override instead of 4;
      the session size, the PreLogin "server full" check and the lobby-full flag all
      read GetMaxPublicConnections)
  3. HUD_TabPlayerList_InteractableV2: the FSDCreateSession call that re-creates the
     session from the TAB menu passes a literal 4 -> MAX_PLAYERS
  4. write staging/, pack, verify

usage: py -I build.py [max_players]
"""
import os, struct, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.join(HERE, '..', '..', '_tools'))
import upak
from gamepaths import GAME_PAK
import kismet
from mp_uasset import Package
from pkgwriter import Writer

MAX_PLAYERS = int(sys.argv[1]) if len(sys.argv) > 1 else 8
EXTRACT = os.path.join(HERE, 'extract')
STAGING = os.path.join(HERE, 'staging')
OUT_PAK = os.path.join(os.path.dirname(HERE), 'MorePlayers8_P.pak')

GAMEMODE = 'FSD/Content/Game/SpaceRig/BP_SpaceRig_GamemOde'
TABLIST = 'FSD/Content/UI/Menu_Tab/HUD_TabPlayerList_InteractableV2'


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
    raise KeyError(name)


def find_import(pk, name, cls=None, outer_name=None):
    for i, imp in enumerate(pk.imports):
        if imp['name'] == name and (cls is None or imp['cls'] == cls) and \
                (outer_name is None or pk.ref(imp['outer']) == outer_name):
            return -(i + 1)
    raise KeyError(name)


def patch_gamemode():
    pk = Package(os.path.join(EXTRACT, GAMEMODE + '.uasset'))
    w = Writer(pk)
    ei = find_export(pk, 'ReceiveBeginPlay', 'Function')
    get_gi = find_import(pk, 'GetFSDGameInstance', 'Function', 'GameFunctionLibrary')
    gfl = find_import(pk, 'GameFunctionLibrary', 'Class')
    gi_cls = find_import(pk, 'FSDGameInstance', 'Class')
    set_ovr = w.add_import('/Script/CoreUObject', 'Function', gi_cls, 'SetOverrideMaxPlayerCount')

    r = kismet.struct_export(pk, ei)
    assert r['eg_func'] == 0, 'ReceiveBeginPlay uses the event-graph fast call; stub would be skipped'
    start = pk.exports[ei]['off'] - pk.h['total']
    data = w.export_bytes(ei)
    old_script = bytes(data[r['script_off'] - start:r['tail_off'] - start])
    assert old_script == bytes.fromhex('4601000000' '1d2f0a0000' '16040b53'), old_script.hex()

    call = (bytes([0x1C]) + struct.pack('<i', set_ovr)        # EX_FinalFunction SetOverrideMaxPlayerCount
            + bytes([0x1D]) + struct.pack('<i', MAX_PLAYERS)  #   EX_IntConst N
            + bytes([0x16]))                                   #   EX_EndFunctionParms
    call_mem = 1 + 8 + 1 + 4 + 1
    ins = (bytes([0x19])                                       # EX_Context
           + bytes([0x68]) + struct.pack('<i', get_gi)         #   EX_CallMath GetFSDGameInstance
           + bytes([0x17, 0x16])                               #     EX_Self, EX_EndFunctionParms
           + struct.pack('<I', call_mem)                       #   skip size if the context is None
           + struct.pack('<ii', 0, 0)                          #   r-value property: none
           + call)
    ins_mem = 1 + (1 + 8 + 1 + 1) + 4 + 8 + call_mem

    rel = r['script_off'] - start
    new = data[:rel] + ins + data[rel:]
    bo = r['bc_size_off'] - start
    struct.pack_into('<ii', new, bo, r['bc_size'] + ins_mem, r['storage_size'] + len(ins))
    w.set_export(ei, new)
    # mirror what the cooker records for function imports used by bytecode
    w.add_deps(ei, 1, [set_ovr, get_gi, gfl, gi_cls])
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
    assert len(hits) == 1, hits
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


def main():
    extract([GAMEMODE, TABLIST])
    if os.path.isdir(STAGING):
        import shutil; shutil.rmtree(STAGING)
    a = patch_gamemode()
    b = patch_tablist()
    for p in (a, b):
        pk, nf = verify_asset(p)
        print('verified', os.path.relpath(p, STAGING), 'exports', len(pk.exports), 'functions', nf)
    # show the patched code
    pk = Package(a)
    ei = find_export(pk, 'ReceiveBeginPlay', 'Function')
    r, sc = kismet.disasm(pk, ei)
    print('ReceiveBeginPlay mem=%d disk=%d' % (r['bc_size'], r['storage_size'])); sc.dump()
    files = upak.pack(STAGING, OUT_PAK)
    print('packed', OUT_PAK, files)
    rp = upak.Pak(OUT_PAK)
    for f in files:
        assert rp.read(f) == open(os.path.join(STAGING, f), 'rb').read(), f
    print('pak read-back OK:', len(files), 'files')


if __name__ == '__main__':
    main()
