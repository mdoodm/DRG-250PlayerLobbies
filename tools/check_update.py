"""Has a Deep Rock Galactic update changed anything this mod depends on?

    py -I tools/check_update.py            check the installed game against tools/game_build.json
    py -I tools/check_update.py --record   record the installed game as the known-good build
                                           (run after a successful build; needs _src/staging from a
                                           default 250-player build)

It reads only the pak index and each replaced asset's entry header, which holds a SHA-1 of the asset's
stored (usually compressed) bytes. Any change to an asset changes that hash. It's quick
and extracts nothing. Exit code: 0 = unchanged, 1 = rebuild needed,
2 = error.
"""
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, '_tools'))
import gamepaths  # noqa: E402
import upak  # noqa: E402

KNOWN = os.path.join(ROOT, 'tools', 'game_build.json')
STAGING = os.path.join(ROOT, '250PlayerLobbies', '_src', 'staging')
ENTRY_HEADER = 53          # pak v11 per-file header: offset, size, usize, method, SHA-1, ...
SHA1_AT = 28


def steam_buildid():
    m = gamepaths.app_manifest(gamepaths.GAME)
    if not m:
        return None
    hit = re.search(r'"buildid"\s+"(\d+)"', open(m, encoding='utf-8', errors='replace').read())
    return hit.group(1) if hit else None


def asset_hashes(pak, paths):
    out = {}
    for p in paths:
        e = pak.entries.get(p)
        if e is None:
            out[p] = None
            continue
        pak.f.seek(e['off'])
        out[p] = pak.f.read(ENTRY_HEADER)[SHA1_AT:SHA1_AT + 20].hex()
    return out


def staged_assets():
    if not os.path.isdir(STAGING):
        sys.exit('no %s: run a default build (py -I build.py) first' % STAGING)
    paths = []
    for d, _, files in os.walk(STAGING):
        for f in files:
            paths.append(os.path.relpath(os.path.join(d, f), STAGING).replace(os.sep, '/'))
    return sorted(paths)


def main():
    if not os.path.isfile(gamepaths.GAME_PAK):
        print('game not found at %s (set DRG_GAME_DIR)' % gamepaths.GAME)
        return 2
    pak = upak.Pak(gamepaths.GAME_PAK)

    if '--record' in sys.argv:
        paths = staged_assets()
        data = {'steam_buildid': steam_buildid(), 'assets': asset_hashes(pak, paths)}
        missing = [p for p, h in data['assets'].items() if h is None]
        if missing:
            print('not in the game pak (stale staging?): ' + ', '.join(missing))
            return 2
        with open(KNOWN, 'w', encoding='utf-8', newline='\n') as f:
            json.dump(data, f, indent=1, sort_keys=True)
            f.write('\n')
        print('recorded Steam build %s, %d assets -> %s' % (data['steam_buildid'], len(paths), KNOWN))
        return 0

    known = json.load(open(KNOWN, encoding='utf-8'))
    now = asset_hashes(pak, known['assets'])
    changed = sorted(p for p, h in known['assets'].items() if now[p] != h)
    build = steam_buildid()
    print('Steam build: known %s, installed %s%s' % (known['steam_buildid'], build,
                                                      '' if build == known['steam_buildid'] else '  (updated)'))
    if not changed:
        print('All %d assets this mod replaces are unchanged. The pak is still good.' % len(now))
        return 0
    print('%d of %d replaced assets changed in this game version:' % (len(changed), len(now)))
    for p in changed:
        print('  %s%s' % (p, '  (removed)' if now[p] is None else ''))
    print('Remove 250PlayerLobbies_P.pak from your Mods folder and rebuild (py -I build.py).\n'
          'If the build stops with "The game files no longer look the way this build expects",\n'
          'the mod needs updating for this game version.')
    return 1


if __name__ == '__main__':
    sys.exit(main())
