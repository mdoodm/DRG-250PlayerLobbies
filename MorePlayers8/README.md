# DRG-250PlayerLobbies: bigger lobbies for Deep Rock Galactic

Raises the lobby cap from 4 to up to 250 players (250 by default; the name dates from the 8-player version). It also continues the per-player enemy scaling up to 8 players, so a full lobby doesn't play like a 4-player game.
Built for DRG 1.40.158958 (UE 4.27, `FSD-WindowsNoEditor.pak` dated 2026-10-29).

**Alpha.** The 8-slot lobby is confirmed in game. Nothing above 8 slots has been tried in game. Games with 5 or more real players and the enemy scaling for 5–8 players have **not been tested in game yet**. Back up your saves before you try it.

## What it changes

### Lobby cap

DRG already has a lobby-size override built in. The native `UFSDGameInstance::GetMaxPublicConnections()` returns:
- `OverrideMaxPlayerCount` when it is above 0;
- otherwise the hard-coded default, 4.

These all read `GetMaxPublicConnections()`, so they all follow the override:
- the Steam session size (`NumPublicConnections`);
- the host's PreLogin "server full" check;
- the "lobby full" flag that the server browser shows.

The override can't be set from an ini: its console variable `d.OverrideMaxPlayerCount` is flagged as a cheat, and shipping builds ignore cheat variables in ini files. So this mod calls the setter from Blueprint.

**The engine's second cap, 16 players.** The host's PreLogin also asks the engine's `AGameSession::AtCapacity`, which answers "Server full." once the player count reaches `GameSession.MaxPlayers`. That is 16, from the engine's `BaseGame.ini`, and Blueprints can't change it. `AtCapacity` reads the console variable `net.MaxPlayersOverride` on every call, and when it is above 0 it replaces `MaxPlayers`. That variable is not a cheat variable and not read-only, so the mod sets it with an ordinary console command (`ExecuteConsoleCommand`, which works in the shipping game). Console variables belong to the whole process, so the value survives travel between the space rig and missions. The mod sets it for every lobby size, so with fewer than 16 players this check matches the lobby size too.

| Asset | Edit |
|---|---|
| `FSD/Content/Game/SpaceRig/BP_SpaceRig_GamemOde` | `ReceiveBeginPlay` now begins with `GetFSDGameInstance(self).SetOverrideMaxPlayerCount(N)` and `ExecuteConsoleCommand("net.MaxPlayersOverride N")`, then runs the original BeginPlay, so the space rig creates its session with N slots. Both values outlive the space rig (the first lives on the game instance, the second is a console variable), so they also apply in missions and Deep Dives. |
| `FSD/Content/UI/Menu_Tab/HUD_TabPlayerList_InteractableV2` | Re-creating the session from the TAB menu passed a literal `4`. It now passes N. |

N is the lobby size chosen at build time: 5 to 250, default 250. 250 is the most members a Steam lobby can hold. The file is still called `MorePlayers8_P.pak` whatever N is; the build prints the size it used.

### Enemy scaling (on by default)

The game's difficulty code reads every per-player value as `Data[min(players, 4) - 1]`. The clamp to 4 is in native code, so on its own a lobby of 5 or more gets the 4-player values. The mod works around the clamp: on the host, it copies the right value for the current player count into the 4-player slot, which is the slot the native code reads.

**5 to 8 players:** enemy count and toughness keep growing by the same step the game uses from 3 to 4 players, with two limits:
- **Proportional cap:** no value for N players goes above the 4-player value × N/4. Eight players bring twice the firepower of four, so nothing more than doubles. The cap applies in every mode, after `--step-scale`.
- **Enemy damage stays at the 4-player value.** More players don't make each hit hurt more. `--scale-damage` scales damage as well, under the same limits as toughness.

