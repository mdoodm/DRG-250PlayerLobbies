<h1 align="center"><img src="docs/images/banner.png" alt="DRG: 250 Player Lobbies" width="100%"></h1>

<p align="center">
  <strong>Bring the whole crew. Rock and Stone, times sixty-two.</strong><br>
  A fan-made mod for <a href="https://www.deeprockgalactic.com/"><em>Deep Rock Galactic</em></a> that raises the lobby cap from 4 to up to 250 players, and keeps the enemy scaling growing so a full lobby doesn't play like a 4-player game.
</p>

<p align="center">
  <a href="../../releases"><img alt="Latest release" src="https://img.shields.io/github/v/release/mdoodm/DRG-250PlayerLobbies?include_prereleases&label=release&color=e8a23a"></a>
  <a href="../../releases"><img alt="Downloads" src="https://img.shields.io/github/downloads/mdoodm/DRG-250PlayerLobbies/total?color=d9677a"></a>
  <img alt="Status: alpha" src="https://img.shields.io/badge/status-alpha-e8a23a">
  <img alt="DRG build CL-172636" src="https://img.shields.io/badge/DRG-CL--172636-d9677a">
  <img alt="Unreal Engine 4.27" src="https://img.shields.io/badge/engine-UE%204.27-5b7fa8">
  <img alt="Python 3, standard library only" src="https://img.shields.io/badge/build-Python%203%20%C2%B7%20stdlib%20only-6a5acd">
  <img alt="Host only" src="https://img.shields.io/badge/needs%20it-host%20only-3a9d7a">
  <a href="LICENSE"><img alt="MIT License" src="https://img.shields.io/badge/license-MIT-3a9d7a"></a>
</p>

<p align="center">
  <a href="../../releases"><strong>⬇ Download</strong></a>
  &nbsp;·&nbsp;
  <a href="#quick-start"><strong>⛏ Quick start</strong></a>
  &nbsp;·&nbsp;
  <a href="#features">Features</a>
  &nbsp;·&nbsp;
  <a href="#build-options">Build options</a>
  &nbsp;·&nbsp;
  <a href="#known-limitations">Known limitations</a>
  &nbsp;·&nbsp;
  <a href="250PlayerLobbies/VALUES.md">Difficulty values</a>
  &nbsp;·&nbsp;
  <a href="../../issues">Report a problem</a>
</p>

> [!WARNING]
> **Alpha.** The 8-slot lobby is confirmed in game. Nothing above 8 slots has been tried in game, and games with 5 or more real players (and the 5–8 player enemy scaling) **have not been tested yet**. Back up your saves before trying it.

> [!IMPORTANT]
> **Unofficial fan mod.** Not affiliated with, endorsed by, or supported by Ghost Ship Games. *Deep Rock Galactic* and all related names and content belong to Ghost Ship Games. You need your own copy of the game. This repository holds only original mod code: the pak is generated from **your own** install, and no game files are included.

---

## Why this mod?

Deep Rock Galactic caps every lobby at 4 dwarves. The game already has a built-in override for that cap, but it's flagged as a cheat, so you can't set it from an ini. And even with the override on, the difficulty code clamps every per-player value to the 4-player one, so a lobby of 8 faces the same horde as a lobby of 4.

**250 Player Lobbies** turns on the override, lifts the engine's own 16-player cap, and extends the enemy scaling past 4 players with sensible limits. Only the host needs it.

## Features

| | Feature | What you get |
| :---: | --- | --- |
| 👥 | **Bigger lobbies** | The session is created with N slots (5–250, default 250, the Steam lobby limit). The server browser, the "server full" check and re-creating the session from the TAB menu all follow it. |
| 🚪 | **No 16-player wall** | The engine's own `GameSession.MaxPlayers` cap of 16 is lifted with `net.MaxPlayersOverride`, which survives travel between the space rig and missions. |
| 🐛 | **Enemy scaling past 4** | Enemy count and toughness keep growing for 5+ players, capped at the 4-player value × N/4. Enemy damage stays at the 4-player value by default. Beyond 8 players growth slows to a square-root curve with hard ceilings. |
| 🎯 | **Concurrent-enemy caps raised** | `MaxActiveEnemies` and `MaxActiveSwarmers` grow with the enemy count, up to 180 (vanilla 60), so extra enemies aren't cut off. |
| 🖥️ | **UI fixes** | "Invite friends" stays visible until the lobby is full. The mission complete screen lists up to 8 dwarves. End-screen dwarves 5+ no longer end up at the map origin. Gravity salvage terminal odds no longer run past the 4-player end. |
| 🚀 | **Escape pod widened** | Above 12 players the escape pod's boxes grow so everyone fits inside. |
| 🎁 | **Event rewards for everyone** | One extra reward dispenser per player above 4 at Core Infuser and other machine events, up to 32 in total. |
| 🧮 | **Vanilla at 1–4 players** | With 4 or fewer players, every difficulty value is exactly vanilla. |

