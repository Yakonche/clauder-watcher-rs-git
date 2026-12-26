# Claude-Watcheur

**Watch Claude play Pokémon.** A Windows application in which [Claude Code](https://claude.com/claude-code) agents
play Pokémon games by themselves on Game Boy, Game Boy Color, Game Boy Advance and Nintendo DS, while you follow
the game, what the agent thinks and types, your Claude usage, the map, the team and the bag. You can step in at
any time: give an order in plain language, or pick up a controller.

🇫🇷 [Lire en français](README_FR.md)

![Main window: live feed, game screen, usage, map, team](docs/screenshots/en/main.png)

> The window is in English or in French (F10, or the language toggle; at the first start it follows Windows'
> display language), and so is the game panel (place, Pokémon, moves, abilities, natures, items), whatever the
> ROM's language. The agents themselves are instructed in French and write in French: the feed's optional
> translation puts their lines in English.
>
> The screenshots show the program running the author's own cartridge dumps: nothing of the games is
> distributed here.

## Features

- **43 games**, generations 1 to 5, in English and in French (plus the Japanese Green, the Ultra Violet romhack
  and two Mystery Dungeon games): see the [ROM table](#requirements). PyBoy runs the Game Boy / Color games, the
  libretro cores mGBA and melonDS DS the Game Boy Advance and Nintendo DS ones.
- **Autonomous agent**: `claude -p` steps one after the other. The agent reads the game's state in memory
  (position, team, bag, text on screen, the whole map as text, menus) through one small command, `./g`, looks at
  a screenshot when it needs to, and keeps its own notes (`memoire.md`) from one step to the next. The game runs
  at real speed (F9: Claude's commands up to ×5).
- **Live feed**: every command the agent sends, the game's answer, its thinking summaries and its messages; new
  lines rise smoothly. An optional **explanation** of each line in a bubble (French or English), and an optional
  **translation** of what Claude writes, made on your PC by two Opus-MT models (nothing is sent anywhere).
- **Orders in real time**: type an order and press Enter: the running step stops (its game command too) and
  Claude goes on **in the same conversation** with your order. "Après l'étape" queues it instead. Orders are
  remembered for the following steps.
- **The agent's notes, change by change**: each time the agent edits its `memoire.md`, the feed says how many
  lines it added and removed, and a click unfolds exactly what changed (removed lines in red, added in green),
  live and in replays.
- **Controller takeover**: a button on any controller pauses the agent and you play; it takes the game back after
  30 s without input (adjustable), or at once with F2 or an order. On a DS game the mouse held on the bottom
  screen is the stylus.
- **Map**: the whole current map drawn with plausible colours taken from the ROM; hover a cell to name it, or
  switch to **text** to see exactly what the agent reads.
- **Team cards** with the party icons cut from your ROM (animated), HP / XP; a click unfolds stats, ability,
  nature, moves and PP. In a wild battle the opponent's card shows **each ball's chance of catching it**.
- **Bag tab**: every pocket as a list or a grid with the items' pictures; a bubble that follows the mouse gives
  each item's **description**, and the move a TM / HM teaches.
- **Catching rules** given to the agents: every species not owned yet is caught, the ball is chosen by its real
  chance (`./g catch` picks the best value), the Master Ball is kept for legendaries.
- **Every legendary**: the agents go after all of them once the League is beaten, the ones an event used to
  unlock included: `./g event` puts the event's key item in the bag as an Action Replay code would (Eon / Aurora /
  Mystic Ticket, Old Sea Map, GS Ball, Member Card, Oak's Letter, Azure Flute, Enigma Stone, Liberty Pass).
- **Recording and replay**: a game started in the program is recorded from its first frame (buttons, commands,
  feed); the menu's "Relectures" tab plays it again at ×1 to ×10, or as fast as the PC goes.
- **Usage**: your Claude plan's limits (session / week), the tokens and cost of the running step, today's and the
  game's totals.
- **Game menu with box art**: missing covers are found in the background among the libretro thumbnails (a frugal
  Claude Haiku agent identifies the ROMs the program does not know, about $0.02 a game); a romhack with no picture
  gets one drawn by Claude. Your own `rom/<rom name>.png|.jpg|.jpeg` always wins.
- **Everything by mouse or keyboard**: a bar of buttons mirrors every key. The **agents' instructions** can be
  edited in the window (F1), and so can the text's **font and size** (F12).
- Nothing opens in front of your screen: the engine and the agents run without a window, sound is off by default.

| | |
|---|---|
| ![Game menu with box art](docs/screenshots/en/menu.jpg) | ![Bag tab: the item's description follows the mouse](docs/screenshots/en/bag.png) |
| ![A Nintendo DS game: both screens](docs/screenshots/en/ds.png) | ![The map as the agent reads it](docs/screenshots/en/map-text.png) |
| ![Editor of the agents' instructions](docs/screenshots/en/editor.png) | ![Font menu: each font in its own style](docs/screenshots/en/fonts.png) |

## Requirements

- Windows 10 / 11, 64-bit.
- [Claude Code](https://claude.com/claude-code) installed and signed in (`claude` on the PATH or in
  `%USERPROFILE%\.local\bin`). The agent uses your Claude plan or API key: **each step spends tokens**.
- To build: [Python 3.11](https://www.python.org/downloads/) and [Rust](https://rustup.rs) (stable, MSVC
  toolchain, which needs the Visual Studio C++ build tools).
- **Your own ROM dumps** (none is provided):

| console | games | ROM versions |
|---|---|---|
| Game Boy | Red, Blue, Yellow | US / Europe, or French (Rouge, Bleu, Jaune) |
| Game Boy | Green | Japanese (緑, 1.0 or 1.1) |
| Game Boy Color | Gold, Silver, Crystal | US (Crystal 1.1), or French (Or, Argent, Cristal) |
| Game Boy Advance | Ruby, Sapphire, Emerald | US, or French (Rubis, Saphir, Émeraude) |
| Game Boy Advance | FireRed, LeafGreen | US FireRed, or French (Rouge Feu, Vert Feuille) |
| Game Boy Advance | Ultra Violet | FireRed romhack 1.21 (its player's guide in `data/guides/ultraviolet.md` if you have it) |
| Game Boy Advance | Mystery Dungeon: Red Rescue Team | Europe |
| Nintendo DS | Diamond, Pearl, Platinum | US, or French (Diamant, Perle, Platine) |
| Nintendo DS | HeartGold, SoulSilver | US, or French (Cœur d'Or, Âme d'Argent) |
| Nintendo DS | Black, White, Black 2, White 2 | English, or French (Noire, Blanche, Noire 2, Blanche 2) |
| Nintendo DS | Mystery Dungeon: Explorers of Sky | Europe |

Any file name works: Game Boy and GBA ROMs are recognised by their SHA-1, else by their header (title or game
code); DS ROMs by their game code. The game menu shows the games whose ROM is in `rom/`.

## Setup

### Download (no build)

Get `Claude-Watcheur-windows-x64.zip` from the [Releases](../../releases) page and unzip it anywhere. It holds
the window, the engine, the emulator cores and the game data: no Python or Rust needed. Put your ROMs in `rom\` and
start `ClaudePokemon.exe`. Optional: `build\get_models.ps1` downloads the feed's translation models (about 900 MB).

### From the sources

```bat
git clone <this repository> Claude-Watcheur
cd Claude-Watcheur
setup.cmd
```

`setup.cmd` creates the Python environment (`.venv`), installs the engine's packages, downloads the two emulator
cores into `cores\` and builds the program. Then put your ROMs in `rom\` and start `ClaudePokemon.exe`: pick a
game and Claude starts playing (auto mode; **F2** pauses it). Type an order whenever you like.

The folder can be renamed or moved anywhere: every path is relative to the program.

### Step by step

1. **Python packages**

   ```bat
   py -3.11 -m venv .venv
   .venv\Scripts\python -m pip install -r requirements.txt
   ```

2. **Emulators**. The Game Boy / Color emulator (PyBoy) is one of the Python packages: nothing to install. The
   two others are libretro cores, single DLL files that go in `cores\`:

   ```bat
   powershell -ExecutionPolicy Bypass -File build\get_cores.ps1
   ```

   or by hand, from <https://buildbot.libretro.com/nightly/windows/x86_64/latest/>:

   | file in `cores\` | from | for |
   |---|---|---|
   | `mgba_libretro.dll` | `mgba_libretro.dll.zip` | Game Boy Advance |
   | `melondsds_libretro.dll` | `melondsds_libretro.dll.zip` | Nintendo DS |

3. **Nintendo DS console files (optional)**. The melonDS DS core has built-in replacements for the console's BIOS
   and firmware, and the games run with them. To use the real ones, dump them from your own console and put them
   in `cores\system\` under exactly these names:

   | file in `cores\system\` | what |
   |---|---|
   | `bios7.bin` | ARM7 BIOS (16 KB) |
   | `bios9.bin` | ARM9 BIOS (4 KB) |
   | `firmware.bin` | the console's firmware |

   No BIOS is needed for the Game Boy, Game Boy Color and Game Boy Advance games.

4. **ROMs** in `rom\` (see the table above). Box art goes next to each ROM under the same name (`.png`, `.jpg`
   or `.jpeg`); missing ones are fetched in the background, see `runtime\covers.log`. Battery saves are written
   in `rom\` (Game Boy, GBA) and in `states\<game>\battery\` (DS).

5. **Build** (see below), then start `ClaudePokemon.exe`.

6. **Optional: translation of the feed.** Two Opus-MT models (about 450 MB each) into `models\`:

   ```bat
   powershell -ExecutionPolicy Bypass -File build\get_models.ps1
   ```

   See [models/README.md](models/README.md). Without them the window has no "traduction" switch.

7. **Optional: your own fonts.** `.ttf` / `.otf` files dropped in `fonts\` appear in the F12 menu.

## Building

```bat
build\build_exe.cmd
```

It makes the two programs, in the project folder:

| program | built from | with |
|---|---|---|
| `ClaudePokemon.exe` | `watcher\` (Rust, eframe / egui) | `cargo build --release` |
| `engine\ClaudePokemonEngine.exe` + `engine\_internal\` | `src\` (Python) | PyInstaller (`build\claude_pokemon.spec`) |

Close the window before building: a running program cannot be replaced. The first Rust build takes several
minutes, the next ones a few seconds.

- **Only the window changed** (`watcher\src\*.rs`): `cd watcher`, `cargo build --release`, then copy
  `watcher\target\release\ClaudePokemon.exe` to the project folder.
- **Only the agents' instructions changed** (`data\agent_template.md`, or F1 in the window): nothing to build,
  the file is read again at each step.
- **Without building the engine**: when there is no `engine\` folder the window starts the engine from the
  sources (`.venv\Scripts\pythonw.exe src\server.py`), and the agents' `./g` runs `src\play.py`. Handy while
  working on `src\`.
- **Check**: `engine\ClaudePokemonEngine.exe --selftest` starts every game whose ROM is there, without a window,
  and prints `OK`.

## Keys

| key | |
|---|---|
| F1 | the agents' instructions |
| F2 | auto mode (Claude chains the steps) |
| F3 | stop the running step |
| F4 / F5 | menu of your Claude account's models (Fable, Opus, Sonnet, Haiku…) / effort (low → max); picked during a step, the step goes on with the new setting |
| F6 | screen filter, each with an example picture (sharp, smooth, pixel art: Scale2x / HQx / xBRZ, LCD grid, scanlines, period colours), smoothness (the game's own pictures, 60 or 120 a second), DS 3D graphics in high definition; "Palette" button: colours of the black-and-white games (GBC palettes, original green, grey) |
| Shift+F6 | window layout: boxes shown or hidden, a DS's two screens together, apart or only one. Drag a box's title to move it, the space between two boxes to resize |
| F7 | sound off / on (the slider at the top sets the volume; 0 by default) |
| F8 | game menu (arrows or WASD / ZQSD, Enter); its "Relectures" tab plays a recording |
| F9 | speed menu: Claude's commands ×1 to ×5 (while it thinks the game runs at real speed) |
| F10 | window and game panel in French / English (place, Pokémon, moves, abilities, items…); Japanese panel for the Japanese Green |
| F11 | full screen (same key to leave) |
| Shift+F11 | the game screen alone, as large as the window allows (Esc to come back); the Écran box also has `normal` / `grand` / `seul` |
| F12 | text font and size |
| End | follow the feed |
| Enter (order box) | order now · Shift+Enter: new line · "Après l'étape" button: after the step |
| Ctrl+Q | quit (the game is saved) |

Order-box commands: `/auto [on|off]`, `/stop`, `/now <order>`, `/model opus|sonnet|haiku`,
`/effort low|medium|high`, `/game <name>`.

## What the agent types

The agent's only tool is `./g <op>`; each command answers with the game's state as text.

| command | |
|---|---|
| `./g state` | where it is, money, badges, the team, the bag, the text on screen, the battle |
| `./g map` | the whole current map as text, with doors, characters and exits |
| `./g goto x y` / `./g walk dx dy` | walks there around walls and people (surf, bikes, ledges and waterfalls included) |
| `./g text` | presses A through a dialogue, up to a choice |
| `./g fight k` / `./g run` / `./g catch [ball]` | one battle turn; `catch` throws the ball with the best chance |
| `./g fly <place>` | Gen 3: flies to a town by its name |
| `./g press "a b up*3 start wait60"` | raw buttons, for menus |
| `./g touch x y` / `drag` / `stroke` | the DS stylus |
| `./g save name` / `./g load name` | emulator save states |
| `./g event [name]` | the game's event legendaries; with a name, unlocks one |

## How it works

```
ClaudePokemon.exe (Rust, egui)  ──TCP JSON + shared memory──  engine\ClaudePokemonEngine.exe --server (Python)
   │  window, feed, orders, controller                           PyBoy / mGBA / melonDS DS, RAM readers, map, icons
   └─ claude -p (one step) in agent\<game>\  ──  ./g <command>  ──  engine --play  ──┘
```

- `watcher/`: the window (Rust, eframe / egui): panels, stream reading (`stream-json`), the agent loop, orders,
  controller (gilrs), fonts, minimap, team cards, bag, translation (candle).
- `src/`: the engine (Python, packaged with PyInstaller): emulators, RAM readers for generations 1 to 5 and
  Mystery Dungeon, the agents' commands, icons, box art, recording and replay.
- `data/`: symbols and tables from the [pret](https://github.com/pret) disassemblies and
  [pokebot-gen3](https://github.com/40Cakes/pokebot-gen3), the template of the agents' instructions.
- `build/`: the build and install scripts.
- `cores/`, `models/`, `rom/`: what you bring (emulator cores, translation models, ROMs): see the README in each.
- `runtime/`, `states/`, `agent/`: made at run time (settings, logs, save states and recordings, the agents'
  memory).

Developer notes (internals, pitfalls, test mode): [CLAUDE.md](CLAUDE.md).

## License

[GNU General Public License v3.0](LICENSE). The data tables in `data/gen3/` come from
[pokebot-gen3](https://github.com/40Cakes/pokebot-gen3) (GPL-3.0); the Game Boy symbols and map constants from the
[pret](https://github.com/pret) disassemblies.

## Disclaimer

Fan project, not affiliated with Nintendo, Game Freak, The Pokémon Company or Anthropic. Pokémon and the games'
names are trademarks of their owners. No ROM, BIOS or game asset is distributed in this repository: use dumps of
games you own. The game screens and box art visible in the screenshots belong to their owners and are shown only
to illustrate the program.