| Hazard 4 example | 1p | 2p | 3p | 4p | 5p | 6p | 7p | 8p |
|---|---|---|---|---|---|---|---|---|
| Enemy count | 0.75 | 0.75 | 1.15 | 1.35 | **1.55** | **1.75** | **1.95** | **2.15** |
| Enemy toughness (damage resistance) | 1.0 | 1.0 | 1.2 | 1.3 | **1.4** | **1.5** | **1.6** | **1.7** |
| Large-enemy toughness (XL resistance C) | 0.6 | 0.7 | 0.9 | 1.6 | **2.0** | **2.4** | **2.8** | **3.2** |
| Enemy damage | 2.0 | 2.15 | 2.3 | 2.5 | 2.5 | 2.5 | 2.5 | 2.5 |

Without the cap, XL resistance C would have kept growing by its 0.7 step from 3 to 4 players, reaching 4.4 at 8 players. The cap limits it to 1.6 × 8/4 = 3.2. These 5–8 player values are exactly the ones the 8-player build used, whatever the lobby size.

**More than 8 players:** growing in step with the player count would make big lobbies unplayable (and the game would spend its time spawning enemies), so beyond 8 players the values follow a gentler curve:
- by default the 8-player value × √(N/8): four times the players gives twice the 8-player value;
- then the proportional cap (4-player value × N/4) as above;
- then a hard ceiling: enemy count at most **4×** the 4-player value, toughness at most **2.5×** (`--count-max-mult`, `--resist-max-mult`);
- a value never drops below the 4-player value, and never drops when a player joins. Values that don't grow up to 8 players (small-enemy toughness, and enemy damage unless `--scale-damage`) stay flat.

`--count-curve log` grows more slowly than the square root; `--count-curve linear` keeps the 5–8 player step going (it still hits the ceilings). `--knee` moves the hand-over point from 8.

| Hazard 5 | 4p | 8p | 16p | 32p | 64p | 128p | 250p |
|---|---|---|---|---|---|---|---|
| Enemy count | 1.5 | 2.5 | 3.54 | 5.0 | 6.0 | 6.0 | 6.0 |
| Enemy toughness (damage resistance) | 1.5 | 1.9 | 2.69 | 3.75 | 3.75 | 3.75 | 3.75 |
| Large-enemy toughness (XL resistance) | 1.7 | 3.4 | 4.25 | 4.25 | 4.25 | 4.25 | 4.25 |
| Concurrent-enemy caps (`MaxActiveEnemies` / `MaxActiveSwarmers`) | 60 | 100 | 141 | 180 | 180 | 180 | 180 |

Hazard 5+ mutators that make enemies tougher or more numerous (for example Tough Enemies) multiply on top of these values, the same way they do with 4 players. Because of the proportional cap, the combined result for N players is still at most N/4 times the 4-player result.

- All per-player arrays in all 10 difficulty assets (Hazard 1–5, Deep Dives, tutorial) are covered. [VALUES.md](VALUES.md) has every table, for 1–8 players and a selection of larger lobbies.
- The concurrent-enemy caps (`MaxActiveEnemies` and `MaxActiveSwarmers`, both 60 in vanilla) are raised in proportion to the enemy count, so the extra enemies aren't cut off by the cap, up to a ceiling of **180** (`--max-active-cap 180`, or `--max-active-cap E,S` for separate ceilings). With 1–4 players the caps are left alone. The one exception: when the count drops from 5+ back to 4 or fewer, they are set back to their base value.
- **With 1–4 players the difficulty values are exactly vanilla.**
- **Host only:** the mission game mode only runs on the host.

How it works (P = the lobby size the pak was built for):

1. **Difficulty assets** (`GameElements/Difficulty/DFC_*`): each per-player array goes from 4 to P + 1 entries:
   - entries 1–4: vanilla;
   - entries 5 to P: values for 5 to P players;
   - entry P + 1: a backup of the vanilla 4-player value.

   The native code only reads the first four entries, so the longer arrays are otherwise harmless.
2. **Mission game mode** (`Game/BP_GameMode`): whenever the player count can change, it copies the right entry into the 4-player slot:
   - `slot4 = entry[min(N, P)]` for 5 or more players;
   - `slot4 = backup` for 4 or fewer.

   The copy runs:
   - at mission start;
   - while the cave generates;
   - on every player spawn, including late joiners;
   - after a player leaves.

   At mission end the vanilla values are restored, so nothing carries over into the next mission.
   If a game update ever replaces a difficulty asset with a shorter version, the code checks the length first and does nothing.

