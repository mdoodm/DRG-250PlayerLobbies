"""Build the release files into dist/ from your own Deep Rock Galactic install.

    py -I tools/package.py            (Linux: python3 -I tools/package.py)

Creates:
    dist/250PlayerLobbies_8players_P.pak   8-player lobby (recommended for testing)
    dist/250PlayerLobbies_P.pak            250-player lobby (Steam's limit)
    dist/SHA256SUMS.txt
    dist/RELEASE_NOTES.md                  this version's CHANGELOG section + download table

Set DRG_GAME_DIR if the game isn't in the default Steam library.
The paks contain modified copies of Ghost Ship's cooked assets: publish them only the way DRG
mods are normally shared.
"""
import hashlib
import os
import re
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, '250PlayerLobbies', '_src')
BUILT = os.path.join(ROOT, '250PlayerLobbies', '250PlayerLobbies_P.pak')
DIST = os.path.join(ROOT, 'dist')

# (lobby size, release file name, description); the default build runs last so VALUES.md matches it
BUILDS = [
    (8, '250PlayerLobbies_8players_P.pak', '8 (**recommended for testing**)'),
    (250, '250PlayerLobbies_P.pak', "250 (Steam's limit)"),
]


def changelog_section():
    text = open(os.path.join(ROOT, 'CHANGELOG.md'), encoding='utf-8').read()
    m = re.search(r'^## \[?v?([^\]\s]+)\]?[^\n]*\n(.*?)(?=^## |\Z)', text, re.M | re.S)
    if not m:
        sys.exit('CHANGELOG.md has no "## <version>" section')
    return m.group(1), m.group(2).strip()


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def main():
    version, notes = changelog_section()
    if os.path.isdir(DIST):
        shutil.rmtree(DIST)
    os.makedirs(DIST)

    rows = []
    for players, name, desc in BUILDS:
        print('== building %d-player pak' % players, flush=True)
        r = subprocess.run([sys.executable, '-I', 'build.py', str(players)], cwd=SRC)
        if r.returncode != 0:
            sys.exit('build.py %d failed' % players)
        out = os.path.join(DIST, name)
        shutil.copyfile(BUILT, out)
        rows.append((name, desc, sha256(out)))

    with open(os.path.join(DIST, 'SHA256SUMS.txt'), 'w', encoding='utf-8', newline='\n') as f:
        for name, _, digest in rows:
            f.write('%s  %s\n' % (digest, name))

    table = ['| File | Lobby size | SHA-256 |', '|---|---|---|']
    table += ['| `%s` | %s | `%s` |' % row for row in rows]
    body = '\n'.join([
        '**Alpha. Back up your saves before you try it.** Your saves are in '
        '`Deep Rock Galactic\\FSD\\Saved\\SaveGames`.',
        '',
        '## Downloads (pick one)',
        '',
        *table,
        '',
        '## Install',
        '',
        '1. Copy **one** of the paks to `...\\steamapps\\common\\Deep Rock Galactic\\FSD\\Mods\\250PlayerLobbies\\`.',
        '2. Start the game and enable it under **Esc → Modding**.',
        '3. Remove any older `MorePlayers8_P.pak` or `EnemyScaling8_P.pak`: they replace the same files.',
        '',
        "## What's new in %s" % version,
        '',
        notes,
        '',
        'Full details: [README](https://github.com/mdoodm/DRG-250PlayerLobbies#readme).',
        '',
        "The paks contain modified copies of Ghost Ship's game files. "
        'Share them only the way DRG mods are normally shared.',
        '',
        'Assisted with AI tools.',
        '',
    ])
    with open(os.path.join(DIST, 'RELEASE_NOTES.md'), 'w', encoding='utf-8', newline='\n') as f:
        f.write(body)

    print('\nrelease %s in %s:' % (version, DIST))
    for name, desc, digest in rows:
        print('  %-34s %s' % (name, digest))


if __name__ == '__main__':
    main()
