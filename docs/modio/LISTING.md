# mod.io listing: copy and paste

Everything needed to publish on https://mod.io/g/drg. Uploading needs your mod.io account.

## Settings

| Field | Value |
|---|---|
| Name | 250 Player Lobbies |
| URL name | 250-player-lobbies |
| Logo | `docs/images/modio-logo.png` (1280×720) |
| File | `dist/250PlayerLobbies_P.pak` from `py -I tools/package.py` (or the 8-player pak for a testing build) |
| Version | 0.1.1-alpha |
| Approval category | **Sandbox** (changes gameplay). Not "Verified". |
| Required by all players | Yes (DRG installs the host's mods for everyone) |
| Homepage | https://github.com/mdoodm/DRG-250PlayerLobbies |

## Summary (250 characters max)

> Raises the lobby cap from 4 to up to 250 players and keeps enemy scaling growing past 4, so a big lobby doesn't play like a 4-player game. UI, escape pod and event-reward fixes for 5+ players. Alpha: 5+ player games are untested.

## Description

**Bring the whole crew.** 250 Player Lobbies raises the lobby cap from 4 to up to 250 players (Steam's lobby limit), and lifts the engine's own 16-player cap.

**What it does**
- **Bigger lobbies.** The session, the server browser and the "server full" check all follow the new size.
- **Enemy scaling past 4.** Enemy count and toughness keep growing for 5+ players, capped at the 4-player value × players/4. Beyond 8 players growth slows, with hard ceilings. Enemy damage stays at the 4-player value. With 1–4 players everything is exactly vanilla.
- **Concurrent-enemy caps raised** with the enemy count, up to 180.
- **Fixes for 5+ players:** Invite Friends stays visible until the lobby is full; the mission complete screen lists up to 8 dwarves; end-screen dwarves 5+ no longer appear at the map origin; gravity salvage odds stay in range; the escape pod is enlarged above 12 players; one extra event-reward dispenser per player above 4.

**Alpha.** The 8-slot lobby is confirmed in game. Games with 5 or more real players, and anything above 8 slots, have not been tested yet. Back up your saves.

**Notes**
- The host needs it for the lobby cap and enemy scaling. Every player needs it for the event-reward fix.
- Don't also use the old EnemyScaling8 or MorePlayers8 mods: they replace the same files.
- Each player costs the host about 25 KB/s of upload. Expect about 32 players at most on a home connection.

Full details, build options and source: https://github.com/mdoodm/DRG-250PlayerLobbies

Unofficial fan mod. Not affiliated with Ghost Ship Games.

## Changelog (for the file upload)

> 0.1.1-alpha: renamed from MorePlayers8. No gameplay changes.
