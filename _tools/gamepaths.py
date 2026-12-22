"""Where the Deep Rock Galactic install is.

Set DRG_GAME_DIR to the game folder (the one containing FSD.exe) to skip the search.
Otherwise this looks in the default Steam library on Windows, native Linux Steam and
Flatpak Steam, plus any extra libraries listed in Steam's libraryfolders.vdf.
"""
import os
import re

APP_ID = '548430'
GAME_SUBDIR = os.path.join('steamapps', 'common', 'Deep Rock Galactic')


def _steam_roots():
    home = os.path.expanduser('~')
    roots = [r'C:\Program Files (x86)\Steam', r'C:\Program Files\Steam',
             os.path.join(home, '.local', 'share', 'Steam'),
             os.path.join(home, '.steam', 'steam'),
             os.path.join(home, '.steam', 'root'),
             os.path.join(home, '.var', 'app', 'com.valvesoftware.Steam', '.local', 'share', 'Steam'),
             os.path.join(home, 'Library', 'Application Support', 'Steam')]
    return [r for r in roots if os.path.isdir(r)]


def _libraries():
    seen, libs = set(), []
    for root in _steam_roots():
        for lib in [root] + _extra_libraries(root):
            key = os.path.realpath(lib)
            if key not in seen:
                seen.add(key)
                libs.append(lib)
    return libs


def _extra_libraries(root):
    vdf = os.path.join(root, 'steamapps', 'libraryfolders.vdf')
    try:
        text = open(vdf, encoding='utf-8', errors='replace').read()
    except OSError:
        return []
    return [p.replace('\\\\', '\\') for p in re.findall(r'"path"\s+"([^"]+)"', text)]


def find_game():
    env = os.environ.get('DRG_GAME_DIR')
    if env:
        return env
    for lib in _libraries():
        cand = os.path.join(lib, GAME_SUBDIR)
        if os.path.isfile(os.path.join(cand, 'FSD', 'Content', 'Paks', 'FSD-WindowsNoEditor.pak')):
            return cand
    return os.path.join(r'C:\Program Files (x86)\Steam', GAME_SUBDIR)   # error messages name this path


def app_manifest(game_dir):
    """steamapps/appmanifest_548430.acf next to the game's library, or None."""
    p = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(game_dir))), 'appmanifest_%s.acf' % APP_ID)
    return p if os.path.isfile(p) else None


GAME = find_game()
GAME_PAK = os.path.join(GAME, 'FSD', 'Content', 'Paks', 'FSD-WindowsNoEditor.pak')
EXE = os.path.join(GAME, 'FSD', 'Binaries', 'Win64', 'FSD-Win64-Shipping.exe')
