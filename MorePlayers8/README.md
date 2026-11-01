# MorePlayers8: 8-player lobbies for Deep Rock Galactic

Raises the lobby cap from 4 to 8 players.
Built for DRG 1.40.158958 (UE 4.27, `FSD-WindowsNoEditor.pak` dated 2026-10-29).

## What it changes

DRG already has a lobby-size override built in. The native `UFSDGameInstance::GetMaxPublicConnections()` returns:
- `OverrideMaxPlayerCount` when it is above 0;
- otherwise the hard-coded default, 4.

These all read `GetMaxPublicConnections()`, so they all follow the override:
- the Steam session size (`NumPublicConnections`);
- the host's PreLogin "server full" check;
- the "lobby full" flag that the server browser shows.

The override can't be set from an ini: its console variable `d.OverrideMaxPlayerCount` is flagged as a cheat, and shipping builds ignore cheat variables in ini files. So this mod calls the setter from Blueprint.

The pak contains two edited copies of game assets:

| Asset | Edit |
|---|---|
| `FSD/Content/Game/SpaceRig/BP_SpaceRig_GamemOde` | `ReceiveBeginPlay` now begins with `GetFSDGameInstance(self).SetOverrideMaxPlayerCount(8)`, then runs the original BeginPlay, so the space rig creates its session with 8 slots. The value lives on the game instance, so it also applies in missions and Deep Dives. |
| `FSD/Content/UI/Menu_Tab/HUD_TabPlayerList_InteractableV2` | Re-creating the session from the TAB menu passed a literal `4`. It now passes `8`. |

Nothing else is touched: no enemy, weapon, difficulty or save data.

## Install

The mod ships as one file, `MorePlayers8_P.pak`. Use one of these:

1. **Local mods folder (development location):** copy the pak to
   `...\steamapps\common\Deep Rock Galactic\FSD\Mods\MorePlayers8\MorePlayers8_P.pak`
   (one pak per folder). Start the game and check that the mod is enabled in **Esc → Modding**.
2. **mod.io:** upload the pak as a mod. Mark it as gameplay-affecting (Sandbox), not "Verified".

To uninstall, delete the pak, or its folder.

## Multiplayer notes

- **Only the host needs it.** The cap belongs to the host: the session size and the join check run on the host. Clients don't run the space-rig game mode, so the mod does nothing on a client.
- When a modded host lists their game, DRG shows it as modded. If the host has mods that DRG requires everyone to have, every player needs the same mods installed (through mod.io).
- Because the mod changes gameplay, DRG treats it as a **Sandbox** mod, and progression goes to the Sandbox save.
- The override is set when the host loads into the space rig. If you were already hosting before you installed the mod, return to the space rig once (start a new session).

## Known limits (read before playing 8-player)

- **Enemy scaling stops at 4 players.** The native difficulty code indexes the per-player-count arrays (`EnemyCountModifier`, the resistance and damage arrays in `DFC_*`) as `[min(PlayerCount, 4) - 1]`. With 5–8 players you get the 4-player values, so games are easier with more players. Extending the arrays in data would do nothing, because the clamp is a literal in native code, so the mod doesn't try.
- **UI built for 4.** The server browser draws at most 4 player icons. Other HUD and end-of-mission widgets were designed for 4, and players 5–8 may be missing from some of them. This is cosmetic, but **untested**.
- **Not tested in game yet.** Testing so far was offline only:
  - every function in both edited Blueprints decodes to exactly its stored sizes;
  - the export table matches the data;
  - the pak reads back byte-identical and passes the index/hash checks.

  Test with friends before relying on it.
- Movie mode (a dev feature) caps the lobby at 5 in native code. It doesn't affect normal play.
- **Game updates:** if Ghost Ship changes either asset, remove the pak and rebuild it (below). Otherwise you'd load an outdated copy of the space-rig game mode.
- The mod conflicts with any other mod that also replaces `BP_SpaceRig_GamemOde` or `HUD_TabPlayerList_InteractableV2`.

## Rebuild / change the number

The pak is built from your own installed game files:

```
cd MorePlayers8\_src
py -I build.py 8        # or 6, 10, ...
```

`build.py` does the following:
1. extracts the two original assets from `FSD-WindowsNoEditor.pak` into `C:\Users\Admin\drg-extract\mp`;
2. patches them, writing the results to `_src\staging`;
3. checks that every export parses and every function's bytecode decodes to its stored sizes;
4. packs the files into `..\MorePlayers8_P.pak` and reads the pak back to compare.

Shared tools: `DRG-Mods\_tools\upak.py` (pak I/O) and `pakcheck.py` (validation).

`_src` contents:
- `mp_uasset.py`: package parser.
- `kismet.py`: Blueprint bytecode disassembler.
- `pkgwriter.py`: header rebuild (adds names and imports, resizes exports, preload dependencies).
- `pe.py`, `findexec.py`, `hexd.py`, `callfind.py`, `leafind.py`, `exestrings.py`: the exe analysis used to find the cap.

`_src\staging` and the pak contain modified copies of Ghost Ship's cooked assets. Share them only the way DRG mods are normally shared (mod.io), not as loose files.
