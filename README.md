# DRG-MorePlayers8

Raises the lobby cap from 4 to 8 players (host only).

**Status:** Confirmed in game: the lobby is created with 8 slots. Not yet tested with 5+ players actually joining.

Full details, install steps and how it works: [MorePlayers8/README.md](MorePlayers8/README.md).

## Build

The pak is generated from your own Deep Rock Galactic install. This repo contains no game files.
It needs Python 3 only, with no extra packages.

```
cd MorePlayers8/_src
py -I build.py
```

The output is `MorePlayers8/MorePlayers8_P.pak`. If the game isn't in the default Steam library, set `DRG_GAME_DIR` to the game folder.
`_tools/` holds the stdlib-only pak and asset readers/writers the build uses.

Built with AI assistance (Claude).
