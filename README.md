# DRG-MorePlayers8

Raises the lobby cap from 4 to 8 players and continues the enemy scaling past 4 players. Only the host needs it.

**Status (alpha):** The 8-slot lobby is confirmed in game. Nobody has tested it yet with 5 or more players actually joining. The enemy scaling for 5–8 players is also untested in game.

Full details, install steps and how it works: [MorePlayers8/README.md](MorePlayers8/README.md).
The per-difficulty values are in [MorePlayers8/VALUES.md](MorePlayers8/VALUES.md).

## Build

The pak is generated from your own Deep Rock Galactic install. This repo contains no game files.
It needs Python 3 only, with no extra packages.

```
cd MorePlayers8/_src
py -I build.py                       # 8 players + enemy scaling (default)
py -I build.py --no-enemy-scaling    # lobby cap only
```

The output is one file, `MorePlayers8/MorePlayers8_P.pak`. If the game isn't in the default Steam library, set `DRG_GAME_DIR` to the game folder.
`_tools/` holds the stdlib-only pak and asset readers/writers the build uses.

The enemy scaling used to be a separate mod, EnemyScaling8. It is now built into this pak, so don't install the standalone `EnemyScaling8_P.pak` alongside it.

Built with AI assistance (Claude).