### UI and event fixes (on by default)

`fixes4.py` patches four Blueprints that assume at most 4 players. Each edit is an exact-match bytecode patch; if the code no longer looks as expected, the build stops. `--no-ui-fixes` leaves all four vanilla.

- **Space rig HUD (`UI_TeamDisplay`):** "Invite friends" was hidden once 4 players were in. It now stays until the lobby is full.
- **Mission complete screen (`SCREEN_MissionComplete_Regular`):** the character boxes stopped at 4. Now up to 8 are listed. With more than 4 the row is centred and drawn smaller (scale 3.8 / count, so 8 boxes are about half size), because the 400 px boxes would otherwise run off a 1920 px screen. Players beyond 8 aren't listed. 1–4 players look exactly as before.
- **End screen dwarves (`CharacterSelectionSwitcher.FindEndscreenActorPos`):** with 5+ players, dwarf 5 and above read past the 4 stand positions. They ended up at the map origin and the log filled with "Accessed None" errors. They now reuse the stands in turn (index modulo the number of stands), so they stand on top of dwarves 1–4.
- **Gravity salvage (`BP_GravitySalvage.SpawnTerminals`):** the terminal-count odds are interpolated between the solo and 4-player values with nothing to stop them going past the 4-player end (alpha = (n - 1) / 3). The player count is now clamped to 1–4, so 5+ players get the 4-player odds.

Still built for 4 and **not** fixed (cosmetic, no out-of-bounds reads found):
- the Deep Dive summary screen;
- the salvage/defend objective HUD (per-player rows);
- the server browser and top-bar player icons (`ITM_ServerList_Entry_PlayerIcons` has 4 icon widgets; the space rig top bar calls `SetNumPlayers(3, ...)`, and its loops are bounded by those 4 icons);
- the team icons on the space rig HUD (`UI_TeamDisplay` has 3 teammate slots).

### Spawning, extraction and event rewards

From reading the game's native code and Blueprints (untested in game):

