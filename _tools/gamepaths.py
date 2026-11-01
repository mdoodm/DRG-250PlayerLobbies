"""Where the Deep Rock Galactic install is.

Set DRG_GAME_DIR to the game folder (the one containing FSD.exe) if it is not
in the default Steam library.
"""
import os

GAME = os.environ.get('DRG_GAME_DIR',
                      r'C:\Program Files (x86)\Steam\steamapps\common\Deep Rock Galactic')
GAME_PAK = os.path.join(GAME, 'FSD', 'Content', 'Paks', 'FSD-WindowsNoEditor.pak')
EXE = os.path.join(GAME, 'FSD', 'Binaries', 'Win64', 'FSD-Win64-Shipping.exe')