Every feature after the lobby cap can be switched off or tuned at [build time](#build-options).

---

## Quick start

**You need:** *Deep Rock Galactic* on Steam (built against build CL-172636, game files dated 2026-12-18). To build the pak yourself you also need **Python 3**, with no extra packages.

1. **Get the pak.** Download `250PlayerLobbies_8players_P.pak` (8 players, recommended for testing) or `250PlayerLobbies_P.pak` (250) from the [releases](../../releases), and skip to step 2. Or **build it** from your own game files, which also works after a game update:
   ```
   cd 250PlayerLobbies/_src
   py -I build.py          # 250-player lobby (the default) + enemy scaling
   py -I build.py 8        # 8-player lobby + enemy scaling
   ```
   The output is `250PlayerLobbies/250PlayerLobbies_P.pak`. The build finds the game in any Steam library on Windows or Linux (native or Flatpak Steam); if it doesn't, set `DRG_GAME_DIR` to the game folder. On Linux, use `python3` instead of `py`.
2. **Install it.** Copy the pak to
   ```
   ...\steamapps\common\Deep Rock Galactic\FSD\Mods\250PlayerLobbies\250PlayerLobbies_P.pak
   ```
   (one pak per folder).
3. **Enable it.** Start the game and check that the mod is enabled in **Esc → Modding**.
4. **Host.** Load into the space rig. If you were already hosting before installing, start a new session so the new cap applies.

> [!TIP]
> **Sharing with friends:** upload the pak to mod.io and mark it as gameplay-affecting (**Sandbox**), not "Verified". DRG makes every player install the host's required mods.

> [!CAUTION]
> **Don't also install the standalone EnemyScaling8 mod.** Its scaling is built into this pak. Both replace `BP_GameMode` and the `DFC_*` difficulty assets, and the game only uses one copy of each, so you can't easily tell which values are in effect. Remove `EnemyScaling8_P.pak`.

<details>
<summary><strong>What the Mods folder looks like afterwards</strong></summary>

```
Deep Rock Galactic/
└─ FSD/
   └─ Mods/
      └─ 250PlayerLobbies/
         └─ 250PlayerLobbies_P.pak   ← the mod
```

</details>

## Multiplayer notes

- **The host needs it for the cap and scaling.** The session size, the join check and the enemy scaling all run on the host.
- **Clients need it for the event-reward fix.** That fix has a client half, so it only works when every player has the same pak.
- DRG lists a modded host's game as modded, and treats this mod as **Sandbox**: progression goes to the Sandbox save.

## Enemy scaling at a glance

**5 to 8 players** keep growing by the game's own 3→4 player step, capped at the 4-player value × N/4:

| Hazard 4 | 1p | 2p | 3p | 4p | 5p | 6p | 7p | 8p |
|---|---|---|---|---|---|---|---|---|
| Enemy count | 0.75 | 0.75 | 1.15 | 1.35 | **1.55** | **1.75** | **1.95** | **2.15** |
| Enemy toughness | 1.0 | 1.0 | 1.2 | 1.3 | **1.4** | **1.5** | **1.6** | **1.7** |
| Large-enemy toughness (XL resistance C) | 0.6 | 0.7 | 0.9 | 1.6 | **2.0** | **2.4** | **2.8** | **3.2** |
| Enemy damage | 2.0 | 2.15 | 2.3 | 2.5 | 2.5 | 2.5 | 2.5 | 2.5 |

**More than 8 players** follow a gentler curve: the 8-player value × √(N/8), then the proportional cap, then hard ceilings (count at most **4×**, toughness at most **2.5×** the 4-player value). Values never drop when a player joins.

| Hazard 5 | 4p | 8p | 16p | 32p | 64p | 128p | 250p |
|---|---|---|---|---|---|---|---|
| Enemy count | 1.5 | 2.5 | 3.54 | 5.0 | 6.0 | 6.0 | 6.0 |
| Enemy toughness | 1.5 | 1.9 | 2.69 | 3.75 | 3.75 | 3.75 | 3.75 |
| Large-enemy toughness (XL resistance) | 1.7 | 3.4 | 4.25 | 4.25 | 4.25 | 4.25 | 4.25 |
| `MaxActiveEnemies` / `MaxActiveSwarmers` | 60 | 100 | 141 | 180 | 180 | 180 | 180 |

Hazard 5+ mutators like Tough Enemies multiply on top, as they do with 4 players. All 10 difficulty assets (Hazard 1–5, Deep Dives, tutorial) are covered. **[VALUES.md](250PlayerLobbies/VALUES.md)** has every table.

## Build options

```
py -I build.py 16                     # 16-player lobby (5-250 allowed)
py -I build.py --no-enemy-scaling     # lobby cap only; BP_GameMode and difficulty stay vanilla
py -I build.py --no-ui-fixes          # leave the 4-player UI/event assets vanilla
py -I build.py --no-spawn-fixes       # leave the escape pod vanilla
py -I build.py --no-reward-fixes      # leave the event reward machine vanilla
py -I build.py --arrays count         # scale only enemy numbers (comma list: count,resist,small,xl,damage)
py -I build.py --step-scale 0.5       # half the per-player step beyond 4
py -I build.py --mode ratio           # grow by the 3p->4p ratio instead of the difference (still capped)
py -I build.py --mode flat            # 5+ players use the 4p values (vanilla behaviour)
py -I build.py --no-caps              # don't touch the concurrent-enemy caps
py -I build.py --scale-damage         # extrapolate enemy damage too
py -I build.py --no-proportional-cap  # allow values above 4p value x N/4
py -I build.py --count-curve log      # gentler growth beyond 8 players (default sqrt; also linear)
py -I build.py --knee 12              # move the hand-over to the gentler curve (default 8)
py -I build.py --count-max-mult 3 --resist-max-mult 2   # lower ceilings (default 4 and 2.5)
py -I build.py --max-active-cap 120,180                 # MaxActiveEnemies,MaxActiveSwarmers ceilings (default 180)
```

`--no-proportional-cap --scale-damage` gives the same 5–8 player values as the old standalone EnemyScaling8.

## Known limitations

- **Not tested with 5+ players.** Only the 8-slot lobby being created is confirmed in game. Test with friends before relying on it.
- **Big lobbies are untested.** Nothing above 8 slots has been tried, not even creating the lobby. Expect UI, performance and network problems well before 250.
- **Host upload bandwidth.** Each client costs the host about 25 KB/s: about 6.4 Mbit/s at 32 players, about 50 Mbit/s at 250. A home connection usually runs out long before 250.
- **Large hordes.** On Hazard 5 the enemy count hits its ceiling of 6.0 from about 47 players, and up to 180 enemies plus 180 swarmers can be active, three times vanilla. Lower `--count-max-mult` or `--max-active-cap` if performance suffers.
- **UI built for 4.** Still not fixed (cosmetic): the Deep Dive summary screen, the salvage/defend objective HUD rows, the server browser and top-bar player icons (4 slots), and the space rig team icons (3 teammate slots). The mission complete screen lists at most 8.
- **Event rewards.** Dispensers are counted when the event starts; late joiners share what exists, and beyond 32 players the rest get nothing. Extras can clip into rock on uneven ground.
- Enemy count changes apply at the next spawn or wave check after someone joins or leaves.
- With 5+ players the concurrent-enemy caps are computed from the vanilla base (60), replacing anything else that changed them during the mission.
- Another mod, or the console, setting `net.MaxPlayersOverride` lower brings the 16-player cap back.
- Movie mode (a dev feature) caps the lobby at 5 in native code. Normal play is unaffected.
- **Game updates:** run `py -I tools/check_update.py` after a DRG patch. It says in under a second whether any asset the mod replaces has changed. If so, remove the pak and rebuild. If the build no longer recognises an asset it stops with a message saying so.

<details>
<summary><strong>Mod conflicts</strong></summary>

This mod conflicts with any other mod that replaces:

- always: `BP_SpaceRig_GamemOde`, `HUD_TabPlayerList_InteractableV2`;
- with enemy scaling (default): `BP_GameMode` and the `DFC_*` difficulty assets;
- with UI fixes (default): `UI_TeamDisplay`, `SCREEN_MissionComplete_Regular`, `CharacterSelectionSwitcher`, `BP_GravitySalvage`;
- above 12 players with spawn fixes (default): `BP_DropPod_Escape_Base`;
- with reward fixes (default): `BP_RewardFrame`, `BP_RewardDispenser`.

</details>

## Uninstalling

Delete `250PlayerLobbies_P.pak`, or its `250PlayerLobbies` folder. The next session you host goes back to 4 slots.

## Reporting a problem

Found a bug? [Open an issue](../../issues) and include:

- the lobby size the pak was built for (the build prints it) and the build options you used;
- `%LOCALAPPDATA%\FSD\Saved\Logs\FSD.log`;
- what you were doing and how many players were in.

See the [changelog](CHANGELOG.md) for what changed in each release.

---

## For developers

### Building

The build needs only Python 3 and your own DRG install. `build.py`:

1. extracts the original assets from `FSD-WindowsNoEditor.pak` into `_src/extract`;
2. patches the lobby-cap assets, plus enemy scaling (`enemyscaling.py`), UI fixes (`fixes4.py`), spawn fixes (`spawnfix.py`) and reward fixes (`rewardfix.py`) unless switched off, writing the results to `_src/staging`;
3. checks that every export parses, every function's bytecode decodes to its stored sizes, and the inserted code is right;
4. packs everything into `../250PlayerLobbies_P.pak`, reads it back to compare, and runs `pakcheck`;
5. with enemy scaling on, rewrites `../VALUES.md`.

### Release files

`py -I tools/package.py` builds the 8-player and 250-player paks into `dist/`, with `SHA256SUMS.txt` and `RELEASE_NOTES.md` (taken from the top section of the [changelog](CHANGELOG.md)). After a release build, `py -I tools/check_update.py --record` saves the game fingerprint. The mod.io listing text is in [docs/modio/LISTING.md](docs/modio/LISTING.md).

<details>
<summary><strong>Repository layout</strong></summary>

```
_tools/                    shared stdlib-only pak and asset tools
├─ upak.py                 pak read/write
├─ pakcheck.py             pak index/hash validation
├─ uasset.py               package parser
└─ gamepaths.py            finds the game in any Steam library (override with DRG_GAME_DIR)
250PlayerLobbies/
├─ VALUES.md               generated difficulty tables
└─ _src/
   ├─ build.py             the build (lobby cap) and command line
   ├─ enemyscaling.py      enemy-scaling patch (formerly EnemyScaling8)
   ├─ fixes4.py            UI/event fixes for 5+ players
   ├─ spawnfix.py          escape pod widening
   ├─ rewardfix.py         extra event reward dispensers
   ├─ kismet.py            Blueprint bytecode disassembler
   ├─ asm.py, scriptpatch.py  bytecode assembler and insertion with offset relocation
   ├─ pkgwriter.py, ustruct.py  header rebuild (names, imports, export sizes, preload deps)
   ├─ tests/               offline regression tests
   └─ research/            exe and asset analysis used to find the caps (not needed to build)
tools/
├─ package.py              builds the release files into dist/
├─ check_update.py         tells you whether a game update changed anything the mod replaces
├─ game_build.json         fingerprint of the game build the mod was last built against
└─ make_banner.py          draws the banner, social preview and mod.io logo (Pillow)
```

</details>

### How it works

<details>
<summary><strong>Lobby cap</strong></summary>

DRG already has a lobby-size override built in. The native `UFSDGameInstance::GetMaxPublicConnections()` returns `OverrideMaxPlayerCount` when it's above 0, otherwise the hard-coded 4. The Steam session size (`NumPublicConnections`), the host's PreLogin "server full" check and the server browser's "lobby full" flag all read it.

The override can't be set from an ini: its console variable `d.OverrideMaxPlayerCount` is flagged as a cheat, and shipping builds ignore cheat variables in ini files. So the mod calls the setter from Blueprint.

**The engine's second cap, 16 players.** PreLogin also asks the engine's `AGameSession::AtCapacity`, which answers "Server full." once the player count reaches `GameSession.MaxPlayers` (16, from `BaseGame.ini`, not reachable from Blueprint). `AtCapacity` reads `net.MaxPlayersOverride` on every call, and when it's above 0 it replaces `MaxPlayers`. That variable is neither a cheat nor read-only, so the mod sets it with `ExecuteConsoleCommand`, which works in the shipping game. Console variables belong to the process, so the value survives travel. It's set for every lobby size, so below 16 this check matches the lobby size too.

| Asset | Edit |
|---|---|
| `FSD/Content/Game/SpaceRig/BP_SpaceRig_GamemOde` | `ReceiveBeginPlay` now begins with `GetFSDGameInstance(self).SetOverrideMaxPlayerCount(N)` and `ExecuteConsoleCommand("net.MaxPlayersOverride N")`, then runs the original BeginPlay. Both values outlive the space rig, so they also apply in missions and Deep Dives. |
| `FSD/Content/UI/Menu_Tab/HUD_TabPlayerList_InteractableV2` | Re-creating the session from the TAB menu passed a literal `4`. It now passes N. |

</details>

<details>
<summary><strong>Enemy scaling</strong></summary>

The game reads every per-player difficulty value as `Data[min(players, 4) - 1]`. The clamp is native, so the mod works around it: on the host, it copies the right value for the current player count into the 4-player slot, which is the slot native code reads. P below is the lobby size the pak was built for.

1. **Difficulty assets** (`GameElements/Difficulty/DFC_*`): each per-player array grows from 4 to P + 1 entries: entries 1–4 vanilla, 5 to P the values for 5 to P players, and P + 1 a backup of the vanilla 4-player value. Native code reads only the first four, so the longer arrays are otherwise harmless.
2. **Mission game mode** (`Game/BP_GameMode`): whenever the player count can change (mission start, cave generation, every player spawn including late joiners, after a player leaves) it sets `slot4 = entry[min(N, P)]` for 5+ players or `slot4 = backup` for 4 or fewer. At mission end the vanilla values are restored. If a game update ships a shorter difficulty asset, the length check makes it do nothing.

The concurrent-enemy caps are raised in proportion to the enemy count, up to the ceiling. With 1–4 players they're left alone, except when the count drops from 5+ back to 4, when they're reset to base. The mission game mode only runs on the host.

</details>

<details>
<summary><strong>UI and event fixes</strong></summary>

`fixes4.py` patches four Blueprints that assume at most 4 players. Each edit is an exact-match bytecode patch; if the code no longer looks as expected, the build stops.

- **`UI_TeamDisplay`:** "Invite friends" was hidden once 4 players were in. It now stays until the lobby is full.
- **`SCREEN_MissionComplete_Regular`:** the character boxes stopped at 4. Up to 8 are now listed; with more than 4 the row is centred and drawn smaller (scale 3.8 / count), because the 400 px boxes would otherwise run off a 1920 px screen. 1–4 players look as before.
- **`CharacterSelectionSwitcher.FindEndscreenActorPos`:** dwarves 5+ read past the 4 stand positions, ended up at the map origin and filled the log with "Accessed None". They now reuse the stands in turn (index modulo stand count).
- **`BP_GravitySalvage.SpawnTerminals`:** terminal-count odds were interpolated with alpha = (n − 1) / 3 and nothing stopping them past the 4-player end. The player count is now clamped to 1–4.

</details>

<details>
<summary><strong>Spawning, extraction and event rewards</strong></summary>

From reading the game's native code and Blueprints (untested in game):

- **Spawning works at any size.** When every player start is taken, the game picks a random occupied one and still spawns the dwarf. The drop pod has 4 starts and the space rig 8, so extra players arrive stacked and spread out once they can move.
- **Escape pod: only dwarves inside the pod's box escape.** The pod still leaves on its timer, so nothing softlocks, but anyone outside is left behind. The vanilla box holds roughly 12–20 dwarves. Above 12 players `spawnfix.py` widens the boxes in proportion to √(lobby size), about 24 × 14 m at 250. It should be fine up to about 32 players; beyond that it's guesswork.
- **Event rewards.** The vanilla reward machine has 4 dispensers, each claimed by the first player to use it. `rewardfix.py` makes the host spawn one extra per player above 4 when the event starts, up to 28 extras, in two outward-facing rings (8 slots at about 2 m, 20 at about 4.5 m). On success the 4 originals activate first. Each client registers activated extras with the machine itself, because the game's use check needs that. Cosmetic: the machine's attention and "all finished" lights on clients only follow the original 4.

</details>

<details>
<summary><strong>Offline checks</strong></summary>

Every build verifies that:

- every function in every edited Blueprint decodes to exactly its stored sizes;
- the export table matches the data;
- every ubergraph entry point, jump target and latent-action resume offset in `BP_GameMode` was relocated consistently;
- the extended difficulty arrays read back with the intended values;
- the pak reads back byte-identical and passes the index/hash checks (`pakcheck`).

</details>

---

## Credits

- **Deep Rock Galactic** by [Ghost Ship Games](https://www.ghostship.dk/). Rock and Stone. If you enjoy the game, please support the developers.
- Assisted with AI tools.

## License

The mod's source code is released under the [MIT License](LICENSE). This covers **only** the original code in this repository.

## Legal

`_src/staging` and the built pak contain modified copies of Ghost Ship's cooked assets. Share them only the way DRG mods are normally shared (mod.io), never as loose files. This repository's code grants no rights to *Deep Rock Galactic* or any content owned by Ghost Ship Games.

If you represent Ghost Ship Games and want something changed or removed, please open an issue and it will be dealt with promptly.

<p align="center"><em>Did I hear a Rock and Stone?</em></p>