- **Spawning works at any size.** When every player start is taken, the game picks a random occupied one and still spawns the dwarf. The drop pod has 4 starts and the space rig 8, so extra players arrive stacked and spread out once they can move. In the landing pod, players 5+ ride down on the same spot as player 1.
- **Escape pod: only dwarves inside the pod's box escape.** The pod still leaves on its timer, so nothing softlocks, but anyone outside the box is left behind. The vanilla box holds roughly 12–20 dwarves. Above 12 players, `spawnfix.py` widens the escape pod's boxes in proportion to the square root of the lobby size (about 24 × 14 m at 250). With 12 or fewer, nothing changes. This should be fine up to about 32 players; beyond that it's untested guesswork. `--no-spawn-fixes` leaves the pods vanilla.
- **Event rewards (Core Infuser and other machine events).** In vanilla the reward machine has 4 dispensers, and each one goes to the first player who uses it, so a fifth player gets nothing (no crash). `rewardfix.py` makes the host spawn one extra dispenser per player above 4 when the event starts, up to 28 extras (32 dispensers). They stand in two rings around the machine and face outward like the original 4: 8 slots about 2 m from the centre, between the originals, then 20 slots about 4.5 m out. When the event succeeds, the game activates the 4 originals first and an extra only when there are more players. Each client registers an activated extra with the machine itself, because the game's use check needs that. `--no-reward-fixes` leaves the machine vanilla. Limits:
  - The count is the number of players when the event starts. Anyone who joins later still competes for the dispensers that exist. With more than 32 players, the rest get nothing, as before.
  - The extras are spawned with "always spawn", so on uneven ground or near walls they can sit partly in rock or float a little.
  - Cosmetic: the machine's attention light and its "all finished" lights on clients only follow the original 4.
  - Clients need the same pak (DRG makes everyone install the host's required mods), because the client half of the fix runs on each player's machine.

## Install

The mod ships as one file, `MorePlayers8_P.pak`. Use one of these:

1. **Local mods folder (development location):** copy the pak to
   `...\steamapps\common\Deep Rock Galactic\FSD\Mods\MorePlayers8\MorePlayers8_P.pak`
   (one pak per folder). Start the game and check that the mod is enabled in **Esc → Modding**.
2. **mod.io:** upload the pak as a mod. Mark it as gameplay-affecting (Sandbox), not "Verified".

To uninstall, delete the pak, or its folder.

**Don't also install the standalone EnemyScaling8 mod.** The scaling it did is now inside this pak. Both paks replace the same files (`BP_GameMode` and the `DFC_*` assets), and the game uses only one copy of each. If both were built from the same game version with the same options, the copies are identical and the second pak just does nothing. If they were built differently, you can't easily tell which values are in effect. Remove `EnemyScaling8_P.pak`.

## Multiplayer notes

- **The host needs it for the cap and scaling.** The cap belongs to the host: the session size and the join check run on the host. Clients don't run the space-rig game mode, and the enemy scaling also runs only on the host. The event-reward fix also has a client half (see above), which works only if each player has the same pak.
- When a modded host lists their game, DRG shows it as modded. If the host has mods that DRG requires everyone to have, every player needs the same mods installed (through mod.io).
- Because the mod changes gameplay, DRG treats it as a **Sandbox** mod, and progression goes to the Sandbox save.
- The override is set when the host loads into the space rig. If you were already hosting before you installed the mod, return to the space rig once (start a new session).

## Known limits (read before playing with more than 4)

- **Not tested with 5+ players.** What has been confirmed in game is the lobby being created with 8 slots. Five or more real players joining and the 5–8 player enemy scaling have not been tested. Offline checks:
  - every function in every edited Blueprint decodes to exactly its stored sizes;
  - the export table matches the data;
  - every ubergraph entry point, jump target and latent-action resume offset in `BP_GameMode` was relocated consistently;
  - the extended difficulty arrays read back with the intended values;
  - the pak reads back byte-identical and passes the index/hash checks (`pakcheck`).

  Test with friends before relying on it.
- **UI built for 4.** Some widgets still have 4 slots; see "UI and event fixes" above for what is and isn't fixed. The fixes are checked offline only and are **untested in game**.
- **Large hordes:** on Hazard 5 the enemy count modifier is 1.5 with 4 players, 2.5 with 8 and 5.0 with 32; from about 47 players it stays at the ceiling of 6.0. Up to 180 enemies (and 180 swarmers) can be active at once, three times vanilla. That may cost performance; lower `--count-max-mult` or `--max-active-cap` if it does.
- Enemy count changes take effect at the next spawn or wave check after someone joins or leaves, not instantly.
- With 5+ players the concurrent-enemy caps are computed from the vanilla base (60), not from the current value. If something else changed the caps during the mission, that change is replaced while 5+ players are in.
- **Big lobbies are untested and alpha.** Nothing above 8 slots has been tried in game, not even creating the lobby. The Steam lobby limit is 250 members. Expect UI, performance and network problems well before that.
- **Host upload bandwidth.** Each client costs the host about 25 KB/s of upload, so 250 players need roughly 6 MB/s, about 50 Mbit/s, of upload on the host. 32 players need about 6.4 Mbit/s. A home connection will usually run out long before 250.
- **The engine's 16-player cap** is lifted through `net.MaxPlayersOverride` (see Lobby cap). Another mod, or someone typing in the console, that sets that variable to a lower value brings the cap back down.
- Movie mode (a dev feature) caps the lobby at 5 in native code. It doesn't affect normal play.
- **Game updates:** if Ghost Ship changes any of the edited assets, remove the pak and rebuild it (below). Otherwise you'd load outdated copies of the game modes and difficulty settings. If the build no longer recognises an asset, it stops with a message saying the game has probably been updated.
- The mod conflicts with any other mod that also replaces `BP_SpaceRig_GamemOde`, `HUD_TabPlayerList_InteractableV2`, `BP_GameMode` or a `DFC_*` difficulty asset. With `--no-enemy-scaling`, only the first two matter. The UI fixes also replace `UI_TeamDisplay`, `SCREEN_MissionComplete_Regular`, `CharacterSelectionSwitcher` and `BP_GravitySalvage` (unless `--no-ui-fixes`), above 12 players `BP_DropPod_Escape_Base` (unless `--no-spawn-fixes`), and `BP_RewardFrame` and `BP_RewardDispenser` (unless `--no-reward-fixes`).

## Rebuild / change the number / tune the scaling

The pak is built from your own installed game files:

```
cd MorePlayers8\_src
py -I build.py 8                      # 8 players, enemy scaling with default settings
py -I build.py 16                     # 16-player lobby (5-250 allowed)
py -I build.py                        # 250-player lobby (the default) + enemy scaling
py -I build.py --no-enemy-scaling     # lobby cap only; BP_GameMode and difficulty stay vanilla
py -I build.py --no-ui-fixes          # leave the 4-player UI/event assets vanilla (fixes4.py)
py -I build.py --arrays count         # scale only enemy numbers, leave toughness/damage vanilla
py -I build.py --step-scale 0.5       # half the per-player step beyond 4
py -I build.py --mode ratio           # grow by the 3p->4p ratio instead of the difference (still capped)
py -I build.py --mode flat            # 5-8 players use the 4p values (vanilla behaviour)
py -I build.py --no-caps              # don't touch the concurrent-enemy caps
py -I build.py --scale-damage         # extrapolate enemy damage too (default: 4p value for 5-8)
py -I build.py --no-proportional-cap  # allow values above 4p value x N/4
py -I build.py --count-curve log      # gentler growth beyond 8 players (default sqrt)
py -I build.py --count-max-mult 3 --resist-max-mult 2  # lower ceilings for big lobbies (default 4 and 2.5)
py -I build.py --max-active-cap 120,180  # ceilings for MaxActiveEnemies,MaxActiveSwarmers (default 180)
```

`--no-proportional-cap --scale-damage` gives the same difficulty values for 5–8 players as the old standalone EnemyScaling8.

`--arrays` takes a comma list of `count`, `resist`, `small`, `xl` and `damage`.

`build.py` does the following:
1. extracts the original assets from `FSD-WindowsNoEditor.pak` into `_src\extract`;
2. patches the lobby-cap assets, the enemy-scaling assets (`enemyscaling.py`) unless `--no-enemy-scaling` is given, and the UI/event fixes (`fixes4.py`) unless `--no-ui-fixes` is given, writing the results to `_src\staging`;
3. checks that every export parses and every function's bytecode decodes to its stored sizes, and checks the inserted enemy-scaling code;
4. packs everything into `..\MorePlayers8_P.pak`, reads the pak back to compare, and runs `pakcheck`;
5. with enemy scaling on, rewrites `..\VALUES.md`.

Shared tools are in the repo's `_tools` folder (`..\..\_tools` from `_src`): `upak.py` (pak I/O), `pakcheck.py` (validation), `uasset.py` (package parser) and `gamepaths.py` (game location; set `DRG_GAME_DIR` to override).

`_src` contents:
- `build.py`: the build (lobby cap) and the command line.
- `enemyscaling.py`: the enemy-scaling patch (formerly the EnemyScaling8 mod).
- `kismet.py`: Blueprint bytecode disassembler.
- `asm.py`, `scriptpatch.py`: bytecode assembler, and insertion into existing functions with offset relocation.
- `pkgwriter.py`: header rebuild (adds names and imports, resizes exports, preload dependencies).
- `research\`: the exe and asset analysis scripts used to find the lobby cap and the native difficulty fields. They aren't needed for the build.

Rebuild after any game update that changes these assets.

`_src\staging` and the pak contain modified copies of Ghost Ship's cooked assets. Share them only the way DRG mods are normally shared (mod.io), not as loose files.
