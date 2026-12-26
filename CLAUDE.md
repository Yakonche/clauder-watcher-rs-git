# Claude plays Pokémon — developer notes

Claude agents play Pokémon games (Game Boy, Game Boy Color, Game Boy Advance, Nintendo DS) in an emulator while a person
watches the window. This file is for working **on** the project. The agents that **play** run in `agent/<game>/` and
must not read it: the window passes `claudeMdExcludes` for this file (keep it that way).

- Language: agent-facing text (template, prompts, `memoire.md`, `ordres.md`, engine answers) is French; the window is
  French or English (setting `lang`); code, comments and this file are English.
- Someone may be playing on the same PC: **never put a window in front** (engine headless, tests off screen, no GUI
  emulator), never drive the real mouse/keyboard, never turn the sound on in tests (it plays aloud).
- Risky work: copy the install and add a `dev.json` (`{"port": 8767, "frame_tag": "cpp_test_frame"}`: own port and frame
  mapping, both run side by side), then copy the code files back (never `dev.json`, `.venv`, `states/`,
  `agent/*/memoire.md`, `rom/*.ram|*.sav`, `runtime/`).
- Commands run from the Claude desktop app are an MSIX package: their writes under `%LOCALAPPDATA%` go to
  `Packages\Claude_…\LocalCache`.

## Layout (Rust window + Python engine)

| path | role |
|---|---|
| `ClaudePokemon.exe` | the window (Rust, eframe/egui 0.31, built from `watcher/`) |
| `watcher/src/main.rs` | entry: panic hook → `runtime/watch.log`, kill-on-close job, viewport (maximized, or off screen in snapshot mode) |
| `watcher/src/ui/` | `App` (`mod.rs`: state, types, core; `frame.rs`: `update` as a sequence of panel methods (header, key bar, order box, the boxes' contents, overlays); `layout.rs` + `panes.rs` where the boxes go, moved / resized / hidden (Shift+F6); `stream.rs` (threads: engine's pictures → ready ones with their time), `flow.rs` (pictures made between two), `filters.rs`, `screen.rs` the game's picture; `looks.rs` F6; `menu.rs` games menu and covers; `feed.rs`; `input.rs` keys and controller; `pickers.rs` F4/F5/F9; `editor.rs` F1; `font_menu.rs` F12; `bag.rs`; `agent_panel.rs` usage; `lightbox.rs` screenshots; `player.rs` replay player bar; `widgets.rs`; `snapshot.rs` test mode). Children use `use super::*;` and `pub(super)` |
| `watcher/src/shots.rs` | save a feed screenshot: `rfd` dialog owned by the window (on a thread), last folder in watch-state `shot_dir` |
| `watcher/src/worker.rs` | agent loop (`claude -p` per step in `agent/<game>/`, stream-json → feed), engine polling (`peek`), commands (`/auto /game /stop /now /model /effort /ordres /oublie` or an order), immediate orders (`order_now`: `taskkill /T` on the step, `abort` op, then `claude -p --resume <same session>`; a resume failing in < 15 s runs the order fresh), `set_model` / `set_effort` / `set_speed`, `model_label`, `models`, toggles (F7 sound, F6 display, F10 team language); settings `volume` (0..100, header slider, synced each peek) and `pad_resume_s` (30 s, 0 = never; `pad_timer` in `poll_game`) |
| `watcher/src/sys.rs` | project root, `runtime/`, `dev.json`, engine process (`ensure_server`, detached + breakaway), TCP JSON `send`, shared-memory frames, job object, `claude.exe` lookup |
| `watcher/src/model.rs` | feed model (`Dash`, `MAX_LINES` 1000), colours, `tr` / `trf!`, `Settings` (`runtime/watch-state.json`: model (alias or full id), effort, auto, speed 1..5 (old `turbo` true = 3), lang, spend, totals) |
| `watcher/src/usage.rs` | plan usage (Anthropic OAuth usage endpoint with the local Claude Code login, read-only, never refreshed), the account's models (`/v1/models`, F4), step cost estimate (price per model family) |
| `watcher/src/cards.rs`, `minimap.rs` | team cards (folded to icon/name/level/types/HP/XP, click unfolds (`Fold`, keyed by `uid`), scroll area, slide on reorder via `animate_value_with_time`) and minimap (real cell colours, hover label), egui painter |
| `watcher/src/dex.rs`, `options.rs`, `boxes.rs` | Partie tabs Pokédex, Réglages, Boîte |
| `watcher/src/explain.rs` | plain-language explanation of a feed line (FR/EN): `./g` commands, game answers, step lines |
| `watcher/src/fonts.rs` | text font (F12: `fonts\` folder or the PC's fixed-width fonts, ttf-parser; names drawn in their own font with ab_glyph) and size (`fonts::px` scales the 14-pt design) |
| `watcher/src/translate.rs`, `spm.rs` | offline FR↔EN translation (see Text, screens, translation) |
| `engine/ClaudePokemonEngine.exe` | the engine (PyInstaller one-folder of `src/`, console exe started without a window) |
| `src/claude_pokemon.py` | entry: `--server`, `--play OP…` (the agents' `./g`), `--prepare GAME` (writes `agent/<game>/`, prints its path), `--games` (menu JSON), `--covers`, `--selftest` |
| `src/games.py` | profiles (`GAMES`: 43 games, `_gb` / `_gba` / `_nds`), `ROOT` (folder above `engine/` or `src/`), `RUNTIME`, current game (`runtime/game.txt`), ROM identification (`identify`, `rom_path`: SHA-1 first, else the header of a ROM no profile claims by hash), GB/GBA symbols (`sym_file`, aliases, Gen 3 `ram_shift` / `sym_fix` / `funcs_extra`), map names, port + frame constants (`dev.json` override) |
| `src/emu.py` | `PyBoyEmu` (GB/GBC), `MgbaEmu` (GBA, mGBA libretro core via libretro.py), `NdsEmu` (DS, melonDS DS core); `src/gl_video.py` = the DS core's windowless OpenGL video driver (moderngl) |
| `src/ram.py` (+ `ram_base.py`, `ram_gen1.py`, `ram_gen2.py`), `ram3.py` (+ `ram3_*.py` mixins, `ram3_layouts.py`) | `Gen1Reader`, `Gen2Reader` (charset per language: `charset(name)`); `Gen3Reader` (Ruby/Sapphire `rs`, Emerald, FireRed/LeafGreen `frlg`; any language): the class in `ram3.py` combines the mixins (map, text, menus, bag, fly, dex, boxes). Each facade module re-exports every name used elsewhere |
| `src/ram4.py` (+ `ram4_field/menus/battle/storage.py` mixins), `ds_common.py`, `ds_boxes.py`, `ds_map.py`, `ds_dex.py`, `ds_layouts.py`, `ram5.py`, `play4.py`, `rom4.py`, `rom5.py` | Gen 4 / Gen 5 readers (`MainSeriesDS` base), shared DS helpers and structure layouts, DS play logic (touch, menus, goto), ROM files (narc) |
| `src/ram_pmd.py` (+ `pmd_common.py`, `pmd_sky.py`, `pmd_red*.py`, `pmd_layouts.py`) | Mystery Dungeon readers (`RedReader`, `SkyReader`, declared in `ram_pmd` itself: boxes.py tests their `__module__`) and commands |
| `src/server.py` (+ `game_map.py`, `game_battle.py`, `game_fly.py`, `game_peek.py`, `game_text.py`, `game_states.py` mixins of `Game`) | emulator server (one at a time, `runtime/server.lock` + exclusive port); pacing; command handler; frame publisher; DMG colouring; `dress()` adds `name_en`, `name_fr`, `icon` in `peek` |
| `src/opreg.py`, `menus.py`, `layout.py`, `reader.py` | the shared systems: op registry (`@GAME.op("goto", args=…)`, one per routed module: play4 `OPS`, ram_pmd), the menu-navigation engine (`Menu` model, `plan` / `drive` / `walk`), memory structures declared as data (`Layout`: one unpack when possible, field by field otherwise), the readers' common base (`GameReader`: required methods, optional capabilities, `supports()`) |
| `tests/` | unit tests (`python -m unittest discover tests`): catch maths, `./g` parsing, op registry, menus planner, layouts (offsets checked against the pret .sym files and struct sizes), readers |
| `src/play.py` | client: starts the server if needed, sends one JSON command, prints a compact state (`play.fmt`) |
| `src/balls.py`, `legends.py`, `journal.py`, `pokedex.py`, `boxes.py`, `boxmon.py`, `fiche.py`, `damage*.py` | ball choice, event legendaries, recording, Pokédex, PC boxes, box stats, the agent's sheets (IVs, EVs), damage bounds |
| `src/blender.py`, `poffin.py`, `voltorb.py`, `contest.py`, `dig.py` | engine-played mini-games |
| `src/ds_ground.py` | DS minimap's real tile colours, drawn from the ROM: a map piece's 3D model, textures, buildings (Gen 4 and 5) |
| `src/ds_model.py` | Reads the DS 3D files (NSBMD / NSBTX: models, all texture formats) and draws them with numpy |
| `src/ds_photo.py` | The light of the hour on the DS maps, and the colours photographed from the top screen (only for pieces `ds_ground` cannot draw) |
| `src/mapart.py` | minimap colours (Gen 3: metatiles from the ROM tilesets, LZ77; Gen 1: cell identity → plausible colours) and French cell labels (pret metatile behaviours) |
| `src/covers.py` | menu box art: for a ROM without `rom/<name>.png/.jpg/.jpeg`, Haiku (web search) picks from real libretro-thumbnails names (GitHub tree API, `Named_Boxarts` lists cached 30 days, incl. .nds) or other links; else Claude draws an SVG rendered by resvg_py. 512 px high PNG. `runtime/covers.log`, retry memo `covers.json`, lock `covers.lock`. HTTPS via truststore (Python's bundle misses GitHub API's issuer) |
| `src/icons.py`, `item_icons.py` | Pokémon icons from each ROM into `data/icons/<game>/<dex>.png` (built once at server start), FR/EN species names from `data/gen3/species.json`; item icons |
| `src/lang.py` | team panel names FR/EN/JP (`names`, `both`, `place_fr`, `place_jp`, `item_desc`); window peeks only |
| `src/agent.py` | `agent_dir()` renders `data/agent_template.md` into `agent/<game>/CLAUDE.md` + `g` wrapper; `games_menu()` |
| `src/audio.py` | `AudioOut` (sounddevice), volume 0..100 (0 = stream closed, the default; gain (v/100)² in `push`), ≤ 0.15 s queued |
| `build/` | `build_exe.cmd` (icon → PyInstaller → `engine\` → `cargo build --release`), `claude_pokemon.spec`, `make_icon.py`; `port_gb.py` / `port_all.py` (GB symbols carried over from another build: `data/ported/`); `portfn.py` / `portaddr.py` (French GBA functions by code); `guide_from_pdf.py`; `get_cores.ps1`, `get_models.ps1` |
| `runtime/` | `game.txt`, `palette.txt`, `watch-state.json`, `log.txt`, `watch.log`, `server.lock`, `server.port`, `replay/`, `replay-index/`, `replay-keys/<game>/`, `traductions/`, `boxes-<game>.json` |
| `agent/<game>/` | `CLAUDE.md` (generated), `memoire.md` (kept), `archive.md`, `ordres.md` (standing orders), `g` (→ engine `--play`), `shots/` (WebP), `guide.md` + `guide/` |
| `data/` | GB pret `.sym` + `map_constants.asm`; `charmaps/` (per language); `ported/` (French G/S/C symbols); `gen3/` (pokebot-gen3 symbols, language patches, charmap, map groups, species/moves/items JSON in every language); `guides/<game>.md`; `icons/`; `agent_template.md` |
| `cores/`, `rom/`, `states/<game>/` | mGBA + melonDS DS cores, `cores/system/` BIOS; ROMs + battery saves; `autosave.state` (after every command), `resume.json` / `resume.webp` (menu), `battery/`, `replay/` |

## How it fits together

1. The window calls `engine --games` for the menu, then `ensure_server()` → `engine --server` (headless, game from
   `runtime/game.txt`, `--owner PID`: quits when the window is gone) and asks `peek` twice a second (`"map": true` adds
   `full_map`).
2. The engine publishes every frame in named shared memory (`<IIHH`: counter, game frames, width, height; then RGB up to
   256×384 × `HD_MAX`²; then at `FRAME_BARS` 6 × `<BBH` side, place, HP: the game's own HP bars in that picture, from
   `reader.hp_bars()`). games.py and sys.rs must agree: engine and window are always shipped together. The window reads it every repaint into a texture (integer scale).
3. Auto mode: one agent step after another, each a fresh `claude -p --disable-slash-commands` in `agent/<game>/`
   (`--thinking-display summarized`, hooks disabled, `claudeMdExcludes` for this file and the user's global CLAUDE.md,
   permissions `Bash(./g *)`, `Read(./screen.png)`, `Read/Edit(./memoire.md)`, `BASH_DEFAULT/MAX_TIMEOUT_MS=600000`).
   `engine --prepare <game>` refreshes the dir before each step.
4. `./g <op>` → engine `--play` → TCP JSON → `server.Game.handle()` → inputs, autosave, log, screenshot, compact state
   back. While a command runs, `Game.tick()` keeps publishing frames and answers dashboard ops.

## Server commands (`./g <op>`)
- `state`, `map` (whole map: collisions, NPCs, warps with destinations, exits; Gen 3 also tall grass `"`, water `~`,
  ledges `v ^ < >`), `press "a up*3 wait60 hold:right:40"` (+ `l`, `r` on GBA/DS), `walk dx dy` (Gen 3 holds B), `goto x
  y` (BFS over the whole map), `text [n]`, `fight k [cible]`, `run`, `catch [ball]`, `use k [m]` (Mystery Dungeon bag
  item), `save/load name`, `tick n`, `quit`. Every answer ends with `image:` (screenshot path).
- Also (see topics): DS `touch`, `drag`, `stroke`; `fly <lieu>`, `event [nom]`, `box`, `dex`, `fiche` (Gen 3-5), `type` (MD Sky);
  mini-games `blend`, `poffin`, `voltorbe`, `concours`, `fouille`.
- Dashboard ops (`DASH_OPS`, answered **even while a command runs** by `serve_peeks` → `dash_op`): `peek`, `palette
  gbc|green|grey`, `sound` (`{"volume": 0..100}`, 0 = off; old `{"on": bool}`; off at every start, the window re-sends
  its volume; peek reports `volume`, `sound_error`), `speed n`, `stylus`, `note`, `replay`. `full_map` also carries
  `colors` (0xRRGGBB per cell), `kinds`, `labels`.
- **Controller:** `pad {"held": [...]}` queues button states (each ≥ 1 frame); the first pressed button sets `pad_lock`
  (agent commands answered `PAUSED…`) and interrupts the running command (`Interrupted`, a BaseException raised in
  `step()`, result `INTERRUPTED…`); `pad {"release": true}` gives the game back (sent before the next agent step).
  Window side: gilrs, only while focused; A/B/Start/Select/D-pad/LB-RB → a/b/start/select/dirs/l-r; X/Y, LT/RT, sticks
  ignored. Takeover = step killed + `pad_mode` (saved `auto` never touched, so a restart never starts paused); F2, an
  order, or `pad_resume_s` seconds without a button change resumes (logged in watch.log; header countdown; "manette"
  button opens the setting).
- **Speed:** 1× by default (agents think, sound audible); F9 menu x1..x5 (`speed` in watch-state) speeds up the inputs
  of Claude's commands (GBA tops out ~x23, so x5 is safe); applies at once even mid-command; idle is always x1.

## Conventions and gotchas

- **Code structure rules** (since the refactors of December 2026, checked by the tests and the depth scripts):
  no file over ~1500 lines (2000 hard); no function nested deeper than 3 block levels (if/for/while/with/try,
  closures in Rust; the body is level 0; an `elif` counts as a level): extract named helpers, use guard returns,
  tables instead of if/elif chains. Memory structures go in a `Layout` named after the game's sources, not as
  offsets in the code. No bare game byte either: a text code, a charset byte, a map section, a bound is a named
  constant with pret's name (`ram_base.TX_END` "@", `DEX_END`, `ram3_base.EOS`, `EXT_CTRL_CODE_ARGS`...) or a
  comment saying what it is; a byte pattern searched in a ROM (code or data) is a `re.X` pattern with the
  instruction or field of each byte beside it (`ram.GEN2_SKIP_SIZE_CODE`, `ram3_dex._FRLG_CATEGORY_LOOP`); Game
  Boy pointers go through `games.gb_rom_offset` / `gb_bank_of`, GBA ones subtract `ram3_base.GBA_ROM`. Sizes
  (height, weight) are made one dict by `units.size` when the ROM is read; nothing converts them later. A new `./g` op is registered with `opreg` (a decorator), not added to a chain. A cursor that
  moves to a target goes through `menus` (plan / drive). Refactors are proven with A/B harnesses: the old and new
  code run on hundreds of save states, every op answer, screen hash and frame count compared (Crystal: pin the wall
  clock, PyBoy's RTC reads the real time at C level).
- **TRAP: dev.json with a BOM**: PowerShell's `Set-Content -Encoding utf8` writes one; JSON readers rejected it and
  a development copy silently fell back to the live install's port and frame mapping (test frames in the live
  window). The readers now skip a BOM (`utf-8-sig`, `trim_start_matches('\u{feff}')`); write dev.json with
  `[IO.File]::WriteAllText`.
- ROMs: `games.rom_path` takes `rom/<usual name>`, else any ROM in `rom/` whose header matches (`games.HEADERS`: GB
  title / GBA game code / DS code), so any file name works; the menu lists only ROMs present. All paths are relative to
  the program (window `sys::root`, engine `games.ROOT`, agents' `g` its own folder): the folder can be renamed.
- Addresses: never hard-code; GB from pret symbols (`games.addr`), GBA from `games.gba_addr`. Prefer content checks
  (find a struct by shape) over trusting an address.
- Crystal's WRAMX variables need `memory[1, addr]` — `Gen2Reader.rd`.
- The server paces frames (`Game.step`: `GB_FPS × pace`, 0 = unlimited); PyBoy runs at speed 0.
- PyBoy cannot set BGP/OBP separately; Red's GBC colours are rebuilt in numpy (`Game.colour_gbc`).
- GB battle move list wraps: `fight` reads the cursor row from the tile buffer.
- The window is in a kill-on-close job; the engine is spawned with `CREATE_BREAKAWAY_FROM_JOB`.
- After editing `src/*.py`: rebuild (`build\build_exe.cmd`, window closed) — agents' `g` runs the frozen engine. From
  sources: `sys::engine` falls back to `.venv` python + `src/claude_pokemon.py` when `engine\` is missing;
  `agent.G_SCRIPT` likewise.
- Sound: PyBoy created with `sound_emulated=True`; `PyBoyEmu.revive_sound` patches states saved without sound.
  `MgbaEmu.audio()` must empty libretro's buffer every frame. Emerald/FireRed run at 65536 Hz.
- Gen 3 icons: found by searching the ROM for the icon palette table (indices 0x1B8 before it, `gMonIconTable` 0x6E0
  before that), 4bpp 32×32 first frame. Gen 1/2 and DS: see Pokédex, boxes, bag, items, icons. The window crops icons to
  their alpha box.
- Agent instructions: F1 edits `data/agent_template.md` (str.format fields checked by `check_template` in ui/editor.rs: keep in
  sync with `agent.agent_dir`); `data/agent_template.default.md` = shipped text. Rules: see Agent instructions
  (template).
- Gen 1 map cells by identity, not colour (Red has 4 shades): bottom-left tile of each cell vs ROM tables (LedgeTiles,
  WaterTilesets, BookshelfTileIDs, talking-over tiles) and per-tileset tree/rock ids → `mapart.gen1_cell` → map chars
  (`T` tree, `~` water, `v ^ < >` ledges) + `PLAUSIBLE` colours. `goto_full` jumps ledges. `peek.full_map.text` = the
  agent's `./g map`.
- Team card names: nickname if it differs from the species name in the game's language, else the species name in `lang`
  (F10 / "langue FR EN" toggle); nickname + (species). The Partie panel follows `lang` whatever the ROM's language:
  `server.dress` adds `fr` / `en` blocks (moves, ability, nature, item) from `lang.both` (any data/gen3 language → FR +
  EN); `peek` adds `map_fr` / `map_en` (Gen 3 `fr_map` / pret name; Gen 1/2 `lang.place_fr` of the pret name, unknown
  room words stay English); types, stats, badges, labels in cards.rs. English GBA ROMs take French place names from the
  French ROM of the same game (`fr_names`, `ram3.fr_rom_mapsec`). Japanese Green adds `jp` blocks, `name_jp`, `map_jp`
  and a JP toggle on both bars (`green` only; `lang == "jp"` elsewhere shows French). CJK: Yu Gothic / Meiryo / MS
  Gothic appended to every font chain.
- Window tests never run against the live install (a test window adopts the running server and stops it on exit): use a
  throwaway copy with its own `dev.json` and `.venv`/`data`/`cores` junctions (remove junctions with
  `[IO.Directory]::Delete(path, $false)` before deleting the copy). COPY `src\`, never junction it: `games.ROOT`
  resolves `__file__`, so a junction points the test engine at the real folder.
- Snapshot mode: `CLAUDE_POKEMON_SNAPSHOT=out.png` (+ `_GAME=name` or `_MENU=1`, `_OPEN=…`; no covers job, auto mode not
  turned on) opens the window at (−4000, −3000), 1920×1040, inactive, no taskbar, saves after 12 s and closes; `_AT=0.8`
  snaps at start. More variables: Build, packaging, testing.
- Headless engine checks: `engine\ClaudePokemonEngine.exe --selftest`, or drive `server.Game(name)` from a script
  (`g.speed = 0` = as fast as possible).

### Gen 3 (GBA) specifics
- libretro.py: the core publishes its memory map during the **first** `run()`; `ArrayVideoDriver.screenshot()` is pure
  Python (13 ms) — `MgbaEmu.frame()` reads the raw buffer (`_frame`, RGB565, pitch 512) with numpy (0.4 ms/frame incl.
  emulation). Silence the core log with `.with_log(None)`. ~2800 frames/s headless (47× real time).
- French FireRed moves some IWRAM variables by −0xB0 (gMain, gSaveBlock1Ptr, gTasks, battler controller funcs, VMap),
  not the low ones (sGlobalScriptContextStatus). `Gen3Reader.backup_map()` finds the runtime map by content (layout size
  + 15/14).
- Party: 100-byte structs, 48-byte secure part XOR (personality ^ OT id), substructure order personality % 24. Money and
  bag quantities XOR the save key (Emerald SaveBlock2+0xAC, FRLG +0xF20; R/S none).
- `gMain.inBattle` = bit 1 of `gMain+0x439` (bit 0 oamLoadDisabled; R/S 0x43D). Opponent = `gBattleMons[1]` (0x58 bytes,
  decrypted).
- Text: `sTextPrinters[window]` keeps the last string printed letter by letter (currentChar walks it; finished = past
  the terminator). Texts printed at once (menus, prompts) use a temporary printer: screenshot only. A text is on screen
  only if its window is **visible**: `window_visible()` checks the BG tilemap under the window (template → BGxCNT →
  VRAM); closed boxes keep their window. `sFieldMessageBoxMode`'s English address is wrong in French Emerald.
- Menus: on the field a menu exists while its input task runs (`Task_*YesNo*`, `*Multichoice*`, start menu… — French
  addresses in the patch); `sMenu` (cursorPos +2, min +3, max +4, windowId +5) only gives the cursor (stale window ids).
  Battle menus: `gBattlerControllerFuncs[0]` vs `HandleInputChooseAction/Move` (one copy per controller; Oak's tutorial
  controller of FireRed FR found by tracing → `funcs_extra`). `fight3` learns an unknown move handler.
- `text`: A only when a printer waits (active, state ≠ 0) or, on the field, a script runs (`sGlobalScriptContextStatus`
  0/1) **and** window 0 is visible; waits up to 6 s through cutscenes. Never press A blindly elsewhere (clock, naming…).
- Coordinates: SaveBlock1 pos/location are map coordinates; object events and the backup map are +7.
- Static functions share names (HandleInputChooseAction for player, Safari, Oak…): `games.gba_symbols` keeps the
  **first** (player's), `games.gba_sym_lines` keeps all for the function-pointer → name table. Battle action menu =
  `*INPUTCHOOSEACTION*` only (`HandleChooseActionAfterDma3` comes first and ignores A).
- Metatile behaviours: layout → primary/secondary tileset → attributes (Emerald u16 low byte; FRLG u32 low 9 bits;
  primary holds 512 / 640 metatiles). Ledges carry the collision bit too.
- Paragraph break 0xFB clears the message box: `string_at` starts after the last one.
- Emerald starter bag: task `Task_HandleStarterChooseInput`, data[0] = ball under the hand.
- The "nickname?" yes/no after a catch is no menu task → `catch` answers with B.
- `Gen3Reader.ready()` also needs a player name (FRLG sets the save pointers at boot).

### Many ROMs
- Gen 1/2 text: `ram.charset(name)` = pret charmap of the ROM's language (`CHARMAPS`); French Gen 2 = English charset +
  accents 0xBA–0xDF; Japanese: 5-char names, katakana preferred where a tile is shared, species/move names from
  `data/gen3` by number. Battle menu found by its first word (`fight_tiles`: FIGHT / ATTAQ / たたかう).
- French Gold/Silver/Crystal: `build/port_gb.py` ports a sym by code context (16-bit operands, 8-bit immediates
  wildcarded); validated Red → Rouge vs the real French sym (51/51).
- Ruby/Sapphire (`rs`): static `gSaveBlock1/2`, no item/money key, `gMain.inBattle` at 0x43D, old text code: `struct
  Window` of the field box `gFieldMessageBoxWindow`, `gMenuWindow` (intro, menus) and the battle box (`texts_rs`; state
  u8 +0x16: 8 = waits for A, else printing until the char at textIndex is 0xFF: `rs_state` → `text_printing` /
  `text_waiting`); script status `sScriptContext1Status`; menu cursor `gMenu` (yes/no boxes leave width 0); bag pocket
  `sCurrentBagPocket` (balls = 1). `RS_FUNCS` maps names (start menu `sub_80712B4`, bag `sub_80A50C8`, party
  `HandleDefaultPartyMenu`, starter `Task_StarterChoose2`). French Rubis: IWRAM symbols ≥ 0x03004000 are +0x10
  (`ram_shift`); functions the patch lacks found by code (`funcs_extra`, `sym_fix`).
- Japanese Green (Midori 1.0): ゛/゜ drawn on the row above the kana (`screen_text` merges them; tiles < 0x60 are
  graphics); り/リ, へ/ヘ… share a tile: hiragana next to hiragana (`_hira_context`); 0xED = ▶ (charmap names ▲ first); move
  list on rows 10/12/14/16 (`move_cursor`).
- Vert Feuille: pokebot's French `sMapNames` is 4 bytes early (`sym_fix`). Ultra Violet (romhack, with guide) moved
  `gMapGroups` (`map_groups()` finds the table pointing at the first group).
- New game: `--selftest` on every profile, and mash it through its intro headless (texts, places, menus read).

### Window gotchas
- Feed copy: a right click on selected text is kept from the labels in `raw_input_hook` (egui would drop the selection)
  and turned into `Event::Copy`, whose text an `on_end_pass` hook (`Grab`) takes back off the clipboard command for
  "Copier" (only Copier writes the clipboard). Snapshots `_OPEN=shot` / `select` (injected drag + right click, text in
  `runtime/copy-test.txt`), `select-scroll` (60 lines added after the drag: copy must stay the selected lines).
- Feed lines are drawn by `feed_line` with the feed number as id (an `egui::Label` takes its `Ui`'s next id, so a
  selection jumped lines while the virtualized feed scrolled). `sel_span` keeps dragged-over lines drawn out of view.
- `titled_bar` draws border controls in `ui.new_child`, never `scope_builder` (a scope on the title line moves the
  parent's cursor up: boxes drew over each other). Toggles sit on the panels' top edge. The Partie box fills its column
  (`set_min_size`); controls too wide for a box are left out.
- Game menu over a game: red cross / Escape go back (not at start). Picking a game (launch or F8) turns auto on (not in
  snapshot mode). `_OPEN=games`. `toggles` / `chip` (widgets, dex, options): box and words centred on the capitals' ink
  (`fonts::word_middle`; each word on its own ink put "perso" higher than "normal"), first letter capital (`fonts::capital`).
- Font rows: egui puts the whole line gap under the text. fonts.rs `centre_shift` computes from font metrics
  (ttf_parser: cap height, g/p/y depth, line gap) an em shift centring capitals-top..half-descenders, applied as
  `tweak.y_offset_factor` to "mono" and "mono-default" (same em, shared baseline); 0 for Cascadia Mono. Ink-centred
  widgets (mesh_bounds) unaffected.
- Feed rows: `pad_rows` adds 1.5 pt (scaled) above and below every galley row, moving meshes, glyphs and row rects
  (galley coordinates in egui 0.31; 0.32 has row.pos, redo then). Text lines have no gap (a multi-line selection is one
  block); pictures keep 2 pt.
- Order box cursor: hand-drawn block (egui's bar hidden), one cell wide, centred on the capitals' ink; typed text starts
  at the normal margin, the hint with two spaces; letter under it in negative; solid while typing then 0.6 s on / 0.5 s
  off. egui drops a background window's focus (`!input.focused`), so the same block is drawn at the last caret (temp
  data "order-caret"). `_ORDER=text`.
- Order box lines: multiline TextEdit, Shift+Enter = newline, Enter sends. Grows to 3 rows then scrolls (ScrollArea in a
  top-down scope, `min_scrolled_height(0)`, else it never shrinks). The bottom panel gets `exact_height` from last
  frame's `order_h` (an egui 0.31 TopBottomPanel never shrinks). `_ORDER=un\ndeux`.
- Order box edit menu: Ctrl+X/C/V/A are egui's (egui-winit + arboard). Right click: Couper / Copier / Coller / Tout
  sélectionner (`menu_item_key`) send RequestCut/Copy/Paste (applied to the focused box next frame), focus given back;
  the selection held at the right press is restored (egui moves the cursor on any press). `_OPEN=order-menu`.
- Partie header: badges on their own wrapping "Badges" row(s) under the info line (inline they overflowed and read as
  type pills).
- Column alignment: the feed's CentralPanel gets the side panels' margins (8 across, 2 down) so the three columns line
  up.
- Every overlay (F1 editor, pickers, controller, fonts, enlarged screenshot, game menu over a game) has the red close
  cross at its top right, level with its title (`close_cross`).
- Keys: F1 instructions editor, F2 auto, F4 model, F5 effort, F6 display, Shift+F6 window layout, F7 sound, F8 game menu, F9 speed, F10 team
  language, F11 fullscreen (whatever is open), Shift+F11 screen alone, F12 font.
- F4 models: `usage::models()` (GET /v1/models) answers 401 while the Claude Code login is expired (renewed when an
  agent runs): the worker retries every 30 s. Listed by family (fable, opus, sonnet, haiku): alias first (newest), then
  the account's versions newest first, indented.
- Game menu tab (`Menu.tab`, `tab_button`): gold "Modèle / Effort" tab at top left (current settings dim beside it)
  shows the F4 and F5 lists side by side; it then reads "Choisir un jeu". Tab toggles; arrows / Entrée / click set at
  once (`App::choose`, shared with pickers; `choice_row`); Échap back. `_MENU=1` + `_OPEN=settings`.
- Drag auto-scroll: dragging a selection past the edge of the F1 editor, feed or order box scrolls it (`edge_scroll`, 16
  px band, faster further out; none in the 3-row order box). The feed is unstuck from the bottom while dragging (egui
  0.31 re-sticks a programmatic scroll) and widens `sel_span`; header and title bars have unselectable labels.
  `_OPEN=editor-drag` / `select-drag` / `order-drag`.

## Reference by topic

### Window (Rust UI)
- Force dark: `set_theme(Theme::Dark)` before visuals (egui follows the system theme).
- FR/EN: `lang` ("en" = English, else French); first start from `GetUserDefaultUILanguage` (test
  `SNAPSHOT_UILANG=0409`). `model::tr(fr,en)`, `trf!(fr_fmt, en_fmt, args)`; feed lines keep their language; map labels
  `minimap::LABELS_EN`, palettes `PALETTES_EN`. Rule: never translate prompts to Claude, the template, memoire.md,
  engine answers, file names, setting keys.
- Window title: `ui::TITLE` until a game is `picked`, then "... - actuellement en train de jouer à : <game>" or "... -
  relecture de : ..." (`App::window_title`, `ViewportCommand::Title` only on change, `Worker::replay_name`, names via
  `worker::title_of`). Keys on `picked`, not on the menu (a recording started from the menu leaves neither). The header
  does not name the game.
- Window layout (`layout.rs`, `panes.rs`): `Node` = tree of rows / columns with shares, over `Pane`s feed, screen, screen2
  (a DS's touch screen when apart), agent, map, party. `screen_size` normal | grand = trees made for the window's size
  (`preset`); the first box moved or divider dragged turns it into `perso`, kept in `layout`. `hidden` = names of the
  boxes not shown (they keep their place in the tree; all hidden: a line says how to bring them back), `ds_screens` both | split | top | bottom. Title
  dragged = move (edge of a box: beside it; middle: swap; edge of the window: that whole side), right click on a title =
  hide / layout window, the room between two boxes = resize (`Pane::min`). Changes slide (`SIZE_MOVE`).
- TRAP: a list opened by its own key must ignore that key in the same frame (`App.picker_new`): F4, F5 and F9 closed at
  once before.
- `screen_size` normal | grand | perso; seul = `App.solo` (Shift+F11; no stylus); grand = usage and map boxes side
  by side; size changes slide (`grow`, `SIZE_MOVE` 0.35 s). Long titles (`title_text`) cut with "…", scroll on hover.
  Right click on box art opens `agent\<game>\ordres.md` (`Editor.orders`).
- Feed "lu :" for the DS: Gen 1-3 put `| lu : …` in the message; the DS answers keep the texts read in `screen:`
  only (the agent reads them once). `worker::screen_said` turns that block into `| lu : …` on its `>>` line (not a
  Game Boy box drawn with ┌│└, not when the message quotes already): no token added.
- Agent screenshots, DS read in memory (`Game.top_only`): on the map, free (no menu, battle, busy, C-Gear message),
  the top screen alone (512×384, half the tokens); `screenshot_part: top` → `image: … (écran du haut seul)`; the
  template's DS paragraph says so (not for blind DS games nor Mystery Dungeon).
- DS: both screens; mouse on the bottom one = stylus (`Worker::stylus` → dash op `stylus`; must not share a name with
  the agent's `touch`). `frame::screen_fit`: the 256×384 picture as two parts (uv halves), side by side (6 console
  px apart) when their whole-pixel scale is at least the stacked one (grand, seul), else stacked (`screen.rs`); `lerp_fit` slides
  each part between sizes; `App.screen_at` holds the parts' rects (seul grows from them); filters drawn per part.
- Display F6 (`looks.rs`, setting `look`): net, lissé, pixel art (`scale` Scale2x/3x, `hqx`, `xbrz`: crates hqx LGPL,
  xbrz-rs GPL-3.0, fine with our GPL v3), LCD grid, lines, period colours (`lcd_colours`, libretro gba/gbc-color
  matrices); window only. Each card shows the same part of the current picture through its own filter (`Samples`).
  Names and descriptions start with a capital. `filters::draw` runs once per picture and screen, on one thread (4 were
  slower), output ≤ 1.4 M pixels (`factor`); net ≤ 2 ms, HQx ~7 ms a DS screen.
- DS 3D in high definition (setting `hd3d`, on by default): the window asks the engine for the scale it shows (`want_hd`
  → dash op `hd {"scale": n}`, 1..`HD_MAX` 6; `games.HD_MAX` and `sys::HD_MAX` size the shared frame: ship both sides
  together). A pixel art filter takes the console-size picture, so it wins over HD. See `NdsEmu` for the engine side. DMG palettes `games.DMG_PALETTES`, op `palette`.
- Smoothness (setting `smooth` 0 | 60 | 120, F6): the DS games draw 30 pictures a second on the map (60 in Gen 5
  battles), a GBA 60. `stream.rs`: a thread reads every picture (the window reading them itself painted 76 times a second
  instead of 120), `Clock` evens out their coming, a second thread filters each once and adds those between two; each has
  its time (`delay`: 1.75 to 2.5 pictures later, 17 to 42 ms), `Out::due` keeps a steady lag to the paints. None made at
  another speed than ×1, for a picture held more than 3 frames, or when too little fits (`between` None: flash, change
  of scene). Header: "écran N img/s" = the window's paints, "fluide N" = different pictures shown.
- `flow.rs`: whole pixels moved, never blended but for a fade (`faded`; optical flow and RIFE compared on real sequences:
  blurred, ghosts). A made picture = the NEAREST real one moved along the scenery's motion, then layers (`Front`) cut out
  whole and put over it: the player (`still`: keeps its place or moves by one pixel, `STEPS`) and the things that move by
  themselves (`things`: HP boxes, thrown Balls, people), one motion each. What no single motion explains (a pose, an
  effect of light) stays as it is in the nearest picture: nothing can be torn. Never go back to a choice of motion per
  pixel or square: torn HP boxes and text in Gen 3, animated Pokémon in Gen 5, a trace behind the player's head.
  - The scenery: 8×8 squares searched ±12, a plane (perspective, DS only: 256 wide), measured again on the HD picture
    (`finer`, 1/k pixel). TRAP: tall grass is alike a row (~12 pixels) further, and one step diagonally.
  - `uncover` first (the scenery behind all the layers, from the picture where it is free), then the layers. One mask for
    all of them: looked up per layer, 13 of them took 25 ms. On a map, the 4 largest things only.
  - None made when more than `MOST_LOST` % of the picture is unexplained (flash, change of scene).
  - Measure: `FLOW=dir cargo test --release -- --ignored --nocapture real_images` (one picture out of two removed and made
    again): Emerald 99.9 % exact, Platinum ×4 90 %, ×1 82 %. That is the ceiling for a DS: the best motion fitted on the
    REAL picture gives 91 / 80 % (it draws its 3D scenery again each time, pixels rounded otherwise), don't chase it.
    Rhythm: `CLAUDE_POKEMON_SNAPSHOT_TRACE=file` (screen, due, shown, made); compare with the last version at the same
    moment: another program using the processor lowers both.
- Replays tab (`Menu.replays`) → `Worker::start_replay`; F2 pause, F3 `leave_replay`, F9 speed, orders refused.
  `Dash.tap` sends finished feed entries to the engine as notes.
- Feed: `feed_view` cuts past `MAX_LINES` and shifts a scrolled-up view by the cut height. Select-all in
  `raw_input_hook` (`feed_focus`/`feed_all`). TRAP: a selection dragged out of the window → `PointerGone` makes egui
  0.31 drop it; `raw_input_hook` fakes a pointer past the edge while `feed_drag`.
- Feed slide (`FeedSlide.left`, `FEED_SLIDE` 0.055 s time constant, ≤ one panel height): added height measured under the
  previous frame's last line (`FeedSlide.tail`), not total height (lines drop at top). TRAP: egui moves a stuck view to
  the new bottom one frame after growth: shift = `left - (end - view.max.y)`. Only at bottom with no drag; a feed
  shorter than its panel never slides. `_OPEN=feed-slide` + `_SLIDE=0.5` (1 start, 0 done).
- Feed `./g` answers (worker `short_result`) drop an ENEMY line already shown in the same answer (chained `./g a && ./g
  b`; an HP change is kept); the agent's output is unchanged. A `map` answer's ">>" line is its column ruler (tens of x):
  `map_summary` shows ">> carte de la zone : W × H cases" instead. Milestone lines (★, `feed.rs milestone`): laid out
  with a hanging indent (`hanging_job`: text rows after hour + mark), gold band from the hour's end. `_OPEN=milestone`.
  Feed hours white (`col::HOUR`; `with_hour` redraws old recordings' grey `col::TIME` hours white too).
- Agent Edit/MultiEdit (`worker::on_edit`): line "» Met à jour <file> +3 −1"; `model::line_diff` = changed lines (LCS,
  given up above 4 M cells). `Entry::Edit(spans, Arc<Diff>)`; click folds (`App.feed_open`), `DIFF_ROWS` (14) rows then
  own scroll, height in `block_h`. `said()` skips the window's blue "»" lines. `_OPEN=edit|edit-open|edit-rec`.
- Partie tabs (`PartyTab`): Équipe, Sac (`bag_view`, `bag_grid`), Pokédex (`dex.rs`), Réglages (`options.rs`), Boîte
  (`boxes.rs`). Réglages "Envoyer l'ordre" builds an order in the game's words via `order_now`; pending until the game
  value matches; never sent twice; leave with B unless `menu` says "garder :"/"keep:". Pokédex bubble shows only `show`
  fields. Boîte bubble = full team card (`cards::bubble`). Boîte "cases" (default, every gen; `grid` columns from
  boxes.py: 6, or 5 for 20-place Gen 1/2 boxes; an old file's 1 → 5/6) or "liste" (`BoxState.list`, not saved).
  `_OPEN=options*|dex*|boxes*` (`boxes-list`: the list).
- Boîte orders (`box_orders.rs`, 2026-12-07): right click picks Pokémon (any box; `Pick` keeps the uid, dropped by
  `keep_valid` when the place changes), gold frame + tick; panel under the box (its height = last frame's, ≤ 60 %):
  Renommer (one ≤ 10-letter field each, eggs none), Relâcher (checkbox first), Objet (bag minus key/tm pockets; not
  Gen 1), Ordre libre. Order names species, level, gender, nickname, box and place (`describe`); buttons Maintenant
  (`order_once`) / Après l'étape (`worker.order_once_later`), never kept in ordres.md. Snapshot writes
  runtime/snapshot-order.txt. `_OPEN=boxes-pick|boxes-pick-release|-item|-free`.
- Card hover bubble = `states/<game>/resume.webp` (screen at each autosave), the same width for every console
  (`BUBBLE_W` 360 pt in menu.rs; pictures enlarged x4 in whole pixels, then smoothed, so they stay sharp). `_FOLD=1` unfolds every card. `item_mark`
  (cards/boxes): gender sign; held item icon on a dark disc at the icon's bottom right.
- Bag bubble (`item_bubble`, tooltip layer): name, count, description (340 pt lines), TM/HM move. `_OPEN=bag` /
  `bag-grid` + `_HOVER=x,y`.
- Battle box (cards.rs `draw`): in battle the opponents' cards and the team's Pokémon on the field (not K.O.) sit in a
  sky-blue frame in the Partie panel, inset, a white "VS" line between sides; the rest of the team follows in party
  order, K.O. last (fainted in its battle slot counts as K.O. and folds). Out of battle: party order. Frame, inset and
  VS follow the slide animation.
- Battle box title: red "Combat · Dresseur" / "Combat · Sauvage" once at the top, plural with two opponents on the field
  ("Dresseurs" / "Sauvages"); opponent cards carry no kind pill. One ball per foe party mon (`cards::party_ball`) from
  `foe_party`.
- Battle card data: the engine marks team Pokémon on the field (`active`, from `slot` = party index: Gen 1
  wPlayerMonNumber, Gen 2 wCurBattleMon, Gen 3 gBattlerPartyIndexes of battlers 0 and 2) and sends `enemies` (Gen 3
  gBattleMons[1] and [3] in doubles: gBattleTypeFlags bit 0 + gBattlersCount 4, skipping gAbsentBattlerFlags; battler 2
  is a partner's in multi battles 0x40/0x400000), `enemy` = first. The opponent's battle copy gives stats, moves with
  type and PP, ability, nature (personality % 25), item (Gen 1 battle_struct stats +0x11, PP +0x19; Gen 2 item +1, PP
  +8, stats +20). Card key "enemy:" + uid (personality / DVs + species): a new Pokémon = a new card. `Fold::auto` diffs
  the on-field set each frame (left → folded, came in → unfolded), so clicks still work between.
- League beaten (Gen 1/2, `game_peek.credits_note`, appended to every answer's msg): count +1 between two answers both
  read on map "Hall Of Fame" (title → CONTINUE reads 0 then the save, possibly in that room: never counted). Crystal /
  Gold / Silver save right after the count rises (HallOfFame: inc, SaveGameData, AnimateHallOfFame, Credits): note says
  `./g press "wait300 reset"` then CONTINUE (checked: league kept, New Bark Town). Red / Blue / Yellow save only AFTER
  the credits (HallOfFameResetEventsAndSaveScript: predef HallOfFamePC, then farcall SaveSAVtoSRAM 1c:7848, delay,
  button, jp Init): note says no reset, `wait3600` until THE END, then A. Crystal credits switch SVBK: read bank 1.
  Gen 3+ not handled (Gen 3 league is a flag; soft reset during credits not checked).
- Battle start: the game still holds the last opponent a moment (K.O. card, empty bar): `Fold.last_foes` / `stale` hide
  the last battle's keys up to 10 s or until another opponent is read. Not enough alone (window restarted, or the
  10 s passed: Will's Xatu K.O. at Koga's start): Gen 1/2 trainer battles also drop `enemy` in the engine
  (`ram_base.stale_foe`) while wEnemyMon is none of wOTPartyMons / wEnemyMons (species + DVs; not when transformed,
  bit 3 of wEnemySubStatus5 / wEnemyBattleStatus3). Seen: ~200 frames of the last wild Caterpie at the rival's start.
- Opponent card: HP bar and number slide to a new HP over 0.7 s (`HP_SLIDE_SECS`, `animate_value_with_time`, id = side +
  species + name + level + max HP, so a new opponent starts at its own HP; number room = full "max/max"). Gen 1/2
  battles, HP bars on screen: both sides' cards follow the game's own drain picture by picture: the bars come with each
  frame (`FRAME_BARS`), `stream::Out::bars` holds them until their picture is shown (later when smoothing), `with_bars`
  writes them as `hp_shown` on the cards (kept 2.5 s when the bar leaves the screen: the real HP is already lower).
  K.O. ordering waits for `hp_shown` 0 too. Poison shows "PSN". A ball by
  the name: red = species caught, greyed = never (`peek` sets `owned` on every opponent from the reader's `owned(dex)`).
- HP bar colour (`hp_bar_colour`, the games' rule): pixels = hp × 48 / max (≥ 1); green from 27 px (Gen 1), 24 (Gen 2),
  25 (Gen 3-5); yellow from 10; red below (Crystal 10/49 = 9 px: red).
- BALLS block on the first wild opponent's card (`ball_rows` / `balls_height`): per ball name, count, multiplier +
  condition, chance per throw (HP-bar colours, "?" unread); `catch`'s pick in gold; Master Ball row "gardée :
  légendaires" ("capture sûre" when `allowed`). Part of the unfolded card (a card with balls is always foldable). Notes
  stay the engine's French.
- Animated icons: `icons.build` writes `<dex>.png` + `<dex>b.png` (Gen 3/DS second frame = lower half of 32×64).
  `cards::second_frame` swaps at each game's pace, slower as HP drops (peek gives `gen`). `App::icon` crops both to
  their union box. Setting `icons_still`.
- minimap.rs: wheel zoom around the mouse (`map_zoom` 0.2..6, `zoom_at`), left drag pans (`App.map_pan`, cells, clamped
  in `minimap::draw`), double click or a new map resets; `view()` alone computes the first shown cell. `origin()`: DS
  rows start at full_map "origin" (Gen 1/3: 0,0). Draws "player_icon" (dot only without it); markers `TRAINER` (orange
  "!"), `HEADBUTT`, `CUT`, `berry()` (stage, water drop, ripe = fruit icon); named things (see Maps). `_ZOOM=2.5`,
  `_PAN="dx,dy"`.
- Text map (`texte` toggle): `layout_no_wrap`; `minimap::text_hit` finds the glyph under the mouse (row rect,
  `pos.x`/`advance_width`), `minimap::describe` labels it like a drawn cell. TRAP: relies on `map_view`'s format (2
  header lines, 4-char row number): change both together.
- Usage box: own FR/EN (`usage_lang`; model.rs `with_lang` = thread-local override of `en()`); `usage_panel` sizes bars
  to the remaining width (36..135 pt). `temps agent` shows the game's time, then all games'.
- `App::pad_keys`: the controller drives menu / pickers (D-pad arrows, A/Start Enter, B Esc, Select Tab); `pad_block`
  keeps buttons from the game until all released. `_PAD="right@4-4.1,a@6-7.5"` + `_MENU=1`.

### Agent runner, orders, settings, usage
- Step: `claude -p --disable-slash-commands`; prompt prefixed "condense memoire.md" when memoire.md > `MEMORY_LIMIT` (15
  000 chars); history to `archive.md`. Context is mostly fixed (~200k per call): keep memoire.md and the generated
  CLAUDE.md small.
- TRAP: agent Bash allows only `./g *` (dontAsk): shell loops, `$` (any quoting), grep patterns with braces, `<`/`>`,
  escaped quotes are refused. 120 steps (2026-12-07): 23 refusals, ≤2 per step (forgotten at the next fresh
  conversation), 14 of them `for`/`while` loops: the template now says loops are refused, chain `./g a; ./g b`.
- `--tools Bash,Read,Edit` (`AGENT_TOOLS`): the default built-ins (Task with the PC's agent list, Artifact, Cron,
  Workflow, PowerShell, Monitor...) were ~36k of the ~43.6k tokens of every call. Step start context: ~47k → ~22k.
- Auto model/effort (`AUTO`, default since 1.2.7; watch-state migrated once if left at opus/medium, key `auto_tune`):
  `LEVELS` routine sonnet·medium, normale opus·medium, difficile opus·high, bloqué opus·xhigh. `LEVEL_ASK` appended to
  a new conversation's prompt; `take_level` reads/strips the last line "Niveau prochaine étape : X" (last 400 chars);
  `rate_next` stores `level[game]`, +1 after a failed step; an owner's order gets ≥ normale. `Worker::tuned` resolves
  (also retune and the panel). Never Fable/Haiku.
- Panel: "contexte" gauge = run ctx / `ctx_window[model]` (Claude Code result `modelUsage.*.contextWindow`, 1M default);
  "réglages" shows what the next auto step gets. Test hook `OPEN=agent-run`.
- `OBJECTIFS TERMINÉS` in an answer turns auto off. A usage-limit stop pauses until `Usage::full_until`.
- Auto mode also stops after `AUTO_FAIL_LIMIT` (3) auto steps in a row in which no `./g` command got through
  (`count_auto_failure`: the step's Bash `./g` tool ids, a result counts unless is_error / `ERROR…` / Traceback). An
  owner's order that plays clears the count; steps cut by the usage limit, a retune or the owner don't count. Seen:
  1.2.0's `./g` crashed on every call (`NameError` in `play.main`, never run by the `parse` tests) and auto mode
  started a step every 20 s for nothing. `tests/test_play.py` `Main` now runs whole `./g` lines.
- Account refused (`account_refused`: subscription unpaid, signed out, API key refused): auto mode stops at once, the
  step neither counts as a failure nor raises the level. Seen 2026-12-08 on Crystal: "can't use your Claude
  subscription… payment is past due" was taken as game failures, the level climbed to bloqué (Opus xhigh, saved).
- Model/effort change mid-step (`Worker::retune`): step stopped, resumed with `--resume` 2 s after the last change
  (entry `"\u{1}"+order`, never saved); full uncached re-read.
- Orders go to `agent/<game>/ordres.md`; last 25 in the generated CLAUDE.md (`agent.orders_note`); each new
  conversation's first message ends with the last 15 (`worker::orders_reminder`, not on `--resume`); `show_kept_orders`
  at game start; `/ordres` lists, `/oublie n|tout` removes. `_PROMPT=file` writes the step prompt instead of starting
  Claude.
- Pending orders in watch-state `orders`; an undone one is resumed at start only if `is_kept` (still in ordres.md);
  saving ordres.md calls `drop_unkept`. Réglages one-offs use `Worker::order_once` (never in ordres.md, kept in `once`).
- Totals: watch-state `total` = all games ("total général"), `totals[game]` = that game ("total partie"), both added at
  step end. `backfill_totals()` ran once without a `totals` key: each watch.log `step end` went to the game whose agent
  folder began a Claude Code conversation within 2 min of the step's start (first timestamp of
  `~/.claude/projects/<...-agent-GAME>/*.jsonl`); unmatched steps stay in the overall total.
- usage.rs: read every 2 min; on 429 Retry-After, else 1, 2, 4, 8, 15 min; no `five_hour` → `limits` session entry /
  last value / 0 %; `limits[]` = model-scoped weekly limits (`weekly_scoped`). Snapshot windows never call it;
  `_USAGE="51,93"`.
- Agent screenshots `agent/<game>/shots/*.webp` (last `SHOTS_KEPT` = 30): lossless WebP method 4, 480 px, no filter, DMG
  in GBC colours (lossy blurs pixel art; tokens depend on pixel size only). DS/blind: both screens ×2 (512×768).

### Engine core and server ops
- Port 8765, else any free, written to `runtime/server.port`. Server alive = `runtime/server.lock` held
  (`games.server_alive`, `sys::server_alive`), never "a port answers".
- A detached dev-copy server must be `pythonw.exe` (venv `python.exe` opens a console).
- `press "a+b:n"`: 2nd button joins 4 frames later, both held n (16 = one step); START mid-step opens the menu after the
  step (Mew glitch).
- `reset` token in `press` (GB/GBC, `Game.reset_console()`, undocumented for agents): state run in a throwaway PyBoy
  whose `stop(ram_file=,rtc_file=)` yields battery RAM+RTC; a second throwaway boots with them; its frame-0 state is
  loaded into the live PyBoy (same object). Recorded as `K`. A loaded state's RTC jumps by real elapsed time (PyBoy).
- Named states: `./g save` (`save_named`) keeps ≤ `STATES_KEPT` = 50 per game (autosave apart); the excess goes to the
  recycle bin (`to_recycle_bin`: SHFileOperationW, FOF_ALLOWUNDO, no dialog; files stay on failure): never one cited in
  memoire.md or ordres.md nor the one just saved; others by the later of save mtime and last `./g load`
  (`states/<game>/states-used.json`), oldest first. The answer names what went and says "cite son nom dans memoire.md"
  to keep one.
- `fast_text()` per reader, called by `state` (Gen 1/2 wOptions, Gen 3 SaveBlock2 +0x14, Gen 4 options word before
  trainer name, Gen 5 block +0x600).
- `./g state` party lines show gender + held item; `bag:`/`league:` only for `state`. `league` (Hall of Fame): Gen 1
  `wNumHoFTeams`, Gen 2 `wHallOfFameCount`, Gen 3 FLAG_SYS_GAME_CLEAR.
- `./g box [n|all]`, `./g box goto <place>|goto equipe <k>` (one arrow per press, cursor re-read, max 60). `box all`'s
  list leaves items out; its last line `held_line` lists the stored Pokémon holding one (Gen 2+), for the template's
  "Objets à tenir" rule (an Amulet Coin forgotten on a boxed Togetic in Crystal, 2026-12-07).
- `emu.NdsEmu` (subclass of `MgbaEmu`, melonDS DS, BIOS in `cores/system/`). `NdsEmu.OPTIONS`: network off (else probes
  adapters), no cursor, fixed firmware name. Frame 256×384 XRGB8888, 59.83 fps; main RAM 0x02000000; state ~19.7 MB.
  Pointer spans the whole frame: bottom (x,y) = ((x/255·2−1)·0x7FFF, ((192+y)/383·2−1)·0x7FFF). Shared frame ≤256×384
  × `HD_MAX`² (`FRAME_SIZE`, sys.rs `SIZE`). Profiles `games._nds` by header code; .nds never hashed. Ops `touch x y [n]`, `drag`,
  `stroke "x,y …"`, `touch:x,y:n` in `press`.
- DS drawn by the graphics card (`NdsEmu(gl=True)`, the server only; `gl_video.GlVideo`): `picture()` = what the owner
  sees (× scale), `frame()` = 256×384 for the agent, the screen readers and the recordings (mean of the 4 middle pixels,
  low bits filled as the software renderer does). RAM, states and replays are the same as in software (Platinum, White);
  no such card, or `"gl": false` in dev.json = software, no HD card in F6. TRAPS: `melonds_render_mode` changed while the
  game runs freezes it (the scale can change); the "compute" renderer makes the RAM drift.
- Cracks (black lines between two pieces of a scenery, graphics card only): `gl_video.CRACK` → `FILLED` changes the
  core's layer program as it is compiled (`glShaderSource` intercepted): an empty 3D pixel between two drawn ones takes
  its neighbour's colour. Never drawn at ×1 (`NdsEmu.drawn` 3 for 1): a sprite's own one-pixel holes would be filled.
  Another core version: `test_gl_video` checks that the program is still there word for word.
- The picture goes to the shared memory in one copy (`GlVideo.read_into`; the height's high bit = rows from the bottom
  up): at ×6 the copies had slowed the game to 53 fps.
- DS cartridge saves: melonDS DS keeps the save only in the frontend SAVE_RAM buffer (`core.get_memory(0)`, 512 KB), no
  file. `NdsEmu` fills it from `states/<game>/battery/cartridge.sav` before frame 1; `stop(save=True)` writes it back.
  `emu.battery` = that file, so a recording's `boot.sav` is the DS save; `Replay.rom` puts it beside the ROM copy as
  `<rom>.sav` (DS and GBA; replay writes nothing). Selftest never stops emulators.
- Moving a save to another ROM (French → English): dump SAVE_RAM after an in-game save in the same process (savestates
  carry no flash), write it into the new core's buffer before its first frame. GBA: `Game()` loads the dev copy's
  autosave first.
- `blind` profiles (`BlindReader`): `server.Game.blind` refuses walk/goto/map/text/fight/run/catch.
- Gen 4/5 `fight` / `run` / `catch` keep play4's texts (`keep_said`).
- Functions missing from French GBA builds: match the English code (Thumb BL pairs and pointer-like words wildcarded),
  add to `funcs_extra`.
- Sapphire (FR rev 1, EN rev 2): `pokesapphire_rev1.sym` for both + `sapphire_rev1_lang.yml` (FR). Ruby's `funcs_extra`
  / `sym_fix` ported by code comparison; `sym_fix` `gRegionMapEntries` 0x083EEC98 in Saphir (the patch's is one entry
  early).
- `peek` gives `balls` in wild battles (`server.peek_balls`, `balls.window`): rows name, qty, mult, note, chance
  0..1|None, pick, master, allowed (= `balls.hard`). Cached ≤2 s per (foe dex/HP/status/turns, balls owned, menu).
- `./g event [nom]` (`Game.event`, `src/legends.py`): `family(name)` (gs, crystal, rs, emerald, frlg, dp, pt, hgss, bw,
  b2w2; '' for hacks/PMD). `EVENTS` (key, pokemon, item FR/EN, need, how; `opens`/`done` when nothing goes in the bag),
  `OUT` (impossible event mons), `NORMAL` (DS legendaries without event); `find` matches key/Pokémon/item, accent/case
  folded. Alone: lists states; with a name: reader `event_unlock(key)` ("" ok, else French reason), ticks 2 frames,
  records it as a loaded state (`journal.state_loaded`), reads `event_state(key)`.
- Rule: an unlock writes only what the distribution left (key item + flag/var/key), never the Pokémon. Agents try to
  catch every legendary, event ones included.
- Roaming legendaries: `state` key `roamers` (list; [] when none loose), printed `errants : …` by `play.roamer_text`
  (map + id, HP/max, status, kept-status note, shiny; `hp` None = "jamais rencontré"). They move on each map change of
  the player; template rule « Légendaires errants » tells the agent to reread the line. Readers:
  - Gen 2 `ram_gen2.roamers` (wRoamMon1-3: species, level, map group/number, HP u8, DVs BE word; group 0xFF = caught/KO;
    HP 0 = never met, DVs drawn at first battle; status not kept). Tests `test_roamers2`.
  - Gen 3 `ram3.roamers` (`ram3_layouts.ROAMER` 0x1C in SaveBlock1 at `LAYOUT[..]["roamer"]` E 0x31DC / FRLG 0x30D0 /
    RS 0x3144; place `sRoamerLocation` (EWRAM, same address EN/FR); `ram3_map.map_name_at`). Created at full HP, no
    "met" mark, so HP is always given; HP+status kept. Checked on live Émeraude Latias saves only. `test_roamers3`.
  - Gen 4 `ram4_menus.roamers` (`ds_layouts.ROAMER4` 0x14, SAVE4 "roamers": DP 0x73A0 ×3, Pt 0x7FF4 ×6, HGSS 0x68B4
    ×4; map = header id via `place`). No real save checked (offsets from PKHeX + decomps, injected RAM). `test_roamers4`.
  - Gen 5 `ram5.roamers` (B/W only; B2W2 none): `ds_layouts.ENCOUNT5` (SAVE5 "encount" BW 0x21B00) holds 2 `ROAMER5`
    (0x14); loose = active byte set and state (+0x2E) not 2/3; zone 0xFFFF = on no route (`map_id` "-", no "(-)" printed).
    Movement seen on White with an injected record; no post-event save checked. `test_roamers5`.
- Engine-played mini-games (reflex timing is out of the agent's reach):
  - `./g blend` (blender.py, R/S/E): `sBerryBlender` / R/S `gBerryBlenderData`, offsets in `LAYOUT`. TRAP: speed is
    added before A is read: press when `arrowPos+speed` is in BEST ([start+20,start+28), pos = (arrowPos>>8)+24).
    Pokéblock = changed slot of the SaveBlock1 case (E +0x848, R/S +0x7F8); refuses a full case. Trust callbacks, not
    the stale struct pointer.
  - `./g poffin` (poffin.py, D/P/Pt): heap block 0x1614 Pt / 0x15F8 D/P (B+0xC phase, pot B+0x29C: +0x58 direction,
    +0x68 stage, +0x74 speed); circles (128,100) 14 frames/turn under target speed, 45 above. TRAP: keys during fade-in
    are lost.
  - `./g voltorbe [n]` (voltorb.py, HG/SS maps 536/537): hidden cards from the board block (25 × 12 bytes, +0x14D deal);
    coins general +0x84. TRAP: ram4 touch-list shows a stale menu during the app.
  - `./g concours` (contest.py, R/S/E): move by `Contest.value`; ContestantStatus[4] × 0x1C; French tables `FRENCH`; A
    only during `A_TASKS`; pace ≥ x2 (`MIN_PACE`), play.py waits 900 s.
  - `./g fouille` (dig.py, D/P/Pt Underground): manager heap block 0xA00 ("UD"): B+0x208 wall spots (250 × 6), B+0x8DC
    objects grid, B+0x95E rock layers, B+0x9E7 strength (196), B+0x9E8 state; kinds 60..66 iron (never tapped). TRAP: no
    readable collision underground; teleporting the player crashed Diamond.

### Gen 1-2 readers
- Owned bits `wPokedexOwned` / `wPokedexCaught`. Gen 2 `pockets()` items/balls/key/tm.
- Options: Gen 1 `wOptions` (bits 0-3 delay, 6 style, 7 anim; Yellow 4-5 sound + `wPrinterSettings`); Gen 2 adds
  `wOptions2`, `wTextboxFrame` (G/S WRAM bank 1). French text speed "3 2 1" (3 = fast).
- Gen 2 `settle()` ignores cells with the blinking ▼ 0xEE (else every page waited max_frames).
- `Gen1Reader.map_objects`: wSpriteStateData1/2 slots 1-15 (facing +9: 0/4/8/0xC). Kind from `SpriteSheetPointerTable` →
  pret label; a PokeBall without item flag = thing. TRAP: a never-drawn sprite reads facing 0: use the `wMapSpriteData`
  movement byte (0xD0-0xD3). Yellow's Pikachu (slot 15) only while drawn.
- Glitch species → `GLITCH-0xNN`; Gen 2 0xFD `EGG`; MissingNo. dex 0. Trainer-Fly: cd2d = low byte of
  `wEnemyMonUnmodifiedSpecial`, cd2e = `wEnemyMonAttackMod`. MissingNo. freezes French Rouge/Bleu. Gen 2 clone: reset
  27+ frames after the overwrite YES (`press "a wait60 reset"`; Crystal untested).
- Crystal `./g event gsball`: PC mat events call `BattleTowerAction` 0x0B reading SRAM 1:0xBE3C (copy 0xBE44, no
  checksum); the op writes 0x0B to both, needs Hall of Fame. The scene fires on stepping back onto the mat. Gold/Silver:
  no event.

### Gen 3 readers
- Owned: SaveBlock2 +0x28. `pockets()` items/key/balls/tm/berries.
- TRAP: `gba_symbols` keeps the first of duplicate locals; `PREFER_SIZE` picks the 12-byte `sMenu` (Emerald 0x0203CD90).
- French task addresses: matched by code (`portfn.py` / `portaddr.py`), stored in `funcs_extra`; R/S French ≈ English
  Sapphire +0x218. TRAP: English names on French addresses can be wrong (`funcs_extra` wins). English
  `ListMenuDummyTask` is named ".gcc2_compiled." (first function of its file); `list_menus` accepts that address.
- `TASK_USEWATERFALL` in `funcs_extra` (Rouge Feu 0x08084CFC, Vert Feuille 0x08084CD0, Rubis 0x080874A0);
  `ram3.RS_FUNCS` maps Ruby's `SUB_8086F64` to it. Without it `text` returned mid-climb.
- Emerald moves save blocks as a battle starts (`gSaveBlock1Ptr` 0x2025a28 → 0x2025a70): one frame reads map (0,0);
  `walk_steps` checks for a battle after a map change.
- Options: SaveBlock2 +0x13 button mode, +0x14 u16 (text 0-2, frame 3-7, sound 8, style 9, scene 10). TRAP: written only
  when the menu is left.
- Start menu (`menu_actions`): sNumStartMenuActions/sCurrentStartMenuActions (FRLG sNumStartMenuItems/sStartMenuOrder),
  sStartMenuCursorPos; labels from the ROM {text, fn} table found by "POKéDEX","POKéMON"; empty = player name.
- `multichoice_labels`: ROM {list, count} table found by the first 16 counts (`MULTI_SIGNS`). List id from the script
  command before the script pointer (context +8): 0x6F at ptr-5 (id ptr-2), 0x70/0x71 at ptr-6 (id ptr-3); else task
  data[7] (Emerald/FRLG).
- `yes_no_labels` / `yes_label()`: the ROM's "OUI\nNON" / "YES\nNO" the code points to (agent notes say YES when `lang`
  is "E"). TRAP: `Task_HandleYesNoInput` ignores input 5 frames: `text` gives a menu 6 more. Emerald's save and starter
  questions are `yes_no`. No `choice` while the BG palette is all black (`screen_black`).
- R/S: `rs_question` = ROM text ending "?" within 0x20 bytes of the task function's address in its literal pool;
  `rs_labels` = the `count` ROM strings ending with the menu window's last text; box valid only if BG0 shows its border
  (`rs_frame`, tile 0x25E). TRAP: the menu window's text is read only while its pen row is drawn (u16 +0x12/+0x14).
  Off-field, a finished RAM text starting lowercase is dropped (reused buffer).
- `window_visible` drops columns covered by another window of the same BG unless the tile is the window's own
  (baseBlock+6 .. +w·h).
- Printers: `string_at` starts at the farthest address an aligned ROM word points to (`rom_refs`). Waiting after 0xFB
  shows the paragraph it ends. PokéNav call: skip window 0, remember/skip call printers; pen outside window size =
  stale; EXECUTEMATCHCALL = text waiting (`waiting_text`). `script_message` reads the ROM text when gStringVar4 was
  overwritten.
- FRLG intro: boy/girl labels in the literal pool just before `Task_OakSpeech_HandleGenderInput`; rival list = "new
  name" + 4 names from PrintNameChoiceOptions's tables.
- PC menus: `pc_strings` by content, entry flag = word before pointer in literal pool (Emerald 0x8AB, Ruby 0x84B, FRLG
  0x834); detected by `special` before the script pointer (center 0x109 / 0x106; player PC 0xFC/0xFD, FRLG/Ruby
  0xF9/0xFA) → `pc_player`, `pc_items`. TRAP: emerald_lang.yml's French ItemStorageMenuProcessInput is
  ItemStorage_ProcessInput. `pc_mail` table follows the item storage table; `pc` (Storage System, incl. R/S
  `Task_PokemonStorageSystem`) labels from the {text, description} table in its task's literal pool.
- PC item lists (`pc_item_list`, before `player_pc_menu`): `pc_items` / `pc_quantity` / `pc_item_action`. pcItems
  {id,qty u16}: Em/R/S SB1+0x498 ×50, FRLG +0x298 ×30. From the storage task's data[] (Em, R/S) or Task_ItemPcMain
  (FRLG; rows checked against pcItems names); Em `toSwapPos` +0x666, FRLG `moveModeOrigPos` +4. `list_menus` rows carry
  "task". R/S bag from PC DEPOSIT: `bag (dépôt au PC, ...)` (sScriptContext1Status 1 after special 0xF9/0xFA).
- `pc_mailbox`: E/FRLG ListMenu in task data (items +0, totalItems +0xC, scrollOffset +0x18, selectedRow +0x1A); R/S old
  gMenu box told by column 20 (item list 15). Rows: writer (+0x12), item (+0x20), first 3 words. SaveBlock1 mail[6+i]
  (36 bytes): Emerald +0x2BE0, FRLG +0x2CD0, Ruby +0x2B4C.
- Mail words: 9 easy-chat u16 `group<<9 | index`. Tables by content (`easy_chat_groups`): E/FRLG 22 `{words, numWords,
  numEnabled}`, R/S 22 pointers to back-to-back group data; "???" for a word not in its group (as the game). Ids
  identical across languages. `mail_read`: screen struct holds exit callback, own callback, mail pointer (E +0x20C, FRLG
  +0xDC, R/S +0xEC).
- Poké Marts: the script waits after `pokemart` (0x86 + u16 item list). `shop`, `shop_buy` (prices from items.json; R/S
  gMartInfo, E/FRLG ListMenu task), `shop_quantity`, `shop_message` (waits for A).
- Decoration shops: `pokemartdecoration` 0x87 / 0x88 accepted by `mart_goods` (decoration ids, u16 list ended by 0).
  Names/prices from ROM `gDecorations` (32 bytes, entry k = id k): FR Rubis 0x083F33F4, Saphir 0x083F2F24, Emerald
  0x085AA1F4; EN Ruby 0x083EB6C4, Sapphire 0x083EB73C, Emerald 0x085A5C08. No quantity box (straight to YES / NO).
- R/S BUY / QUIT = entries {0, 2} of the BUY / SELL / QUIT table (order list {0,1,2}, {0,2} follows it). TRAP: without
  this Rubis read it as `yes_no` and `text` pressed through Emerald's BUY / QUIT.
- Sell quantity box `shop_sell_quantity` (half price; right/left ±10, capped at bag count, down from 1 wraps): R/S
  `Task_BuyHowManyDialogueHandleInput` (data[1]), Emerald `Task_ChooseHowManyToSell` / FRLG `Task_SelectQuantityToSell`
  (data[8]); FR Emerald 0x081AD3CC, FireRed 0x0810A99C, Vert Feuille 0x0810A974.
- Region map R/S/E (`hoenn_map`): one RegionMap struct for Fly / PokéNav / wall map (Emerald `sRegionMap`, R/S
  `gRegionMap`, stays pointed after closing). Emerald secId +0, type +2; R/S secId +0x14, type +0x16; cursorPos u16
  +0x54/+0x56 (cell = x-1, y-2). Types 0 none, 1 route, 2 visited town, 3 unvisited, 4 Battle Frontier. On screen =
  cursor sprite in use at the struct's position (data[1]=2, data[3]=1), outside field/battle. `hoenn_layout` (28×15)
  found in ROM by the 16 towns' cells. Fly flags: towns = first badge flag + 8 + section; Battle Frontier 0x3A → 0x8A8.
- FRLG region map (`frlg_map`): pointers cleared on close. sMapCursor x/y s16 +0/+2, sec +0x14, type +0x16, dungeon type
  +0x18; sRegionMap = cursor-0x10 (type +0x4796: 0 item, 1 wall, 2 Fly); sSwitchMapMenu -0xC, sPlayerIcon +4, sFlyMap
  +0x18; sRegionMapGpuRegs set while unfolding (no input). Section grids = the ROM's only 2640-byte run of 0x58..0xC5.
  Fly flags 0x890+rank (0x58..0x62), PCs 0x63/0x64 → 0x8A2/0x8A3, islands 0x8F..0x95 → 0x89B+rank; the Sevii switch
  needs 0x845/0x846.
- `fly <lieu>` (`server.fly3` / `fly_open3` / `fly_to3`; ram3 `fly_places`, `fly_match`, `place_names`, `fly_refusals`,
  `fly_elsewhere`, `fly_region`): matches before pressing (`place_key` folds case/accents/punctuation; ROM name + the
  other-language ROM's), exact then substring; lists visited/unvisited; FRLG other region refused. First party mon
  knowing move 19. Refusals before any press: Fly badge (Hoenn 6th, Kanto 3rd), map type (gMapHeader +0x17 ∈ {1,2,3,6}),
  quoting `sActionStringTable`; R/S print via printer, so the game is asked and quoted. TRAP: wait 64 still frames first
  (a door warps ~60 frames after the step). Flow: START (≤3 tries), POKéMON, row, VOL, `fly_map3`, `map_keys` to the
  nearest cell, A; landing ends when only field tasks remain. `screen:` on the Fly map lists visited places with exact
  presses.
- Pokédex R/S/E (`hoenn_dex`): PokedexView rows {num u16, seen:1, owned:1}; count +0x60C, selected +0x60E, page +0x64A
  (1 entry, 2 search, 5 area, 6 cry, 7 size), tab +0x64D, START menu Emerald +0x64F, R/S +0x650. `dex_entries` found by
  heights/weights of entries 1..4 (0x20 bytes Emerald, 0x24 R/S/FRLG). Picture words: `DEX_WORDS`.
- Pokédex FRLG (`frlg_dex`): ListMenus (contents in ROM; list ids = species | seen<<16 | caught<<17); sPokedexScreenData
  pageNum +0x2B counts unseen pages too. French addresses in `funcs_extra` (`portfn.py`).
- Emerald PokéNav (`pokenav_menu`): on when a task fn == callback2+0x2C. gPokenavResources: currentMenuIndex +4 (0..5
  main, 6 map, 7 condition, 8 search list, 9 one, 11 Match Call, 12/13 ribbons), substructPtrs +0x10. Items are
  pictures: `NAV_WORDS` FR/EN. Match Call: substruct 17 windowState +0x888, names from ROM tables found by shape
  (`match_call_tables`). R/S PokéNav not done.
- Events (ram3 `EVENTS`, `event_state`, `event_unlock`, `field_locked`, `_key_slot`, `_poke` = the reader's only writer,
  via `emu._region`): key item in Key Items (qty XOR low 16 bits of the save key), never twice; flags SB1 Em +0x1270,
  FRLG +0xEE0, R/S +0x1220. R/S `eon` 275 + 0x853; Em `eon` 275+0x8B3, `aurora` 371+0x8D5, `oldmap` 376+0x8D6, `mystic`
  370+0x8E0; FRLG `mystic` 370+0x84A, `aurora` 371+0x84B. Game's own needs (not written): GAME_CLEAR 0x804 R/S / 0x864
  Em; R/S one trip only (0xCE); FRLG var 0x4076 ≥5. Refused in battle, off CB2_OVERWORLD, `field_locked()`, full pocket.

### Gen 4-5 (DS) readers
- Move lines (power, type, accuracy, base PP): the Gen 3 `moves.json` stops at move 354, so Gen 4 moves showed a "?"
  type pill (Close Combat, Shadow Claw, X-Scissor...). `damage_ds.move_basics(name, family)` reads the ROM's move
  narc (the same files as `move_table`; Gen 4 power +3, type +4, acc +5, PP +6; Gen 5 type +0, power +3, acc +4,
  PP +5; never-misses 0 / 101 both given as 0). ram4_menus `move_of` uses it for moves without a Gen 3 entry; ram5
  takes the whole ROM table (`move_types`, `full_pp`, `move_facts`; Curse a Ghost move), and its party moves (were a
  hard "?") go through `move_and_pp`. Checked: the user's Platinum Infernape and the foe's Garchomp, English White.
- Opponent's moves on its card (window only, `games.hide_foes` drops them for the agent): Gen 4 `enemies` turns the
  BattleMon's move_ids / pp into `move_of` dicts (max PP = the move's base, PP ups not known); Gen 5 `foe_moves`
  reads the battle structure's 4 BATTLE_MOVE5 (move, PP, max PP). Seen: Platinum wild Golbat (PP spent shown),
  White Cheren's Oshawott. A wild opponent's card stays folded (cards.rs: not in the battle's auto-unfold) except
  during a catch attempt. The window's balls table (`peek`'s `balls`, all gens) only once a catch was tried in this
  wild battle: `Game.catching` set by `catch` or any command naming a ball, cleared when the battle ends
  (game_peek.peek_balls); the agent's own BALLS block in `state` is unchanged.
- Play time (`playtime` [h, m, s], the team header's "Temps de jeu"): Gen 4 `ds_layouts.PLAY_TIME` at TrainerInfo
  + 0x22 (Platinum 0x8A in the general block, seen ticking; D/P, HG/SS 0x86 from PKHeX, not seen); Gen 5 the heap
  block tagged "playtime.c" ("DU" mark 0x14 before), data at tag + 0x18 (White seen ticking; B2/W2 assumed), place
  kept, rescanned at most every 5 s. Not in the save image near the team (0x3B428 past `save_at` in White).
- Team read mid-encryption (Gen 4 and 5 `party`): the field runs at 30 fps, so on every other frame the game may be
  halfway through encrypting again a team Pokémon it just read (Pokemon_ExitDecryptionContext clears the flags
  first): half its words scrambled. Seen in Platinum: Castorno rewritten every 2 frames, even standing still; the
  checksum failed (team cut at slot 2) or held with noise in the battle values (N.185, PV 13494/64391, XP < 0).
  `ds_common.whole` (level 1-100, HP ≤ max ≤ 999, XP within the level) + a slot that fails = its last whole reading
  by personality (`kept`; the first 4 bytes are never encrypted). `flags` bits 0/1 (decrypted in place) read as
  plain. Checked on the user's save: 900 frames walking, 900 whole teams.
- Gen 5 battle parties (ds_layouts.BATTLE_PARTY5, ram5.battle_party): per trainer 6 u32 pointers to BATTLE_POKEMON5
  structures + u8 count (0x1C each, trainers one after the other: mine, then the opponent's; twice, one per copy of
  the structures). Battle order: the ones on the field first (a switch moves the sent one to the front; B2 seen).
  `enemies` = the first N of each opposing party, N = Pokémon per side by the rule / number of opposing trainers.
  Rule: heap block "btl_setup.c" data u32 competitor (0 wild, 1 trainer), u32 rule (0 single, 1 double, 2 triple,
  3 rotation) (White single + double, FR Black / Black 2 wild). Rotation counted as 1 (the front one): not seen.
  TRAP (was): every opposing party member was listed as "on the field" (Cheren's reserve Purrloin: "PV adverses
  40/32", plural window title) and personality dedupe dropped the twins' second Purrloin (same PID) in a real double.
  Gen 5 `enemy` now follows the field (first one still up): `fight` reports "X est K.O., l'adversaire envoie Y".
- TRAP: personalities repeat (a copied test Pokémon; trainers' identical Pokémon). Mine are keyed by battle number
  = place in the team (`mine_ids`, `fight_pp_ids`; pid only as fallback). `fighters` = {0: team place of front()[0]}
  so `fight`'s "mes PV" is the Pokémon in front (it was party[0], and duplicates read the last copy: 18 for 17).
- Battle team screen (ram5.plist / team_screen, ds_layouts.PLIST5): heap block "b_plist_main.c" (size 0x2560, same in
  White, FR Black, FR Black 2); data +0 -> what the battle asks (+0x1F mode: 2 after a K.O., no back; 0 POKéMON
  command); cards from +4, 0x4C each (u32 Pokémon in the battle's team copy, species +4, HP +0x10, max HP +0x12;
  pointer 0 ends; card byte +0x14 is not the level); +0x1E9A card touched (6 = back), +0x2180 1 = a card's page.
  Touch: cards (64,24) (192,32) (64,72) (192,80) (64,120) (192,128); page's big button (128,70) = SHIFT (shows
  IN BATTLE / CANNOT BATTLE when it can't); back (240,172), dim after a K.O. `fight`/`text`/`state` stop there with
  Gen 4's battle_team / battle_team_page labels (before: A opened the K.O.'d card "CANNOT BATTLE" and looped 60 s).
- Gen 4 (`ram4.Gen4Reader`, `play4.py`, `rom4.py`, offsets from pret pokeplatinum/pokeheartgold): field system found by
  shape (→ map-object manager → back); player, map, 4 terrain pieces 32×32 (bit 15 blocked, low byte kind), `busy`.
  HG/SS `LAYOUTS["hgss"]`, character 0x12C B. D/P differ from Pt by 3 offsets. Gen 4 loads only the 4 pieces toward the
  player's quadrant.
- Team by shape: count 1..6 + 236-byte mons with valid checksum (rescan ≤2 s). Trainer/money/badges before team (Pt
  0x38, others 0x34). HG/SS body among `BODIES` (SS 0x0C); name field must be empty after the end mark.
  `Gen4Reader.party()` "item" from decode().
- Strings carry 0xB6F8D2EC; changed = said, short new = choices (Gen 5: 2-6). TRAP: flag the first look (`looked_texts`)
  or the first dialogue is lost. Gen 4 chars: see Text.
- `place`: map headers in code (24 B, events +0x10, place +0x12).
- Owned: bits after mark 0xBEEFCAFE (Gen 4 +4; Gen 5 +8 at team block +0x8800, B2W2 +0x8600 unverified).
- Options Gen 4: u16 4 bytes before the trainer name (frame bits 10-14); Pt keeps on leave, D/P and HG/SS need
  CONFIRMER. Gen 5: u16 0x600 after the team block; changes live. No save → None.
- Gen 5 (`ram5.Gen5Reader`, `rom5.py`, plays via `play4` hooks `UI`, `box_open`, `battle_menu`, `TEXT_ROWS`,
  `TEXT_GRACE`, `entries`): team by shape (u32 6, count, 220-B mons); empty team OK if the dex mark is present (`held`).
  Bag -0xA00, name +0x604, trainer id +0x614, zone +0x704, money +0x8400 (B2W2 +0x8300), badge byte +0x8404. Battle mon
  0x224 B, moves +0x104 ×14 B → `fight_pp`. Map chars 0x100 B, player number 255; flag bits 0/2 `on_map`, bit 3 `busy`;
  height `obj_at+12` (16.16). Party "types" via `types_of`.
- Gen 5 player entry: 1.5-tile tolerance like `slot` (coords not tile-centred after a door). TRAP: a stale player entry
  (flags 0xFFFF0000) precedes the real one; `slot()` rejects it. TRAP: after loading a state over another game's
  autosave, the reader finds the player ~100 frames later (wait150).
- Gen 5 heap blocks carry their source file name (header "UD" stored b"DU", name +0x14, data +0x2C): find by name
  ("box2_seq.c", "cursor_move.c", "app_taskmenu.c", "btl_field.c").
- The game decrypts a team Pokémon in place for a frame on zone change: `party()` keeps the last reading up to 1 s while
  the block keeps its shape.
- Gen 5 bag (B/W and B2/W2), from team block − 0xA00: items +0 (310), key +0x4D8 (83), TMs/HMs +0x624 (109), medicine
  +0x7D8 (48), berries +0x898 (64); 4 bytes a slot; no Balls pocket. `rom5.tm_moves`: 101 u16 in unpacked arm9
  (TM01..92, HM01..06, TM93..95 = items 328..425, 618..620; French Black 0x9AA20, Black 2 0x8CC94). `bag:` names a
  machine by its move.
- `rom5.World`: zones a/0/1/2 (matrix +4, place +26, events u16 +22), matrices a/0/0/9, maps a/0/0/8 (flags: 0x01 wall,
  0x10 water, 0x20 grass; ledges 0x72-0x75), warps a/1/2/5 (B2W2 a/1/2/6). "GC" maps: 2nd layer (`piece2`) → "=" where
  upper is walkable, differs, ground walkable; 0xBE walkway/pillar, 0xBF ramp.
- Gen 5 replaced maps (e.g. B/W bedroom after the first battle): `ram5.replaced` finds map files whose whole tile
  section is in RAM (`rom5.World.tiles_index`), at most once/s per zone; a piece whose file is not in RAM takes the
  in-RAM file in no matrix place that differs least (≤ 96 walls).
- Gen 5 heights: map tile = 4 u16 (slope, height-table entry, kind, flags); table i32 (16.16) in the field overlay,
  found via `ram5.HEIGHT_CODE`'s literal pool. Rule: flat step of ≤ 1 tile height walkable, 1.5+ not.
  `walk_grid.levels`; `play4.path` refuses flat-flat steps > 1.25 apart; sloped tiles connect to anything.
- Text: B2W2 dialogue buffer 0x500 chars without mark; 0xF000 0xBDxx/0xBExx = line breaks. `rom5.text` drops colour
  codes 0xFFxx. Pokédollar 0x1A8 → "₽". English Gen 5 yes/no labels overwrite the question buffer with end marks:
  leading end marks skipped. B2 builds yes/no labels inside the dialogue buffers over the question: a label alone or a
  name alone in a 64-char buffer is no line; text after its end mark is quoted from "…". Choice labels must be showable
  (nothing from U+2000 on except punctuation/symbols).
- A question stays known while nothing changes, a script runs, the player is on the map and labels are in memory: `text`
  says "un choix attend" instead of pressing A. Gen 4: a lone short new text (place name) is no choice.
- `BlindReader.word("yes"|"no"|"keep")`: the game's words by `games.GAMES[name]["lang"]` (keep: Gen 4 battle text 1216;
  Gen 5 a/0/0/2 file 16 B/W, 20 B2/W2, entry 7).
- C-Gear (`ram5.CGEAR` by family, offsets after the team block): B2/W2 +0x322E on, +0x322F received; B/W +0x3229 on,
  +0x3227 received; bit 2 of +0x601 follows "on". `state` line 1 says on/off when nothing else holds the touch screen.
  `ram5.cgear()` must locate the team first. Rule: agents answer NO when offered it (then YES to "Is that OK?"); play
  with it off.
- C-Gear's own power-button question is drawn only (no RAM text, map frozen): `cgear_box` sees its white boxes and tabs
  (touch 205 58 YES / 205 80 NO), sets `busy`, `menu:` hint from `ram5.cgear_ask()`. The post-YES message ignores A:
  touch 128 30. The WIRELESS panel closes only by touch 226 175. Power button: B/W 223 166, B2 200 180.
- Menus in memory (`Gen4Reader.read_menus`, each look and in `state` while a map script runs): entries are a
  game-allocated StringList (8 bytes: string ptr, number = index/item, -2 for cancel). Heap liveness: "UD" (u16 0x5544)
  0x20 bytes before the user pointer, "FR" (0x4652) when freed; freed StringLists have string pointers cleared. Every
  entry's string must be live and the list its own block (or numbered 0..n-1: HG/SS touch buttons embed it).
  String-template arguments look alike but have empty strings after the used ones: never a list.
- Cursor = struct pointing at the list: Menu (columns +9 × rows +0xA = n, window +4, cursor byte +0x15; checked first)
  or ListMenu (count u16 +0x10, window +0xC, scroll +0x2C + row +0x2E, owner +0x1C). Labels `start_menu`, `yes_no`,
  `shop`, `menu`; `text` stops on them. Menus are read off-map outside battles (Mart SELL `yes_no`); HG/SS X menu only
  on map (a fade shows its stale block).
- HG/SS touch lists: buttons may be numbered in any order of 0..n-1 (elevator: 6 0 1 2 3 4 5 7). Block B (heap size
  0x3B4): list struct +0xC, bg config +0x18, label windows from +0x54 (0x10 each: bg config, bg, left, top, width,
  height in tiles), cursor u32 +0x394, struct again +0x3A0 (what `list_cursor` finds). Centre = (8 left + 4 width, 8 top
  + 4 height). Spots dropped when a window's bg config differs.
- HG/SS X menu (`Gen4Reader.hgss_start_menu`): touch panel drawn even when closed (touching a button opens it directly).
  Heap block (size field 0x550): cursor u32 +0x14 (0..7, left column top-down POKéDEX, POKéMON, SAC, POKéMATOS, then
  card, SAUVER, OPTIONS, 8th = Safari/contest), label strings +0x474 (8 bytes apart), shown flags u8 +0x514, +0x51C 0 =
  menu takes keys / 1 closed. Button k touch at (43 + 81·(k//4), 35 + 40·(k%4)). TRAP: the block is freed during some
  scripts and recreated, reading "open" for one frame before init: open only if the previous look saw the same block
  with the same buttons.
- HG/SS YES / NO (`hgss_yes_no`, drawn, no strings): wide (script questions, nurse; block size field 0x3B4, task at
  +0x1C pointing back at +0x10, label windows +0x28 / +0x38 (bg cfg, bg, left, top, w, h tiles; bg 255 once answered,
  block stays), cursor u32 +0x394; touch 128 72 / 128 120) or small right-side (save; block size 0x88, touch-area struct
  at +0 (rects +4, count 2), cursor u8 +0x75; touch 232 96 / 232 128).
- Save window (`save_window`): values are a string template's args (place, trainer, badges, Pokédex, h, min); shown as
  an info note, not choices; no Pokédex part at 0. `trainer_name` is stripped (FR HeartGold has a leading space). Its
  question is a `yes_no`.
- Signboards (D/P/Pt, `signpost()`): field task +0xC = ScriptManager (magic 0x3643F; ctx +0x38: mode byte +1 = 2
  waiting, script ptr +8; msg bufs +0x44/+0x48); a sign's script waits with cmd `0x3B` or `0x3A`. `busy()` is false at
  signs so walk/goto pass through; `menu: panneau`. HG/SS signs use A: `signpost()` None.
- D/P/Pt Marts: the goods ListMenu's owner holds goods (u16 items, own block) at L (D/P 0x228, Pt 0x22C), count L+4,
  screen byte L+7 (4 list, 6 quantity, 8 YES/NO, 9+ clerk messages: A passes), item L+0x1A, qty L+0x1C, max L+0x1E,
  price L+0x20.
- HG/SS Marts: own touch screen, no strings; struct found by shape (pointer to a live u16 goods block of exactly its
  size, count byte +8, every id with name+price). Screen +0xA (3 goods, 5/7 quantity printing/set, 10/11 purchase
  printing/YES-NO, 12-13 messages), item +0x1C, qty +0x1E, max +0x20, price +0x24, cursor u32 +0x28 (place 0..5 on the
  page), +9 first good of the page (0, 6, 12…). TRAP: count is a byte; read as u16 it broke from page 2. Left/right past
  a page edge moves page (same row), up/down wrap in page; a short last page can put the cursor on an empty cell. The
  quantity box sets one digit at a time (left/right = tens/units). While the clerk's question prints (screen 5 ~150
  frames; YES/NO screen 10 ~60) keys are ignored: the label tells to `press "wait150"` first. `shop_message` = clerk on
  the touch screen (`text` presses A).
- Prices (`rom4.item_prices`): ROM item data (Pt `itemtool/itemdata/pl_item_data.narc`, D/P `item_data.narc`, HG/SS
  `a/0/1/7`; 34 bytes/item, price u16 first). No file for unused "???" items (D/P 112-134, Pt/HG/SS 113-134, HG/SS also
  428): file = item number minus unused ones before it. TRAP: indexing by item number was 22-23 files off from the
  Adamant Orb on.
- TM table: 100 u16 in arm9 (TM01..92, HM01..08 = items 328..427), found by its first eight moves; shown as `CT70
  (Flash)` in shops and bag.
- Battle: mon found via a team member's species+moves; HP, PP +0x2C, status +0x6C overlaid on team. Doubles: my1, foe1,
  my2, foe2; touch panels mirrored (left = 2nd ENEMY); `target_screen`, `switch_ask` (answer "continue" at 128,150).
  `battle` = 2 trainer: run/catch refused. `battle_menu` tells FIGHT from a red YES by the blue NO below; Gen 5's (red
  disc) only checked when `on_map` is false.
- Wild vs trainer: Gen 4 wild when the foe's trainer id equals the save's (trainer block +0x10 TID/SID; BattleMon +0x74)
  or the leading mon's (a traded leader made every battle a trainer's); Gen 5 vs team block +0x614.
- Double battles (D/P/Pt/HG/SS): battle context = fighters table − 0x2D40; its first 4 bytes = per-place command state
  (places 0 mine, 1 foe first, 2 my second/partner, 3 foe second): Pt/HG/SS 1 command menu, 3-4 moves, 5-6 target, 7-8
  bag, 9-10 team, 11-12 run, 0x0D-0x0E chosen, 0x11 game-chosen (Encore); Diamond one less from moves on. Table − 0xBA4:
  each place's team index; +0x3EC battle team order; +0x68 personality. BattleSystem (+0x30 → context) +0x68.. points to
  each place's battle team copy. TRAP: the save's party is only written at battle end; `battle_copy` gives current
  HP/PP/level/moves.
- `battle_turn()` = who chooses + what the touch screen asks; `fighters` maps places to team indexes (personality, then
  species/moves; unknown = partner). Picture: my first = left, foe's first = right. Battle table found by personality
  first, and must start in a used heap block (a mid-battle reload after a learnt move read it two slots off). `to_menu`
  allows 80 presses after a move (40+ texts in one turn).
- Target question: read from panel colours (lit orange foe / pale mine; Diamond darker; unlit grey differs per game).
  TRAP: never sample the cancel bar at (128,180), inside the ANNULER text on HG/SS.
- Battle team / forget screens = one heap block of 0x20A0: +0x1FA2 open card (team table +0x3EC), +0x208D open move
  (0-3, 4 new). `battle_team` / `battle_team_page` (from the picture; Pt/D blue on lavender, HG/SS green on cream,
  fainted orange): after a K.O. no back button; `fight`/`text` stop there.
- Move-forgetting screens (`forget_move` / `forget_page`): no strings, told by picture (green/red/blue shares + purple
  top band absent in the battle bag item page); cursor = pure red corner; moves/PP from the learning Pokémon. `text` and
  `fight` stop there (A,A,A would forget the first move). D/P colours assumed.
- `learn_move`: two touch buttons (red rows 40..100 → touch 128 60, blue 112..160 → 128 130); learner = team mon named
  in live strings; question = live string ending "?".
- Switch question (Gen 5 touch screen): `ram5.switch_ask` knows B2's grey 0x79 frame and Black's white 2-px lines (y
  34/76/82/124), button middles must be dark; `text`/`fight` touch keep (`UI["keep"]` = 128, 104). Gen 5 `enemy` stays
  the trainer's first Pokémon all battle, so `fight` reports a new foe whenever it answered.
- Gen 4 events (ram4): key item in Key Items (bag+165×4: D/P general +0x8B8, Pt +0x8C4, HG/SS +0x8D8) + var
  `0x4043+event` = magic (`SystemVars_CheckDistributionEvent`, cmd 0x28B D/P/Pt, 0x222 HG/SS). D/P/Pt Darkrai 0x1209,
  Shaymin 0x1112, Arceus 0x1123 (Pt also Rotom 0x1103); HG/SS Lati 0x06F2. Items 452 Oak's Letter, 454 Member Card, 455
  Azure Flute, 536 Enigma Stone. Vars 0x4000+i at D/P +0xD9C, Pt +0xDAC, HG/SS +0xDE4; flags D/P +0xFDC, Pt +0xFEC,
  HG/SS +0x10C4. The game re-checksums on save. HG/SS True once var 0x4083 ≥1. Refused off-map / `busy()` / battle.
  Game's own needs: GAME_COMPLETED 0x964, National Dex.
- B/W Victini (ram5): Liberty Pass item 574 + key: `[save block 52 +0xB8+4×kind] XOR trainer id (MyStatus +0x10) ==
  table[kind]`, kind 1 = 0x0132B536 (same in all four BW ROMs; B2W2 have own kinds). Block 52 = money/badges (`misc`,
  team block +0x8400). The item alone does nothing. State True also once 494 is caught. B2W2: no event. Liberty Pier is
  a rail map: `goto`/`map` do not work, presses do.

### Mystery Dungeon
- `ram_pmd.py`: Sky (`SkyReader`, pmdsky-debug) and Red Rescue Team (`RedReader`, pret/pmd-red). All addresses are the
  European ROMs (US ROMs unverified). Floor 56×32; `walk`, `goto` (8 ways, no corner cut), `map`, `fight [k]`, `use k
  [m]`. `walk`/`goto`/`fight`/`use` refuse while a menu or list is open; `text` stops on them. No Pokédex/boxes:
  `{"none": true}`. No icons.
- Mon data: Red moves +0x118, belly +0x13C/+0x140, held +0x60, status +0xA8/+0xAC; Sky moves +0x124, belly
  +0x146/+0x14A, held +0x62, statuses +0xA9.
- Bag/money: Sky 0x022A4164 (50×6 B) / 0x022A54F8; Red 0x0203AA20 (20×4 B) / 0x0203AC80.
- `ready` byte (Sky +0x11, Red +0xF): 1 = waits for a key; `step` re-presses 3×30 frames.
- Cursors: Sky moves 0x020B079A, menu 0x022AB5AD, target 0x022AB5B3; Red 0x02030EB0 (all menus). `open_menu` waits for
  the light-blue menu edge.
- Move ranges: Sky waza_p.bin (26 B, u16 +4); Red MoveDataEntry 0x24 B (EU 0x60AA84, found by base PP).
- Options: Sky 0x022AB9E0 (+9 frame type), B leaves without keeping; Red 0x0203ACE0.
- Font bytes 0xBD / 0xBE = ♂ / ♀ (cp1252 ½/¾): Sky through `SkyReader.signs`, never a bare cp1252 decode (species cache
  textes-C2SP.json v4); `RedReader.clean` maps them and strips button pictures.
- `text` waits up to 30 s while a scene continues (screen black/fading, Red player actor s16 +0x5C != -1, no actors), 2
  s once Red's player is free (Sky 5 s), 80 rounds; says "relance text" when it gives up. Red #P waits for A; "#c"+byte
  dropped.
- Script vars: Red descriptors 0x080BD5EC (values 0x02000A88+offset), Sky 0x0209DDF4; SCENARIO_MAIN gates shops
  (Electivire (8,1), Chansey (12,1)). Ground scripts SCRIPT/T01P01A/*.ssb disassemble with Sky's opcode table
  0x02318FF0.
- TRAP: a batch over few states can read a dungeon state as out of dungeon (dungeon lookup time limit).

Red (European ROM):
- Dungeon = heap block of 56×32 tile pointers; var 0x0203D580 0 outside. Names from ROM pointer tables; language = table
  most present in memory (`language()`); game language byte 0x0203D240 (0 en..4 es).
- Message box: state 0x02030754 / text 0x020307A8; a multi-page box with identical text per page needs the progress
  pointer 0x020307A4 (= msg_on + 0x50), Red has no msg_progress.
- Question menu: items 0x02030C50 (12 bytes: text, action, string id +8), cursor u16 0x02030C78. TRAP: fixed menus name
  answers by string id (bit 15: RAM table 0x0203D110; else entry id-1 of the language's ROM list; list pointers
  0x080BE2D4; entry = u16 halfword count incl. itself + text). `RedReader.choices`, `string_id`.
- MenuStruct: items +0, cursor +0x28, count +0x2C, waiting = -1 at +0x40/+0x44 and byte +0x48 = 1. Lists
  (MenuInputStruct: row +0x18, rows on page +0x1A, per page +0x1C, page +0x1E, pages +0x20, all +0x22) via pointers (0
  when closed): Kecleon Shop 0x0203D2F0 / Wares 0x0203D2F8 (goods 0x0203AC50 ×8 / 0x0203AC70 ×4: item, number), bag
  0x0203D300, Bulletin Board 0x0203D3BC, Job List 0x0203D3C4, dungeons 0x0203D3F0.
- Wigglytuff Club / Bank / Kangaskhan / Gulpin work pointers 0x0203D35C, 0x0203D2E0, 0x0203D320, 0x0203D34C. TRAP: list
  blocks stay allocated after closing; a list is open only while its window has a width. `walk`/`goto` refuse while any
  is open. Wigglytuff list kinds 0/1 (0x08022C40) are dead/debug code.
- Shared list windows: team list (IWRAM 0x03001B60), moves, Remember and Check IQ lists share window 0 and stay alive
  under dialogues/each other. A block's MenuInputStruct +0 = window number, window template (x, y, w, h) at +0x44; a
  list counts only while its window has the template's x, y, w; the team list is ignored while a moves/Remember/Check IQ
  block is open.
- Gulpin's Remember: pointer 0x0203D350 (0 closed): +0 Pokémon, move ids u16 from +8, MenuInputStruct +0x348. List block
  byte +0 mode: 1 Gulpin's, 2 forget-a-move (5th row = the move to remember; string 1907), 3 field menu's. Moves lists
  give PP as base/base outside dungeons (move data +0xC).
- Move Info page: pointer 0x0203D354, move u16 +8, template x y w +0x6C. Descriptions: ROM pointer table, a word per
  move (EN 0x0824CFE0, FR 0x0825CD48; found via Focus Energy (74) text), in the language of the names read. Range =
  string 250 + move data byte +0x19; Type = 1 + byte +6.
- Check IQ: pointer 0x0203D318: +4 Pokémon, skill ids (byte each) from +8, cursor +0x24; name = string 916 + id; ★ = bit
  id of the Pokémon's u32 +0x20. IQ Info page: pointer 0x0203D31C, skill byte +4 (following bytes not cleared from the
  field menu), template +0x30, text = string 940 + id.
- Missions (0x14 bytes, pret WonderMail): board 0x0203B508, Job List 0x0203B5A8 (8 each). Strings: dungeon name = string
  720+2d, objectives 2984..2989. Titles/info from u16 text tables indexed by (seed+dungeon)&0xFF and (seed+floor)&0xFF;
  difficulty from per-dungeon floor tables, rank = min(diff//2, 6). Item data ROM 0x085B0950 (0x20 each: buy +4, sell
  +8).
- Mission floor text per dungeon data (ROM 0x08271D98, 16 bytes): byte +0 1 = floors go up ("8F"), 0 = down ("B4F");
  format from ROM 0x08565C80 [2·lang + down] (Q_LANG). Item-to-find = "Near %s" (string 2966). Info description by kind:
  specials 1..3 string 2979 + special, 5/6 strings 2978/2979, 7 child pair u16 +4, 8 friend pair u16 +6, 9 love
  0x081B5104[v%6]+0x081B5110[w%6], escort 0x081B50D4[v%20]+0x081B50FC[w&3], find/deliver
  0x081B511C[v%22]+0x081B5148[w%22]. Specials 1..3 show reward "???". Special 4 (byte +2 = 4): texts not in ROM;
  accepting the Wonder Mail (0x0802F524) copies 40/120 bytes into the missions block (word 0x0203E520 → 0x0203B4B8) at
  +0x190 / +0x1B8, one pair for all special-4 missions; probably dungeons 0x2B..0x2E (event mails).
- Ground: lives 24 × 0x1F0 from 0x03001B84 (player slot 0, box 1/256 px +0x144, flags +0x11C); objects 16 × 0x1C4 from
  0x03001B88 (box +0x124); events/exits 32 × 0x20 from 0x03001B90 (flags +8: 0x40 on touch, 0x20 A in front; box +0xC;
  script +0x1C).
- Collision `*(*(0x03001B70)+0x544)`: 1 byte/8-px cell, rows of 256, cell (0,0) at +0x405; bit 7 blocks the player; 0x90
  = shop counter (talk across it). Place size +0x498/+0x49C (TRAP: +0x58C/+0x590 is stale after a place change), camera
  +0x478. Level u16 0x02000AB4; levels table ROM 0x082792B4; place name = string 3300 + place. European script commands
  are 0x18 bytes (pret 0x10).
- Ground behaviour: `state` shows place, cell and a 25 × 13 grid (`#` `.` `@` `N` `o` `=` counter, `D` exit, `!` story
  trigger); `goto` plans box steps around blockers and exits (not `!`), reports the new place after an exit;
  `GROUND_LEAD` releases a frame early (coasts 2 px); `ground_align` snaps to cells; `place_block` names the blocker.
  0x83BF 0x83C4 = "Poké". Not read: board titles, Storage/Bank menus.
- Travel map: work pointer 0x0203D1A4; 28 nodes × 0x50 at +0x4018 (+0 shown, +2 s16 per direction → node or -1); current
  node +0x4A18; node name string 3271+n (27 = base). Windows 0x0202CFD0 (0x18 each) tell map from list. TRAP: press
  sequences hold the first key 4 frames, so `walk dx dy` presses diagonals together.
- Friend Areas: FA_DATA 0x08272AF8 (places, sale kind, price); recruits (0x0203D704, 0x58 each) slotted by area in order
  of places; owned areas byte per id at 0x0203ACA0; on foot level 105+id.
- Title save window (`RedReader.load_screen`): word 0x0203D484 (0 closed); kind u32 +0 (7 Continue, 6 quit rescue, 8/9
  delete); MenuStructs every 0xCC from +0x84; game-formatted values 0x24 bytes each from +0x394.
- Cartridge save: the straw's save event fires only at night, when the player's box walks into its event box (flag 0x20,
  0x080B0648; last event kept at +0x13E, refires only after leaving). Script op 0x3A (yes/no) then op 0x3C process 14.
  mGBA states carry the 128 KB flash save: loading a state restores it.
- Ground Summary: pointer 0x0203D388: MenuInputStruct +0 (page u16 +0x1E, pages +0x20), page kinds u32 from +0x34 (1
  Status, 2 Stats, 3 Features, 4 IQ Skills, 5 Info; titles strings 1297, 1298, 1301, 480, 481), recruit s16 +0x48, data
  S at +0x4C: species +0, types +0x1A/+0x1B (name ids 0x08272DD8), abilities +0x1C/+0x1D (texts 0x08272F0C, names
  0x08272E72), HP +0x28/+0x2C, level +0x30, exp +0x34, Atk/SpA/Def/SpD +0x38..+0x3B (held-item boosts +0x3D..+0x40),
  leader byte +0x3C (else Tactics +0x58, names 0x0827353C), held item flags +0x24 bit 0 / id +0x26, joined place +0x20
  (u16 at 0x08273354 + 4·id), IQ s16 +0x42 (stars string 0x0827376A[IQ//10]), status bytes +0x5C (12, names
  0x0827300E[b], 302 + b), IQ skill ★ bits 3 bytes +0x54; window number +0xE4, template +0xEC + 0x18·n + 8. Species
  data: word 0x0203D70C → ROM, 0x48 bytes (size +9, Friend Area +0x16). Next-level exp: cached exp table of the last
  species asked (s16 0x0203A568, 12 bytes/level from 0x0203A570). Body shared as `summary_page(S, page, pages, kind,
  name, sub)`.
- Dungeon screens are found by return addresses at sp−4 on the IWRAM stack (0x03007A00..0x03007C00; sp was 0x03007A38
  everywhere) plus WINDOWS geometry. A stale one could in principle give a wrong line.
- Dungeon Summary / Check IQ (`RedReader.dungeon_summary_info`, first under `screen:` in a dungeon): 0x08065284 runs on
  its own stack frame: kinds u32 sp+4, S sp+0x1C (refilled per page), page/pages sp+0x118/+0x11C, frame found by the
  word at a = a − 0x114 (pointer to S at sp+0x130), template sp+0xB4, summary entity = word at sp+0x114. IQ Skills
  listed: k 1..23 with IQ ≥ s32 at 0x082723F8 + 4k. Cursor: row u16 0x02030EB0 (MenuInputStruct 0x02030E98). Info ids:
  IQ skill byte sp−0xC, status byte sp−8 (status text mapping not found). Status Info (`status_help`): string u16
  0x082730C0[b], looked up by title in keyword table 0x082731C8.
- Nickname (`dungeon_mon_name`): team index = byte +0xA of monster data (entity +0x70); dungeon team copy after recruits
  (RECRUITS + 0x58·413): 4 × 0x64 (flags +0, level +3, species +0xE, HP +0x10/+0x12, name +0x58).
- Dungeon menus (`dungeon_menu_info`): texts from per-language (Q_LANG) ROM tables from 0x081CD218 (strip the leading
  placing code). Shared MenuInputStruct 0x02030E98 (row +0x18, rows +0x1A, page +0x1E, pages +0x20). Team entities:
  dungeon +0x1357C. Member menu actions u16 every 4 bytes at 0x02030ECC, count 0x02030EF4 (TRAP: stale after close,
  trust only with the window).
- `dungeon_moves_info` (0x080668A4; ret 0x0806697F list / 0x08066C19 move menu; page sp+0xDC, pages sp+0x108). Move = 8
  bytes from data+0x118: flags +0 (2 linked, 4 partner ★, 8 set, 0x20 sealed), id u16 +2, PP +4, Ginseng +5; max PP =
  move data +0xC. Greyed: no PP, sealed, Taunt/Encore. Names `game_move`. Move to forget: 0x080677C8 (ret 0x08067851
  list / 0x08067981 menu); read before Others' list (same window).
- Items list (`dungeon_items_info`): pages s16 at 0x020312D0, count 0x020312E0 (0/1 toolbox, only if dungeon +0x65B; 2
  ground; 4+k member k's held item). Item = flags (1 present, 2 shop, 8 sticky, 0x10 set), qty, id (money 0x69: qty
  indexes u32 table 0x08272458). Names from game table 0x0203E478 + 4·lang (`game_item`), so they follow the game's
  language byte (TRAP: `bag:` still follows `language()`). Item menu's item: byte 0x020312C0 (1..20 toolbox, 0x80
  ground, 0x81 leader, 0x90+k member). Sub-screens (item menu, "to whom", Info) told by return addresses. Member menus
  have no item row. `bag:` is empty without toolbox. `RedReader.item_descs` gives descriptions in the played language;
  never fall back to Gen 3 texts.
- Message log (`dungeon_log`): 20 × 0x40 ring at dungeon +0x1C070, next index s16 dungeon +0x16; byte 0 used, 1 message
  start, text +3; scroll s32 0x02031280. Shown in `state` while window 0 is at x2 y15 w26 h5.
- Menu info box (`dungeon_box`): Belly 16.16 rounded up (TRAP: `faim` says 99 where the game shows 100), weather byte
  dungeon +0xE264, play time word 0x0203E50C.
- Others screens (`dungeon_others_info`): options byte 0x02031370 + row; Mission objectives = string u16 0x08271CF0 + 4
  · script var 0x14 (`story_var`). `objective_jobs`: kind = dungeon +0x678 (0 story, 1 mail rescue not done, 2 jobs);
  JOBS 0x0203B5A8. `dungeon_recruits_info` (Others row 5 if dungeon +0x658): two 0x4FC pages, species s16, colour bytes
  +0x350 (6 yellow = joined this run; red's meaning inferred), count +0x4F8. `last_outing_info` (ret 0x080892A5): record
  at dungeon +0x1CE98. `stairs_info` (ret 0x0806822D): Rescue Point / Warp Zone / Stairs.
- Dungeon `state` line (`RedReader.read_state`) writes floors like `dungeon_floor` ("Tiny Woods B3F"); team lines show
  max PP from move data.

Sky (European ROM):
- Ground actor 0x250 bytes: kind word 0x30 before box (1 player), centre 0xE8 after (`G_KIND`, `G_CENTRE`);
  `ground_walk` 1 px/frame; read only outside dungeons.
- Windows 0xE0 slots at 0x022A921C: +0 code, +4 rect, +0xC contents, +0xB6 != 0 on screen, +0xB8 = -1 takes keys. Codes:
  0x0202F77C dialogue (box = contents + 0x78), 0x0202B8BC choice, 0x0202AEF0 menu, 0x0202CAFC paged list, 0x022BD7B4 bag
  list, 0x02030DDC help/number (bank number via 0x020B0774). Choice items at contents +0x198 (0x104 each), cursor +0xC0;
  lists +0xC0..+0xD4 (row, rows, per page, page, pages, all). List rows are drawn by code: `list_rows` rebuilds them
  from data. Help scroll boxes and Infos windows give title/text as text numbers in their contents; list title = u16
  +0x20 of list contents.
- Message box: heap struct, text +0xB0, state at -0x0C, answers at +0x800. TRAP: closed dialogue boxes keep text and
  waiting state; Sky takes only a 0x0202F77C window with +0xB6 != 0. Boxes wait for A in states 8-13; large +0x18 =
  narrator line (taken only while waiting); `msg_progress` (+0x20) must not move for "same box". `[M:T0]` colon,
  `[M:T1]` speech bubble, `[M:S0]` Poké.
- `lone_question`: last loaded text (0x022A6320 record) if it ends with "?"; [string0] from `typed_name` (0x020B075C →
  name at +0x14).
- Texts by number (`SkyReader.game_text`): text n = string n-1 of MESSAGE/text_f.str (text_e.str for English);
  placeholders filled from args; [C] pages joined " | ". TRAP: find a dialogue page in bytes (a note 0x81 0xF4 is 2
  bytes, 1 sign).
- Town overlay table 0x0238AC80 (15 bank, 22 Kecleon, 23 Kangaskhan); storage 0x022A44EE, Kecleon goods 0x022A5494 /
  wares 0x022A54D8, money 0x022A54F8, bank 0x022A5504; prices BALANCE/item_p.bin.
- Bag capacity (GetCurrentBagCapacity 0x0200EE2C): 1 until a story flag; items past it are ignored by the game, `bag:`
  lists only capacity.
- Team lists show the members table 0x022AC720 via roster s16s at 0x022B5F76, NOT the active-team copies at 0x022B5A8C.
  Egg (`SkyReader.egg_line`): species 0x022A5508, days left 0x022A550C.
- Name keyboard (`SkyReader.keyboard_line`, `kb_work()`, window 0x0202FD50; stops `text`, blocks walk/goto): word
  0x020B070C → 0x1E8-byte heap work (valid until the next keyboard): +0x15 mode (0 ECR replace, 1 INS), +0x16 page (0
  ABC, 1 À accented), +0x18 cursor = column·6 + row (column 0 commands rows 1..5 ABC, À, ECR/INS, EFF, FIN; columns
  1..13 keys), +0x1B max letters (10), +0x1C typing place, +0xF8 pointer to name at +0xFC (cp1252 + 0xBD/0xBE,
  0-terminated; block validated by this pointer). Arrows wrap rows/columns, skipping empty cells.
- `type` op (`ram_pmd.type_name`, `./g type "Zek" [--add] [--fin]`): refuses (nothing pressed) when no keyboard
  (`SkyReader.keyboard_open`), on the name's question, unknown signs (' → ’, " → “ ”), too long, or `--fin` with an
  empty name. Keeps the common prefix, moves the typing place to the end ("r+right"), erases with "b", then BFS shortest
  path (`kb_path`) per sign + "a"; each press verified in the work and retried (≤3, 24 frames), stops with "regarde
  l'image" on mismatch. `--fin`: start + one "a" only (a second would answer the question). TRAP: in a full name the
  typing place stays on the last letter (+0x1C = 9), treated as the end. play.py: `--add`/`--fin` recognized inside
  quoted text; bare `./g type` errors (stdout, exit 1; stderr isn't UTF-8 under Git Bash); `./g type ""` erases.
- Perf: `SkyReader.language()` uses one prebuilt regex of all names (~850 `bytes.count` passes took 1.1-1.7 s every 5 s
  and froze the server).

### Maps, minimap, movement
- Speeds measured (Emerald, 6 tiles, Route 110): walking 99 frames, running (`walk_run`: B held, a press per
  step) 56, Mach Bike with today's per-step presses 104 (it never speeds up), Mach Bike held 37-46 but rolls on a
  tile after the release. TRAP: holding a direction through a straight run (tried, reverted) gained nothing over
  276 walks/gotos (+2 % frames: a wall waits 24 frames before giving up) and walked over map exits and scene
  triggers the per-step walk takes. The template tells agents to stay on foot and ride only where a bike is
  required (cycling road, mud slope, Acro rails and bumpy slopes, which goto rides).
- full_map schema (all gens): rows, warps, exits, objects `{x,y,kind,facing,trainer?,thing?,what?}` (one 'N' each),
  colors, kinds, labels, player_icon, optional elev / bridges / acro / origin. `./g map` shows `!` (trainer not beaten),
  'H' Headbutt / 'C' Cut trees (blocked), a berry line, a "choses :" line; goto rows keep 'N'. TRAP: `server.peek`
  forwards only some keys. TRAP: `server.map_view` text starts at (0,0) (empty lines on the DS overworld).
- Objects: Gen 1 `map_objects` (Gen 1-2 readers); Gen 2 wMapObjects (16 bytes) / wObjectStructs (0x28); Gen 3 kind by
  graphics id (ball 59 RSE / 92 FRLG), facing ObjectEvent +0x18; DS `map_objects()`. Gen 3 objects spawn near the camera
  only: full_map adds MapEvents object templates (24 bytes: localId, kind +2 (255 clone), x +4, y +6, flagId +0x14) as
  `N` unless their flag is set.
- Named things: objects carry `thing` (a `games.THINGS` key) and `what` / `what_en` (`games.thing()`): Gen 1/2 from the
  sprite's pret label (`THING_KEYS`, labels kept in `_sprite_labels` by `sprite_kinds`; Gen 2 bedroom decorations
  "doll"; a Poké Ball that is no item ball "ball"), Gen 3 from the graphics id (ram3 `THING_NAMES`, pret
  OBJ_EVENT_GFX_*), Gen 4/5 from ram4 / ram5 `THING_GFX` (Gen 4 boulder, rock, cut, sign, mailbox, snowball, decor; Gen
  5 boulders only). `./g map` lists "choses : rocher (Force : le pousser) (5,1), (3,7) · …"; play4's `what` = the same
  French name. The minimap names them on hover and draws boulder (grey, light top), rock (brown, crack), Cut tree ('C'
  crown), sign, statue, sheet, amber stone, doll, greyed ball; others a grey block.
- Trainers ("new"/"beaten"): Gen 3 script starts `trainerbattle` 0x5C, flag 0x500+id; Gen 1 `map_trainers` (ROM trainer
  headers); Gen 2 `trainer_flag` (object type 2); DS scripts 3000-3999 (5000-5999 double partner), Gen 4 flag 1360+n at
  `FLAGS_AT`, Gen 5 bit `TRAINER_BIT0`+n. Scripted leaders/rivals: no key.
- Berry trees (`kind:"berry"`): Gen 2 `fruit_tree` (`fruittree` opcode from ROM, wFruitTreeFlags); Gen 3 `berry_tree`
  (movement 12, SaveBlock1 berryTrees E +0x169C / R/S +0x1608); DS `berry_object` (script 2800; D/P/Pt patches 14 bytes
  at general +0x20C4 Pt / +0x1E84 D/P, moisture < 51 = water; HG/SS Apricorns +0x2064). TRAP: a written patch shows only
  after a map reload.
- Phantom warps hidden: Gen 3 blocked/behaviour-0 tile (warps fire only from warp behaviours); Gen 1 door rule; Gen 5
  rail-coord and walled warps; Gen 4 `door_used` keeps a 'D' only with a warp on/before (`DOOR_WAY`)/beside it or a
  trigger; Gen 2 not filtered.
- Gen 1 warp rule (`warp_rule`/`warp_usable`): door list (`DoorTileIDPointers`, ends 0) or warp list
  (`WarpTileIDPointers`, ends 0xFF), else `ExtraWarpCheck` (front tile per facing in `WarpTileListPointers`, or map-edge
  mat); failing warps dropped (16 in all ROMs). TRAP: full_map draws 'N' for hidden slots.
- Gen 2 full_map (ram.py): `wOverworldMapBlocks` (width `wMapWidth`+6), tileset collision 4 bytes/block,
  `CollisionPermissionTable`. Ledges 0xA0-0xA7 sit on the cell stood on (hop 2 cells); side walls 0xB0-0xB7/0xC0-0xC7
  exported as "elev" levels (`elevation()`). Warps only on collision 0x60/0x68/0x7x, events read from ROM
  (`wCurMapWarpEventCount` is stale). French `Tilesets` = English offset +0x15. TRAP: `wOverworldMapBlocks` is shared
  (PC, pictures): live blocks used only if 3/4 match ROM. Colours from VRAM + `wBGPals1` once `screen_matches`. goto =
  goto_full BFS.
- Agent's picture of a DS: the top screen alone (`Game.top_only`) when free on the map, and on D/P/Pt's region map (Fly,
  Town Map: `server.map_panel` knows the touch screen's pale panel + orange magnifier by its picture; zoomed in, the
  panel describes the place: both screens). HG/SS and Gen 5 pick the place on the touch screen: both.
- DS map in a battle: a Gen 4 game unloads its terrain (`land()` has no piece) but keeps the map's number and characters:
  `full_map` then takes the pieces around the player from the ROM (`rom_land`, `rom_piece`; same tiles as the memory's,
  checked in Platinum). Not in `land()` itself: `grid` / `walk_grid` (the agent) still say "not on the map". Gen 5 reads
  its terrain from the ROM anyway, but its state says "off the map" at (0, 0): `peek(with_map)` puts the place and the
  tile back. Gen 2 and 3 keep theirs in memory. Test: `tests/test_map_battle.py`.
- DS minimap colours (`ds_ground` + `ds_model`, Gen 4 and 5; since 2026-12-26): each 32×32 piece is drawn from the ROM,
  with its 8 neighbours (their trees and roofs stand over its edges; Gen 4: the matrix's heights, u8 × 8 units), leaning
  like the game's camera (`LEAN` 0.6: height moved north), 8 px a tile, a tile = the mean of its middle at its ground's
  height (`heights`: seen from above where it can be walked on, the nearest such tile elsewhere). Without light: ×
  `ds_photo.light_of`'s light of now (DAY until read). Files: see the module's notes (area → texture sets, buildings'
  archives inside / outside, Gen 5 "AB" packs, building numbers big-endian, z northwards).
  A thread draws (`Ground.work`, ~0.25 s a piece, no game frame above 16.7 ms measured); a new map is plain for about
  a second. Nothing on disk. Seasons (Gen 5, four areas in a row, lights 4n..4n+3): the game keeps the season it
  entered the map in, so it is read in RAM (the one of the four 10-byte area records loaded; in a battle
  `balls.situation5`), the month's only as a last resort. Checked against the top screen: Route 223 median error 3/255,
  White's Accumula 7 in autumn (17-29 in the other seasons); all pieces of Platine, Diamant, HeartGold, White, Black 2
  read: 97-98 % whole, the rest (mostly unnamed maps) lack a texture: their undrawn tiles stay nan → photo, else plain.
  TRAPS: uint8 overflow in alpha textures (formats 1, 6); photos are WORSE than the drawing (fog, night, a low indoor
  camera shifts tiles), so they never go over it. Test: `tests/test_ds_ground.py`.
- DS photos (`ds_photo`, the former source of those colours, now only where a piece cannot be drawn; the light is still
  read by `photograph(take=False)`): the 3D maps have no per-tile colour, so `ds_full_map(photo=…)` overlays
  colours photographed from the top screen. Camera = field+0x24 in Platinum (found by shape elsewhere: sin²+cos² of
  half fov = 1, aspect 0x1555): fx32 fovSin, fovCos, aspect, near, far, position +0x14, target +0x20 (= the player's
  object position; distance 0x29AEC1, angle x 0xD602, fov 0x5C1). Each top-screen pixel's ray meets the ground at the
  target's height; pixels within 0.3 tile of a tile's middle average into it. `track` (Game.step, every frame once
  `_photos` exists) keeps the camera of the last LAG+1 frames: the picture is LAG=2 frames behind memory (measured
  walking: Platinum 1 = 2, White 2; the field runs at 30 fps), so photos are taken walking too (every 0.5 s at
  most, with that older camera); none for SETTLE=90 frames after a jump > 2 tiles (door fade). Also needed: on_map,
  not busy / signpost / battle / open_menu, picture not flat. Skipped: characters' tiles and the one above each,
  the player's 3×4 around (between two tiles while walking). TRAP (fixed): needing to stand still (two looks 1.5 s
  apart) left the overworld green in real play. 4 colours kept per tile,
  channel median (banner, start menu voted out); `photo_gaps` fills unseen tiles with ≥ 3 photographed neighbours.
  Stored `runtime/ds-photo/<game>/m0.json` (overworld) / `m<matrix>-<map>.json`, every 30 s. Checked in Platinum
  (Jubilife: doors, lamp posts, paving on their tiles); D/P and HG/SS untested (no photo if the camera is not found).
  TRAP (fixed): Platinum's 3D top screen has a 1-pixel frame of its clear colour 0x242424 on all four edges; a tile
  cut by the edge kept only those pixels (≥ 6), so rows of dark tiles crossed the minimap (Route 223), and the
  lower-middle median of 2 colours kept the dark one. `BORDER` = 2 px left out at each edge; `EDGE_GREY` values
  dropped when a stored map is read. White has no such frame.
  Time of day: each kept colour carries its light (`pack`: r, g, b in half 31sts over the 24 colour bits; 0 = unknown,
  taken before 2026-12-25) and `Photos.colours` gives the whole map in the light of now (`all_relit`, 60 000 tiles in
  ~55 ms when it changes; `DAY` until it is read). TRAP (was): raw colours kept, so at dawn only the tiles on screen
  turned to day. `lit` = the DS's lighting on level ground: light 0 × (diffuse·fall + ambient + specular·shine) +
  emission, at most 31 (without the specular part every night was 15 % too dark). Gen 4: AreaLightManager at Platinum's
  field+0x4C (templates of 48 B, current index +8, attributes +0xC: direction +0, light 0 +0x18, material +0x20), found
  by shape in D/P, HG/SS (untested). Gen 5: heap block "field_light.c", light of now +0x35E, direction +0x366,
  material +0x37E (it slides from one hour to the next). Rain / snow fog (Gen 4 FogManager, the pointer before the
  light's) is taken off per tile by its depth; > 75 % hidden = kept raw, unknown. Measured 1 h / 12 h / 18 h, mean
  error of 255: 2-6 clear, 5-25 under rain, White 3-14 (40-80 without). To test an hour: patch the state's "RTC."
  section, BCD yy mm dd dow hh mm ss at +0x1B and +0x2E (hh | 0x40 from noon).
  Gen 5 (`camera5`): no known pointer; the whole RAM searched (at most every 5 s) for the shape (fov sin 0x576 in
  B/W, cos, aspect 0x1555), position words 7-9, up 10-12, target 13-15, target within 3 tiles of the player (aimed
  ~1 tile ahead indoors, on him outdoors), cached and rechecked each look. Ground = the player's fy; standing = his
  fx / fz on the tile middle; camera words unchanged between the two looks. Key `m<matrix>` for an outdoor matrix,
  `m<matrix>-<zone>` for a one-piece one. No open_menu check (the X menu is on the bottom screen). Checked in the
  English White (Pokémon Center inside and out, the town around). ~10 ms per photo.
- ram5 `slot`: an entry with zone 0xFFFF (a stale copy at 0, 0, English White's Pokémon Center after a whiteout) is
  no character: the scan found it before the player and the whole map read as empty.
- Gen 3 `PlayerAvatar.flags`: 1 foot, 2 Mach, 4 Acro, 8 surf, 0x10 underwater. `step_press` holds until the tile
  changes; B only on foot. `walk` waits for `stepping()` to end.
- Gen 3 elevation: block bits 12-15 (1 water, 3 land, 4+ above, 0 transition, 15 both); ObjectEvent +0x0B nibbles =
  current / previous level. Mismatched levels block; a surfer lands only on level 3; Surf starts only from previous
  level 3. full_map gives `elev`; goto's BFS state is (x, y, level, surfing); Gen 1 keeps old rules. `plan()` won't
  enter a land 'N' from water at another level (lands beside).
- Map symbols: `#` other-level edge tiles and water with collision bit (most water has none); `~` currents 0x50-0x53;
  rails/bumpy slope 0xD1, 0xD3-0xD6 collide on foot (`=`); muddy slope 0xD0 south only (`/`); waterfall 0x13 `|` (goto
  stops at the foot with a hint).
- Surf: goto water→land only; goto to water names the nearest level-3 bank (searched backwards incl. waterfalls);
  surf-only land: goto re-plans boarding from a bank (`banks_of`) and names it; unreachable targets end at "closest
  reachable point". Waterfall: enter going south only; question only facing north.
- Acro Bike: rails 0xD6/0xD5 along their axis; isolated 0xD4/0xD3 by side jump (B + direction within 4 frames,
  `Game.side_jump`); bumpy slope 0xD1 (`%`) by bunny hop only (B held ~50 frames, then a tile per hop,
  `Game.bunny_hop`). Long grass 0x03 stops bikes (`long_grass`). Mach Bike: muddy slope climbed north with 1 tile of
  run-up (`mach_climb`); goto re-plans after overshoot. Hints name the bike that reaches a target.
- Gen 3 last-step battle: if PlayerAvatar.tileTransitionState is still 2 after 12 frames or a script runs, wait up to ~5
  s and report "battle started" / "interrupted by a dialogue".
- Gen 1/2 field message (Repel wore off, trainer, phone call): `field_message12` = box on rows 12-17 (┌ row 12, └ row
  17; Crystal's map sign is on rows 0-3). `walk` checks it before each step, on a blocked step and ≤12 frames after
  the last step; returns "interrupted by a dialogue after N steps | lu : <text> (./g text)". Before (2026-12-05) each
  goto after "Effet du REPOUSSE terminé." timed out ~17 s with "stopped at": agent chains looked hung. Yellow / Green:
  the box opens empty, its letters come later (waited for).
- Messages nobody asked for, all generations (`surprise.py`): `quote` adds `| lu : <text>` to a goto / walk stopped by a
  message (DS: waits for the box, then `look_texts`; Gen 3: `note_text`); `Ears` listens during `press` (only what comes
  after a direction key, not what the player's A opens): the next keys often close the message. `press` is therefore not
  a `quiet` op. Gen 3: the message on a walk's last step used to answer "blocked".
- Items beside the way (`ground_items.py`): goto / walk / press (when the player moved) / state end with "objet au sol
  (x,y) à N pas : ramasse-le" for the item balls reachable on foot within `NEAR` 15 steps; each said `TELLS` 4 times a
  visit (state: always). Before, only `./g map` listed them and agents walked past. DS `goto` onto a person or an item
  stops beside it, turned to it (it used to say "chemin bloqué plusieurs fois"). Picked up in play: Emerald, Platinum,
  Crystal; Gen 1 and 5 not seen.
- Great Marsh (Platinum maps 507-509): behaviours 0xA4 mud, 0xA5 deep mud, 0xA6 mud with grass, 0xA7 deep mud with
  grass = walk_grid `,` `:` `"` `%`. Measured: 30 wild Pokémon in 805 steps on 0xA6, none in 824 on 0xA4. Deep mud
  holds the player at each tile: a field task whose work (+0xC) is 2 then the turns made (`Gen4Reader.sunk`, not
  `busy`); two ways in turn, the 7th press frees him that way, one way held never does (`play4.wade`, called by
  walk_dir). `path` counts such a tile as 10 steps.
- Repel steps left: `reader.repel_steps()`, `repel` in the state (`Repousse : N pas restants` in `./g state`), notes by
  `repel.told` on goto / walk (≤ 25 steps, way longer than what is left, ran out). From Gen 2 the game refuses another
  one while it works: the note says to use it right after. One byte: Gen 1 wRepelRemainingSteps, Gen 2 wRepelEffect;
  Gen 3 var 0x4021 (FRLG 0x4020); Gen 4 `SAVE4.repel_steps` after the roamers (+7 Pt, +4 D/P, +5 HG/SS); Gen 5 Encount
  block +0x31 (B2/W2 +0x2D). Never walked: D/P/Pt/SS English, Soul Silver, Black, Black 2.
- Gen 3 region map cursor: 5 frames/cell, repeats while held: a normal press (10 frames) = 2 cells, `hold:right:2` = 1
  cell (`map_keys`).
- Emerald Battle Pyramid: runtime map = 4× layout; `backup_map`/`full_map`/`walk_grid` take size from the runtime map.
  Exit = behaviour 0x0D; objects from SaveBlock1 +0xC70.
- Door waits: `walk` ≤80 frames, Gen 4/5 `goto` ≤150.
- DS full_map (`ram4.ds_full_map` from `walk_grid`), sent from "origin" only (overworld coords span the matrix). Zone
  type from header (D/P/Pt +0x16, HG/SS +0x15, Gen 5 zone +0x1E). DS goto/map/walk stay in play4 (`self.ops`). Gen 4
  MapObject 0x128 (HG/SS 0x12C): +0x10 sprite, +0x20 script, +0x28 facing, +0x38 data. Gen 5: sprite u16 at -0x30,
  script at -0x28 from tile x; events: char entry 0x24, warp entry 0x14 (coord type +6: 1 = rail). TRAP: HG/SS land
  permissions start at 0x14 + u16 @0x12.
- Battle box (window): a team card goes under the VS only with `active` on its party entry. Gen 1-3 set it in their
  readers; Gen 4 from `fighters` (place → party index, `ram4_battle.enemies`) in ram4 read_state; Gen 5 from
  `front_fighters` in ram5 read_state: the first `RULE_FIELD[rule]` of the battle party (2 double, 3 triple) at
  places 0, 2, 4 (Gen 4's even places) → team slot. Checked: Platinum Luxray vs Tentacruel, White single trainer;
  Gen 5 doubles only by unit test (no double-battle save). Tag battle: battle numbers mine 0..5, partner 6..11
  (`PARTNER_IDS`, assumed from foes at 12..23, not seen), opponents 12..23; a partner's structure goes to
  `partner_at`, not foes, and halves `front_fighters`' count. Gen 4: a place no team member fills is a partner's.
- Overworld filler pieces (matrix cells naming no map: Gen 4 map id 0, Gen 5 zone 0xFFFFFFFF, White files 104 / 106)
  are loaded like real ones, all blocked tiles of kind 0 in Gen 4: full_map drops them (`ram4_field.no_filler`,
  ram5 `full_map`) so they show as "hors carte", not a band of "obstacle" (Route 223's west side, x 800..831).
  walk_grid keeps them for the agent.
- Rooms in a big piece (Lucio's room, Platinum map 183: a 17 x 13 room in a 32 x 32 piece, the rest walkable tiles
  of kind 0 the top screen shows black): `ds_map_base`'s flood went through the gap of the bottom wall (an object
  stands there) over the whole piece, shown beige (unphotographed floor), the room in a corner. Indoors the flood now
  stops at tiles photographed black (`VOID`: every channel ≤ 8; the void set is in the cache key). The window paints
  the map view black (`minimap::AROUND`) and centres a map smaller than the view (`view`). server.map_view (the
  agent's text) still floods the whole piece. Once every tile's colour is known (`solid`), the box is the whole drawn room,
  walls and unreachable parts included (an Elite Four room's lava), rooms apart in the same piece left out.
- Gen 4 ledges carry the collision bit (0x8038 east, 0x803B south): `cell` checks ledge first.
- Seamless zones (`Gen4Reader.seamless`): D/P/Pt outdoor zones with matrix 0 (u16 +2 of map header) share coordinates;
  HG/SS matrix id u16 at +4 (towns/routes 0, buildings their own). goto/walk/`walk_dir` cross edges (Gen 5 via
  `ram5.seamless`); doors still stop.
- HG/SS walking Pokémon (map object 253) is no obstacle for `goto` (the player swaps with it), not drawn as `N`.
- Gen 5 ledges: one press jumps 2 tiles; flag word bit 0x400 clear while moving (`moving`); `walk_dir` counts tiles and
  waits for the jump; `goto` gives it tiles, not route entries. `FLASH`: top-screen brightness swing = wild battle
  coming.
- Gen 4/5 wild battle start: the map stays during the flash; `play4.battle_start` waits (≤150 frames on map, ~400 off),
  read twice. `walk`/`goto` say "interrompu".

### Battles, catching, balls
- `reader.hp_bars()` (Gen 1-5, every frame, ~50 µs, never raises): [("player", party slot, HP) / ("enemy", index, HP)] as
  the game draws its bars; a bar off screen is left out. Checked frame by frame, 0-3 frames ahead of the picture. The
  bar moves 1 HP a step (`gauge_hp`: 24.8 fixed point under 48 max HP). Gen 3/4 move the bar first, the real HP drops
  2-16 frames after it arrives; Gen 1/2/5 the real HP first. Where: Gen 3 `gBattleSpritesDataPtr`+0x0C, 4 × 0x14 bytes
  (Ruby / Sapphire fixed 0x02017850; TRAP: French FireRed's `gHealthboxSpriteIds` is wrong in the table, the bar's own
  sprite id is used); Gen 4 health box at BattlerData+0x28, found from read_state's battle look; Gen 5 gauges after the
  heap tag `btlv_gauge.c` (0x80 bytes, 0x84 in B2/W2). TRAP Gen 4: state 1 is also the EXP bar (command 0x19); HP is 0x18. Not seen in play: Gen 1 battles, Gen 5
  triples, partner battles.
- TRAP for test copies: `cores` / `data` junctions write into the live install (melonDS flushes `cores/system/
  firmware.bin` at each stop, the icon cache fills `data/icons`): give the copy its own `cores` and `data`.
- Gen 1/2 battle HP (`ram_base.Reader.battle_hp`): the active Pokémon's `hp` / `status` come from wBattleMon (species,
  level, max HP checked): the party copy is only written back by UpdateBattleMonInParty (its card stood still until
  the next message). `hp_shown` (only while the bar is on screen, `hp_bar`): the bar's pixels as drawn (DrawHPBar
  tiles: Gen 1 label $71 $62, empty $63..full $6B; Gen 2 $60 $61, $62..$6A; label at (2,2) foe, (10,9) player, checked
  in Red/Rouge/Blue/Yellow ROMs), the player's from its box number ("8/ 21", row 10), the foe's HP of its pixels, real
  HP once the bar reached it. Real HP drops at the hit, the bar ~1 px/frame later: Axoloto 32→27 shown 31, 29, 28, 27.
- Failed escape (`run` in a wild battle still on after it): `Game.escape_note` appends "fuite REFUSÉE PAR LE JEU"
  (agents took the game's "Fuite impossible!" for a guard of ours and retried with `force`), the two Speeds and
  the next try's odds (`escape_chance`: Gen 1-2 mine × 32 / (theirs / 4 mod 256) + 30 × tries, sure past 255;
  Gen 3-5 (mine × 128 / theirs + 30 × tries) mod 256; sure at equal or more Speed), tries counted per opponent
  (`_run_tries`). Party Speed, not the battle-modified one: approximate. Not added when RUN could not be picked.
- `owned` on opponents (`Game.mark_owned`); `ENEMY` lines end "déjà capturé" / "JAMAIS CAPTURÉ"; `./g state` lists every
  ENEMY.
- The agent never gets the hidden part: `games.hide_foes` keeps what the battle screen shows (species, nick, dex, level,
  HP, status, types, owned, shiny, `ev`), applied to every `handle` reply and in play.py (speed and sound answer with a full peek); only
  window peeks carry moves, stats, ability, nature, item.
- `ev` on opponents (Gen 3-5, `fiche.mark_yields`, called in `handle` before `hide_foes`): EVs their K.O. gives, from
  the species' base stats (Gen 3 table; DS ROM personal file `ev_yield`, u16 at +10, 2 bits a stat); ENEMY line
  ` · EV : +2 Vit`. Not hidden information: it depends on the species only.
- `foe_party` (only `battle` = 2, party order, `ram.ball_state`): Gen 1 `wEnemyMons`, Gen 2 `wOTPartyMons`, Gen 3
  gEnemyParty. Gen 4: battle type u32 before the context pointer (bit 3 partner, 4 two foes); four `Party *` at +0x38
  (`copy_ptr`), [3] valid only with bit 3/4; values from battle data (XOR by PID unless decrypted flag); a failed read
  keeps the last per PID. Gen 5: one 0x224-byte struct per mon of every party; +0x19 = 6 × client + index (12..17 foe;
  18..23 assumed); moves at +0x104 stored twice (test writes set both).
- `unowned_guard` (game_battle.py) refuses `fight`/`run` against never-caught species and wild shinies (`fight k
  force` / `run force` bypass); status moves allowed; `fight k` passes when the `reader.max_damage(k, i)` bound < foe
  HP (None = refused).
- Shiny (`shiny.py`, the games' own tests): Gen 2 DVs (defence = speed = special = 10, attack bit 1), Gen 3-5
  otId / personality xor < 8 (a wild one carries the player's ids). On boxes, the team (Gen 2, 3) and opponents
  (Gen 2 wEnemyMon DVs, Gen 3 gBattleMons otId, Gen 4 BATTLE_MON ot_id, Gen 5 the battle party copy's pid / ot).
  `hide_foes` keeps `shiny` (the screen shows it); the ENEMY line says "★ CHROMATIQUE" (`play.shiny_note`);
  `balls.pick(rare=True)` takes the best chance whatever the price (never the Master Ball). Checked live in a dev
  copy: Crystal's red Gyarados (Lake of Rage, really shiny), an Emerald Skarmory made shiny in its battle copy; Gen
  4/5 not live (no wild-battle state). Template rule: catch a wild shiny always, `save chromatique-<espèce>`.
  No duplicates otherwise (template "Pas de doublon", 2026-12-07): Crystal's agent once balled a 2nd Geodude
  (DVs aea6, not shiny) because its Metapod could not hurt it; Gen 1/2 balls go by `press`, so only the rule
  stops it — switch or `run` instead.
  Cards: three twinkling gold stars (`cards.rs shiny_sparkles`, a 1.4 s cycle, repaint every 40 ms while shown),
  no word; the box bubble writes "Shiny" (FR and EN).
- Shiny pictures (`icons.py`: `<dex>s.png` / `<dex>sb.png` beside the normal ones, the `shiny` file says they are
  written; `icons.path(name, dex, shiny)`, used by `dress` and boxes; the window needs no change). Gen 2: the same
  front pics with PokemonPalettes' shiny pair (+4). Gen 3-5: the PARTY ICON recoloured (the owner's choice: never
  the battle sprite), these games having no shiny icon: `recolour` gives each icon colour the shiny colour of the
  nearest normal battle colour (weighted RGB 3/4/2; tried opponent / hue-weighted spaces: worse, Gyarados brown);
  Gen 3 also leaves out battle colours under 2 % of the front pic (`icons_shiny3.colour_use`: Charizard's orange
  otherwise lands on its flame). Palettes per generation: `icons_shiny3` (gMonPaletteTable / gMonShinyPaletteTable
  found by content, tags species / species + 500, LZ77), `icons_shiny4` (pokegra narc: 6 files a species, normal 4,
  shiny 5; Pt's ROM also has D/P's archive: pl_ first), `icons_shiny5` (a/0/0/4: 20 files a species, normal 18,
  shiny 19). Approximation, not the games' art: Lucario's dark icon stays dark. All installed games: every species
  has its shiny picture, 1-2 s a game. Spec hidden imports list the three modules (imported by name).
- TRAP (agents): `server.Game()` always calls `icons.build(name)`, CLAUDE_POKEMON_NO_ICONS only guards item_icons:
  a dev copy's Game writes the live data\icons through its junction (Gen 3 agent, Dec 2026). Disable icons.build or
  point icons.ICONS elsewhere in agent scripts.
- Pokérus (`pokerus.py`: high nibble strain, low nibble days left; 0 never, days > 0 infected, strain and no days
  cured): on the team's cards (Gen 2 party_struct MON_PKRUS, Gen 3 misc substructure, Gen 4/5 block D, now
  decrypted by `ds_common.unshuffle`). Card: an outlined violet "PKRS" while infected (a filled lavender pill read as
  the Flying type), a small violet smiling face once cured (`pokerus_cured`). Checked on a dev copy's Crystal save
  with the bytes set (none of the four autosaves has it).
- Damage bounds: Gen 3 damage.py; Gen 1/2 damage12.py (TRAP: Gen 2 badge type boost +1/8, in no RAM stat); DS
  damage_ds.py (move tables from narc; weather Gen 4 BattleContext +0x180, Gen 5 "btl_field.c" block). TRAPS Gen 5:
  items/abilities written mid-battle do nothing; two weather copies.
- Exp. Share (Gen 2-5, `EXP_SHARE_HELD`) is wasted on the fighting lead; Gen 1 EXP.ALL works from the bag.
- `fight k [cible]` (DS doubles): cible 1/2 = ENEMY line, 3 = ally; default the foe with fewest HP. One command per
  Pokémon; handles no-choice moves, Encore, no PP. `run` leaves move list/target with B. `play4.to_menu` returns False
  on team screen / moves / target.
- Gen 3 battle yes/no: opcodes 0x67, 0x5A, 0x5B at gBattlescriptCurrInstr, cursor gBattleCommunication[1]. R/S
  `forget_move` from summary struct 0x02018000. Wally's tutorial (BATTLE_TYPE 0x200) is no menu. TRAP: at battle start
  gBattleMons holds the previous battle; check personality against gEnemyParty.
- Gen 4 battle end: the foe slot is emptied before exp texts; `battle_end` presses A (~85 frames, waits for the map)
  until the map returns, stopping at two touch buttons.
- Gen 4 move to learn after a KO (`learning_move()`): a move name alone in a live string that the fighters don't know;
  then `switch_ask` False, `two_choice` covers it, `fight`/`text` stop with touch points (red top 128 60, blue bottom
  128 130; first A only shows the cursor). The battle keeps its own team copy (test writes must hit every copy). HG/SS
  colours assumed like Pt. Gen 5 move-to-learn uses the switch question's buttons: `ram5.keep_label` checks the lower
  label; `switch_ask` = picture + label. D/P buttons darker than Pt: hue test.
- Badly poisoned (status bit 7 alone) reads PSN in `battle_mon`, `ram4` party, `ram5`.
- `balls.py`: `Game.mark_balls` adds `balls` lines in wild battles; `play.fmt` prints a `BALLS` block (chance per owned
  ball, marked pick, chances when weakened/statused). Wild double battle: no BALLS block, `catch` refused while two foes
  stand.
- `./g catch` throws `balls.pick`: best chance; among balls within 5 points (and ≥ 4/5 of it) the cheapest, then most
  owned. `catch <name>` via `balls.find` (EN/FR words or game name, partial OK; ambiguous/unowned: lists, throws
  nothing). `balls.thrown` = the ball whose count dropped.
- RULE Master Ball: never auto-picked (even as the only ball). `catch master` only on `balls.hard` (legendary in
  `LEGENDS` or catch rate ≤ 5), else needs `--force`. If chances or the bag list/cursor can't be read while one is
  owned, throw nothing (`balls.has_master`).
- Non-first ball: Gen 3 `server.catch3` steers by the `menu` line; Gen 4/5 `play4.catch`/`ball_slot` reads the battle
  bag page from memory (`balls.bag_screen`; the game remembers the page), pages with arrows, touches the slot, USE. Gen
  4/5 first ball: BAG → Balls → ball → USE by touch (~2 s per screen).
- Gen 4 « Dernier objet utilisé » (the battle bag's long bottom bar, `balls.LAST_ITEM` (104,172)): a touch opens the
  item's page, USE at the same place. `balls.last_item4` reads it: BattleSystem +0x5C bagCursor, item u16 +0x1E, pocket
  +0x20 (0 HP/PP, 1 status, 2 balls, 3 battle items), kept only while the battle's bag still holds it (a used-up item
  has no bar). Found on French Platinum (Hyper Ball, then Guérison); DP / HGSS assume the same layout (pokeplatinum),
  untested. Gen 5 (`balls.last_item5`): heap block tagged "myitem_savedata.c" (the bag cursor, alive all game), item
  u16 at tag +0x18+0x28, pocket +0x2A, index in the pocket +0x20; the same bar ("LAST USED ITEM", same touches, then
  the Pokémon to use it on); found on English White (Oran Berry, Fresh Water, Poké Ball), Black / B2W2 untested; the
  item must still be in the save's bag. `balls.last_item` picks the generation, `balls.last_note` is the `state` text.
  `catch` takes BAG → bar → USE when it is the chosen ball (White: 1st throw by the pocket, next ones by the bar);
  `state`'s battle `menu:` names it with its touches (for repeated potions).
- Formulas (pret, verified by trial counts): Gen 3/4 a = rate·ball/10·(3H−2h)/(3H), ×2 sleep/freeze, ×1.5 other; caught
  > 254, else 4 shakes at 1048560/sqrt(sqrt(16711680/a)) of 65536. Gen 5 in 4096ths, ×2.5 sleep/freeze, 3 shakes,
  critical capture. Unread conditions count ×1 and say so.
- Gen 3 balls (vs pret `Cmd_handleballthrow`): Net 30, Dive 35 (underwater map), Nest 40−lvl (min 10), Repeat 30, Timer
  turns+10 (max 40), Luxury/Premier 10, Ultra 20, Great 15, Poké 10, Safari 15. R/S exclude badly poisoned from ×1.5
  (`facts3` reads status1 +0x4C). Catch rate from ROM base stats (found by Bulbasaur's bytes), Timer turns
  `gBattleResults` +0x13, Dive `gMapHeader.mapType` 5. Unexplained: Repeat Ball on an owned species always catches in
  French Emerald/FireRed (even rate 3); code says ×3; left ×3. TRAP: consecutive 1-frame waits share 3 of 4 throw RNG
  values: measure throws 61 frames apart.
- Gen 3 Safari (`server.safari3`, `safari_wait`): own `state` block; `gNumSafariBalls`; chance from
  `gBattleStruct->safariCatchFactor` +0x7C (Em/FRLG), R/S fixed EWRAM 0x02016089; rate = factor×1275/100. `catch` =
  cursor on BALL (1st command) + A; other balls and `fight` refused; `run` works on R/S (`safari_menu3` names handler
  `bx_battle_menu_t6_2`).
- Gen 4 balls (vs pokeplatinum/pokeheartgold): Dusk 35 at time 3/4 or terrain 5 (cave), Dive 35 terrain 7, Quick 40 if
  totalTurns<1, Timer 10+turns. HG/SS Apricorns multiply the species rate then cap at 255 (ball factor 10); Moon: 14
  species of `sMoonBallPokemon`; Heavy +40/+30/+20/−20 at 409.6/307.2/204.8 kg; Fast base speed ≥100; Pal Park/tutorial
  always catch.
- Gen 4 facts: BattleContext = `battle_at` − 0x2D40, totalTurns +0x150; BattleSystem bag +0x58 is the battle's own copy
  (TRAP: the save bag updates at battle end; `bag:` in battle still shows it stale), ground +0x2400, time +0x2410 (D/P 4
  bytes earlier), RNG seed +0x2448; BattleMon weight +0x20, sex +0x7E. TRAP: HG/SS TM pocket has 101 slots
  (`ram4.pockets` was one off for later pockets).
- `balls.kind4`: BattleSystem battleType +0x2C (Safari 0x20, Pal Park 0x200, contest 0x1000); `safariBalls` +0x2414 (4
  less on D/P); Safari stage BattleContext +0x311C (0..12, start 6; 13-stage table 10/40..40/10). Pt/DP bait raises, mud
  lowers; HG/SS reversed. `catch` touches the big BALL button (Safari/Pal Park) or contest BALL (BAG's place); `fight`
  refused in Safari/Pal Park. TRAP: tests need a fresh `server.Game` per loaded state (the reader keeps the last
  battle's addresses).
- Gen 5 facts: save bag used; `ram5.battle` status five u32 at +0x20, turns u8 +0x146, types. Multipliers unchecked (no
  decomp); dark grass ignored. Dusk Ball (`balls.situation5`): 14-byte field record in RAM twice (u32 bg type, u32 bg
  attr, u8 weather, u8 season, u16 zone, u8 hour, u8 min), found by zone. Night by season (spring/autumn 20-5 h, summer
  21-4, winter 19-7); cave = bg type 4 or attr 10.

### Text, screens, translation
- `translate.rs`/`spm.rs`: Opus-MT tc-big en↔fr (`models/`) via candle 0.10 on CPU (0.11 needs newer Rust), one thread,
  newest first, `RAYON_NUM_THREADS` = half cores ≤6. Game names masked ("T3T") then swapped to the official
  other-language name (`protect`/`restore`). Cache `runtime/traductions/vers-{fr,en}-2.jsonl` (bump the number when the
  method changes). Test `CLAUDE_POKEMON_TRANSLATE_TEST="fr|text||en|texte"`.
- Gen 4 chars: 0x1DF raised "e", 0x1A5 raised "er", 0x1A4 "o" of N° (French ROMs only). Control 0xFFFE 0x0203 (x pixels,
  move pen) rendered as a space.
- `./g text`'s "lu :" (Gen 1-3, `game_text.quote_lines`): box lines joined with a space (the games cut sentences
  anywhere; Frontier trainers shout in capitals, so case says nothing), a hyphen-cut word joined back ("CEN-DREE"),
  " / " only before "NAME: …" after a line with no end punctuation. Measured on 5 000 agent quotes (Crystal,
  Emerald): −9 % characters. Gen 1/2 new lines come from the box against the previous read (`new_box_lines`:
  same, scrolled, second line printed, else a new box), not from the last 4 lines read: that dropped a repeated line
  ("lance", Fouinar's "178 Points EXP!"). Tests `tests/test_text.py`.
- Gen 1/2 `has_text` (`ram_base`, also `state`'s `screen`): letters count only in words (2+ side by side, one of 3+, 6
  in all). Map tiles share letters' numbers: Rocket Base B1F's floor read "P·P·P·P", `text` pressed A at a beaten grunt
  who talked again 5 times (2026-12-01). Tests `tests/test_battle_hp.py`.

### Recording and replay
- `journal.py`, `states/<game>/replay/`: only games with no `autosave.state` at first start. Per session `NNNN.log`
  (gzip when closed), lines `<frames> <ms> <code> <payload>`: S start (console clock epoch), K state loaded
  (`NNNN-K.state.z`; "" = power on), D/U buttons (emulator `press`/`release` wrapped), C/R command/answer, P screenshot,
  A autosave, N note, T/t touch. A crash-cut session is trimmed after the last A; `boot.sav` = first battery.
  `Game(name, record=False)` for tests. Small (~1 MB for days of Crystal).
- Edit notes add `"d"` (diff lines) to the note JSON; replay returns it via `peek`'s `since`. A note sent before the
  engine is up is lost.
- Replay `engine --server --replay GAME` (`replay.py`: `Track` = events + position, `Replay` the player, `Indexer`):
  ROM hard-linked in `runtime/replay/`, nothing saved, commands refused; dash ops `note`, `replay` (`pause`, `speed`
  1/2/3/5/10/0=max, `seek` frame), `peek.replay` (+ `starts`, `ready` spans, `seek`/`seek_from`, `cut`, `indexing`).
- Player bar (1.3.0, `ui/player.rs`, in the order box's place): play/pause, slider (sessions ticked, `ready` lighter,
  hover bubble = time · session), speed; ←/→ 10 s, Maj 1 min, Ctrl 10 min, Espace pause (read from the key events,
  modifiers included: `consume_key` missed Ctrl+arrows). A jump = nearest start ≤ target among: keyframe, session
  start (`can_start`), a state the game loaded mid-session (`loads`, not GBA), or "here"; then `run_fast` (`emu.fast`:
  PyBoy `tick(n, True)`, mGBA frame by frame) in STEP_S slices between peeks, picture published each slice. Notes:
  backward = cut at the start's cursor (session, event), forward = read from the logs without pictures (`skip_notes`);
  pictures redone only for the last PICTURES frames. Each jump start and end bumps `cut`: the window empties its feed
  and takes the last 400 notes (`replay_cut`; peek sends `cut`, notes refused until it matches).
- Keyframes `runtime/replay-keys/<game>/<frame:011>-<session>-<log size>.key` (JSON header line + zlib state + GBA
  battery), every 3600 frames (DS: at its reloads), by `engine --replay-index GAME --owner PID` (IDLE priority,
  CREATE_NO_WINDOW, own ROM copy `runtime/replay-index/`, resumes at its last key, stops with the server); thrown away
  when meta `created`/`rom_sha1` differ; 3 games kept. Crystal: ~53 keys in 25 s, 13 kB each. Beside each key a
  picture `<frame>-<tag>.webp` (lossy, ~7 kB; DS both screens at half size; DMG games coloured by `replay.look` =
  `server.Game.rgb` with the viewer's palette): the slider's hover bubble shows the one at or before the mouse
  (`Thumbs` in player.rs, list re-read every 3 s, only within `every` frames of it).
- Exactness (tests/test_replay_seek.py, RAM hashes vs a frame-by-frame run): GB and GBA exact (a GBA state lacks its
  battery: keys carry it, `NNNN.sav.z` per session since 1.3.0, power-on `boot` snapshot). melonDS's JIT: a run
  continued after a load differs from an unbroken one (RAM off after ~10 frames), but two runs from one load agree; so
  DS recordings reload (`journal.reloaded`, event R, every RELOAD_EVERY=18000 frames) and DS keyframes are taken only
  there. JIT off would be exact but slower (162-179 vs 248-433 fps on title screens). DS recordings before 1.3.0: no
  R, no indexer (jumps from session starts / loads only).
- Menu tab "Relectures" (`menu_replays`, 1.3.0): list (`rec_rows`) or cards with box art (`rec_cards`, the games'
  grid), switch saved as `replay_grid` in watch-state; mouse over one = the menu's bubble (`resume.webp`). Delete:
  red cross on the lit one, right click or Suppr, then `forget_dialog` (Entrée / Échap). `sys::forget_recording`:
  server up → dash op `forget {game}` (closes the running game's journal, `Game.journal = None`; the press/release
  wrappers check it; refuses the recording being replayed), else `remove_dir_all`. `journal.forget`. A game with an
  autosave is never recorded again after that (`wanted`). Snapshot OPEN=replays / replays-grid / replays-bubble /
  replays-delete (test mode deletes nothing: `runtime/snapshot-forget.txt`). Tests `tests/test_forget_replay.py`.
- GB cartridge clock: PyBoy's RTC is compiled (`from cpython cimport time`): it reads the PC's clock, patching `time`
  did nothing (removed). Between loads it counts CPU cycles; a state load advanced it by the PC's time since the
  save, so replays drifted (Crystal, ~80 s: hRTCSeconds off from frame 0, then another route). `emu.stamp_rtc` (every
  GB save: saved hour = FrameClock) and `emu.settle_rtc` (every load: advance done here with FrameClock, PyBoy's own
  computation incl. its integer cycles // CPS, then saved = `RTC_NEVER` so PyBoy adds 0). Block found by content
  (`rtc_block`, 33 bytes `<d9BQd`). Checked: record + replay 6 202 frames with a named load mid-session, RAM equal
  every frame (was: all differ). Recordings made before 2026-12-01 still drift (their states hold PC hours). Residual:
  PyBoy adds PC time when two RTC accesses share a CPU cycle count (rare). Tests `tests/test_rtc.py`.
- Clocks: GB `emu.FrameClock` (states' cartridge clock, above); GBA `emu.hook_core_time` patches
  mGBA's `_time64` import with a ctypes callback; DS `melonds_start_time_mode=absolute`.

### Pokédex, boxes, bag, items, icons
- `pokedex.py` → `peek.pokedex` and `data/icons/<game>/dex/dex.json` (lists, names, `entries`, `show`). Flags: Gen 3
  SaveBlock2 +0x28/+0x5C; Gen 4 after 0xBEEFCAFE +4/+0x44; Gen 5 +8 caught then 4 seen arrays (OR them). National mode:
  Gen 3 flag, D/P/Pt byte, else a species seen outside the regional list. `./g dex [national|regional] [pris]`
  (`pokedex.text`): counts, missing species by the game's current numbering.
- `dex_entries(name)` per gen (ROM only, None on failure). Gen 2 entry bank read from `GetDexEntryPointer` code. Sizes:
  `units.size` (dm, hg, `imperial` [inches, lb10] always, `own`: the pair(s) the game itself gives). Only English
  Gen 1/2 ROMs store imperial (metric worked out, exact factors, half up); the others metric (imperial as the
  English Gen 3 games print it: `imperial_of`, their 4.536 hg a pound; DS English pages' own text). `pokedex`
  merges the other-language ROM's own pair (`take_own_size`: English Red in French = Rouge's 6,9 kg, not 6,8 from
  15.0 lbs). dex.rs only formats (dex.json VERSION 5: + `types` per species, the filter's; Gen 1 `ram_gen1.types_of`
  from ROM base stats (Magnemite Electric only), Gen 2 `types_of`, Gen 3 data/gen3, DS entries). `DEX_KEEP_HYPHEN`
  keeps real compounds. `show`: Gen 1/2 seen = category; Gen 3-5 seen = nothing; caught = all. TRAPs: RSE
  `hoenn_dex_number` >202 is national order; `icons.names(151)` = placeholder "??????????" (not fixed in icons.py);
  English FireRed cuts the category at the first space (`_FRLG_CATEGORY_LOOP`); Black's texts are the 2nd file,
  White's the 1st (D/P, HG/SS opposite).
- Tab filters (dex.rs, line over the bar): search (any language, accents folded, or a number), order (regional /
  national / A→Z; Gen 1/2 national list made in dex.rs), shown (all/caught/not caught/seen/never), type, generation,
  ★ shiny. `peek.pokedex.shiny` = shiny species in team + boxes (`game_peek`, `boxes.shiny_dex`, `pokedex.shiny_mask`):
  no Pokédex before Gen 5 records shininess. Click pins a card (normal + `<n>s.png` shiny icon, page). TRAPs: take the
  panel width before the filter row; combos live in child uis that `horizontal_wrapped` won't move (`end_row` by
  hand); card text wraps at the column, not `PAGE_W`. Tests: OPEN=dex-filter, dex-card.
- Forms (`forms.py`): team / box rows carry `form` (Gen 2/3 Unown letter (Gen 3 also the game's Deoxys: R/S Normal,
  FR Attack, LG Defense, E Speed; none for Ultra Violet), Gen 4/5 block B +0x18 >> 3, HG/SS Pichu 1 = Spiky-eared).
  `peek.pokedex.forms` {"<n>": seen/caught/shiny/have/have_shiny}: Gen 2 wUnownDex (caught, order) +
  wFirstUnownSeen; Gen 3 SaveBlock2 unownPersonality (the one letter the dex shows); Gen 4 struct Pokedex slots
  (`forms.DEX4`; TRAP: two-slot bytes start 0xFF = form 1 alone, read only with the seen bit; HG/SS Pichu slots 0 male
  1 female 2 Spiky); Gen 5 +0x2FC regions seen / seen shiny (no caught per form). dex.json v6 `forms`: names
  [FR, EN] per form of the species the dex or the rows can report (Gen 4/5 + Arceus, Gen 5 + Genesect; Gen 3 Deoxys
  not listed: one form per game). Arceus/Genesect names written by hand (not read from ROMs); D/P dex offsets not
  checked by a catch. Pictures: icons.py `forms` → `forms/<n>-<f>.png` (+b, s/sb for Unown/Deoxys), `formpics`
  marker; Gen 2 Unown A..Z = front pics. Window `forms_part`: tile per form, bright = caught or have, dim = seen,
  ● have, ★ gold have_shiny / grey seen shiny; no picture (Arceus types, Spiky Pichu): its name only. Test
  OPEN=dex-forms (first species with forms seen).
- Boxes: shared `boxes()` schema; `boxes.py` writes `runtime/boxes-<game>.json` on crc32 change; `boxmon.py` computes
  stats from base stats. Gen 2 current box in SRAM `sBox`; French Gen 2 uses English `ported_from` SRAM symbols. HG/SS
  and Gen 5 save "current box" on close: `boxes()` uses the box shown.
- Sheets (`fiche.py`, Gen 3-5 but not Mystery Dungeon): `./g fiche [k]` (team: stats, IVs, EVs / 510, nature, ability, Pokérus,
  moves with type, category, power), `./g fiche boite [n]` / `boite <espèce>` (a line per stored Pokémon, FR or EN
  name). Kept out of the team line, which is reread at every command. IVs/EVs order: HP, Atk, Def, Speed, SpA, SpD.
  Data: Gen 3 `party()` / box cards carry `ivs`, `evs`; DS `ds_common.genes_of` (PID nature in Gen 4, its own byte in
  Gen 5) and `ds_boxes.traits`, so DS team cards carry ability and nature too. Gen 3 category by type; Hidden Power's
  type and power from the IVs. Checked: stats recomputed for 107 Pokémon (Emerald, Platinum, White) with 0
  contradiction; EVs won in real battles as announced in the three. EVs show in the stats at the next level up only.
  TRAP: compare a team before / after by slot, not species (White has two identical TEPIG). Tests: test_fiche.py.
- Storage screen `menu:` lines + `storage_cursor()`. TRAP: French Gen 3 storage tasks are unnamed, located by distance
  from Task_PokeStorageMain. Gen 2 cursor is a sprite: `advance_text12` stops on it. HG/SS and Gen 5 identify screens by
  the cursor helper's place-table geometry (language independent). TRAP: the first key after opening is often eaten:
  `press wait30 down wait30`.
- R/S bag (`rs_bag`): open while `gMain.callback2` = `sub_80A3118` (field, battle, Mart sell). `sCurrentBagPocket` (0
  items, 1 balls, 2 TMs, 3 berries, 4 key), `gBagPocketScrollStates[pocket]` {cursorPos, scrollTop, numSlots,
  cursorMax}, rows from `gCurrentBagPocketItemSlots`, then CLOSE BAG (text in the literal pool after those vars). Pocket
  names hard-coded (`RS_POCKETS`). TMs show their move (items.json `tm_hm_move_id`).
- R/S item popup: cursor gMenu, entries `sPopupMenuActionList` into a ROM {text, function} table (by shape); ≥4 entries
  = 2 columns, column-major. Toss `sub_80A5EA0`, PC deposit `sub_80A6BE0` (data[1]).
- R/S party (`rs_party`, CB2_PartyMenuMain): cursor = `gSprites[task data[3] >> 8].data[0]` (0..5, 7 CANCEL). Popups on
  BG2 (menu_cursor's frame check fails: read raw): `sub_8089D94` (sPokeMenuOptionsOrder into ROM table), `sub_808A060`
  item GIVE/TAKE/CANCEL, battle `Task_HandlePopupMenuInput`. In battle the game reorders gPlayerParty itself. Cursor
  matched by row text (duplicates → first).
- Emerald/FRLG bag (`e_bag`, CB2_BagMenuRun): pocket Emerald `gBagPosition.pocket` (+5), FRLG `gBagMenuState.pocket`
  (u16 +6; 0 items, 1 key, 2 balls); names hard-coded (`E_POCKETS`, `FRLG_POCKETS`; ROM has look-alike tables). Rows
  from ListMenu (`list_menus`: ListMenuDummyTask data: items +0 {name ptr, id s32}, totalItems u16 +0xC, scrollOffset
  +0x18, selectedRow +0x1A); id = slot in `gBagPockets[pocket]` (8 bytes: ptr, capacity), quantity XOR save key. Only
  while `Task_BagMenu_HandleInput` runs. Location byte +4 (Emerald 6 / FRLG 3 = ITEMPC) marks the PC deposit bag.
- Bag actions: Emerald gBagMenu +0x820 ptr to ids, +0x828 count; FRLG `sContextMenuItemsPtr`/`NumItems`; texts via
  `g3_tables` (shape match). Emerald >2 actions = 2-column grid row by row (`Task_ItemContext_MultipleRows`; TRAP:
  sMenu.columns stays 2 afterwards). Toss `Task_ChooseHowManyToToss` / `Task_SelectQuantityToToss` data[8]; PC deposit
  `Task_ChooseHowManyToDeposit` / `Task_SelectQuantityToDeposit` data[8] → `bag_quantity`.
- FRLG TM case / berry pouch (`frlg_case`): CB2_Idle (with sTMCaseDynamicResources set) / CB2_BerryPouchIdle; ids =
  slots of gBagPockets[3]/[4], HMs first; actions TM case resources +0xC / +0x10, pouch `sContextMenuOptions`. Sell
  boxes `Task_QuantitySelect_HandleInput` / `Task_Sell_SelectMultiple` data[8]; a single copy skips the box.
- Emerald/FRLG party (`e_party`, CB2_UpdatePartyMenu): gPartyMenu {menuType:4 +8, slotId +9 (6 CONFIRM, 7 CANCEL),
  slotId2 +0xA, action +0xB, bagItem +0xC}. Actions 8/9 switch, 10 Softboiled: cursor slotId2. Action 5 GIVE (bagItem),
  3 use item (gSpecialVar_ItemId). Popup: sPartyMenuInternal actions[8] +0xF, count +0x17, texts from `sCursorOptions`
  (field moves from 19 Emerald / 18 FRLG).
- Emerald Battle Pyramid bag (`pyramid_bag`, CB2_PyramidBag): SaveBlock2 itemId[lvlMode][10] u16 +0xE2C, quantity u8
  +0xE54, lvlMode low 2 bits of +0xCA9. gPyramidBagMenu +0x818 action ids ptr, +0x820 count (`pyramid_tables`); 4
  actions = 2×2 grid. Swap `Task_ItemSwapHandleInput`. FR functions = EN − 0x3C4.
- Item descriptions (`lang.item_desc`; `pockets` rows carry `desc_fr/en/jp`, `move_fr/en`): Gen 3 `data/gen3/items.json`
  (French lost line ends: `lang.tidy(cut_words=True)` rejoins hyphens except `_HYPHENS`); Gen 4/5 ROM text file just
  before item names, only if same count (D/P 343, Pt 391, HG/SS 221, B/W 53, B2/W2 63; `rom4.item_descs`,
  `names()["item_descs"]`, caches `textes-<code>.json` v2/v3), other language via `lang.DESCS`/`learn_pair`; Gen 2
  `ItemDescriptions` (French G/S lack the symbol: table at names' bank +2, 0x4000); Gen 1 and gaps: Gen 3 text of the
  same name (`_SAME`), never for machines (`_MACHINE`).
- Other-language names: `lang.learn_pair` reads the twin ROM (same code, other last letter).
- Item icons (`item_icons.py`): PokeAPI sprites, `data/item_sprites.json`; `CLAUDE_POKEMON_NO_ICONS` stops fetching.
  `server.item_icon(name)` → "item_icon" (party, boxes, berries).
- Gen 1/2 Pokémon icons are battle front pics (`gen1_fronts`/`gen2_fronts`, `fronts` mark file, `<dex>b.png` bounce);
  banks read from `UncompressMonSprite`/`FixPicBank` code. Folders without the mark file are rebuilt once.
- DS icons (`icons.ds`, into `data/icons/<game>/`, never in the repo): `pl_poke_icon.narc` (Pt), `poke_icon.narc` (D/P),
  `a/0/2/0` (HG/SS), `a/0/0/7` (Gen 5, male+female); palette table in arm9 found by species 0-15 (`DS_FIRST`; packed
  arm9 → `unpack_arm9`; Gen 5 stores ×0x11).
- `player_icon()` (all readers): PNG of the overworld head, written once under `data\icons\<game>\player\` (never
  rewritten: delete the folder to change the crop). Gen 3 tables by content (`object_gfx_tables`; English symbols wrong
  in French ROMs). DS from BTX0 textures (walking sprite); Gen 1 DMG colours follow the window palette, Yellow reads OBJ
  palette RAM.

### Agent instructions (template)
- The template goes through `str.format`: double braces. Read from `data\` at each `--prepare`: no rebuild needed.
  Fields/notes: `{exp_note}`, `{after_note}`; `agent.nds_notes`, `agent.after_note` (Gen 1-3, adds
  `legends.note(name)`), `agent.ds_after_note`, `catch_note`, `guide_note` (data/guides/<game>.md →
  agent/<game>/guide.md, announced in the game's CLAUDE.md).
- Bash: commands start with `./g`; `$` is refused in don't-ask mode whatever the quoting (the template says so and names
  `badges=` for the money line); simple grep patterns only.
- Text speed: set to fast first (memoire.md line « Vitesse du texte : rapide »).
- Exp. Share / Exp. All (`agent.exp_note`, per generation / Gen 3 family: Route 15 aide at 50 caught in Gen 1 and
  FRLG/Ultra Violet, Mr. Pokémon + Red Scale in Gen 2, Mr. Stone after Steven's letter in R/S/E); held by a non-fighter.
- Team balance ("Équipe équilibrée"): levels 5 apart at most; catch up only above 5 (6+ behind); relay to the next
  weakest, not the strongest; catch up while advancing; on-the-spot training only if the next boss is out of reach (best
  Pokémon 3+ levels under its ace, or a loss) and 2 steps max (noted "étape 1/2" in memoire.md); no stricter level goals
  in memoire.md; a very low newcomer (>10 behind) does not stop the run.
- Team strategy: `{team_note}` = `agent.team_note` (Gen 3-5, "" for Gen 1-2 and Mystery Dungeon; ~4,000 characters),
  between "Équipe équilibrée" and "Combats". "Plan d'équipe" in memoire.md (role, nature, EV target, moves, item); no EV
  session before the League, sessions after it (exempt from the 2-step training limit); "Meilleur exemplaire" = the
  one exception to "Pas de doublon" (a species of the plan, 5 catches at most, never a legendary, shiny or gift). Per game:
  category by type (Gen 3) or move, Synchronize and EV berries (Emerald, Gen 4-5), Power items (Gen 4-5), wings and
  reusable TMs (Gen 5), where the Macho Brace is (R/S/E, FRLG).
- TRAP: a new `{field}` needs `agent.agent_dir` AND `TEMPLATE_FIELDS` / `FIELD_TIPS` in ui/editor.rs, else F1 refuses to save
  (`{fight_note}` was missing there until 2026-12-26; test_fiche checks it, skipped where watcher/ is absent). Put the
  template in place only with the new engine built: an older one raises KeyError on it. F:\cpp-test's `data` is the live one.
- Battles: never flee wild battles nor dodge trainers unless the team's weakest is more than 10 levels above the foe;
  fight every trainer (no `!` left); cheapest healing item; balanced types and moves.
- Captures: `catch_note`, ball choice, Master Ball rule; Safari/Great Marsh/Pal Park/Contest bullet under "Choisir la
  Ball"; GB games get `agent.GB_BALLS` (Gen 1 algorithm, Gen 2 table with real Apricorn behaviour); `./g event [nom]`;
  every legendary is to be caught.
- Named states: the save line says to cite a state's name in memoire.md to keep it. Condense memory when asked. `press`
  wait rule; Emerald berry press string.
- `menu:` note: bag / party / shop labels (all GBA), Fly map / Pokédex labels; notes list `panneau`, `learn_move`,
  pages, pc lists, pokenav.
- DS notes: Gen 4 labels and HG/SS touch points; forget_move/forget_page, touch lists, double battles, `fight k
  [cible]`, battle_team; answers via `BlindReader.word`. Gen 5: the bottom screen is the C-Gear, not a menu, never
  touched.
- MD note: `./g type`; Red `bag:` empty without toolbox.
- Gen 1 post-League objectives end with `agent.glitch_g1(name)` (`GLITCH_G1`, per version); the Mew objective keeps two
  unbeaten trainers (`GLITCH_RESERVE`). `reset` stays undocumented.

### Build, packaging, testing
- `setup.cmd`, `build/get_cores.ps1` (`-Source` for local), `build/get_models.ps1`. New Python modules go into
  `build\claude_pokemon.spec` hidden imports.
- TRAP: build via `build\build_exe.cmd`: it sets `RUSTFLAGS=--remap-path-prefix=%USERPROFILE%=~` (no user name in panic
  paths; not with a space in the path); a bare `cargo build` embeds the user name, and a manual build without the same
  flags rebuilds everything.
- TRAP: a dev copy whose `.venv`, `data`, `cores` are links shares them with the live install: `pip install` or a `peek`
  there changes the real ones. `requirements.txt` exists only in the GitHub copy: add new packages there.
- `build/guide_from_pdf.py` (PyMuPDF): guide PDF → `data/guides/<game>.md` + maps.
- README screenshots `docs/screenshots/fr|en/`: taken off screen at 3840×2080, stored 1920×1040, only with
  `SNAPSHOT_PLAIN=1` (`plain()`: no game graphics).
- Snapshot variables (`CLAUDE_POKEMON_SNAPSHOT_*`): `_OPEN=` replays|bubble|bag|bag-grid|feed-drag|solo|look|layout|editor|fonts|…,
  `_MENU=1`, `_REPLAY=game`, `_KEYS="F9@6,F2@10"`, `_SEND=text`, `_SEND_LATER="9|/model sonnet"`, `_HOVER="x,y"`,
  `_CLICK="x,y@s"` ("Rx,y@s" = right button), `_DRAG="x,y>x2,y2@s"` ("+" at the end = kept down), `Shift+F6@5` in `_KEYS` (a sourced emulator takes ~9 s to start). Coordinates in points: the off-screen window is at 2
  pixels per point (3840 px = 1920 pt). Replay slider: `runtime/snapshot-timeline.txt` (left right y height ppp).
- Parallel agents work in their own dev copies; patches are re-applied in order by `reapply*.sh` onto fresh live files.
  Regression = `state` on every saved state of the family before/after, diffed (`regl.sh`, `reg_g4f.sh`/`regcmp.py`,
  `rreg.py`/`rregdiff.py`): only intended lines may change.
- Test method: drive headless from saved states with test-only RAM writes in a dev copy (warps in RAM/ROM, vars, flags,
  party, items/money `putitems.py`, badges `badges4.py` re-encrypting with checksum, stat boosts, battleType at battle
  build, forced callbacks such as the Pyramid bag via `gMain.callback2`, forced MD menu processes); verify unlocks by
  diffing save blocks before/after. Test-only cheats never go into patches or the product.
- Catch trials: decorrelate seeds; Gen 4 rewrite BattleSystem +0x2448 (it does not move with time).
- Saves carried across games (same format) reach content; `boot5w.py` skips `Game.load` for a cold boot.
  `emu.stop(save=True)` writes the cartridge .sav; `server.Game` loads the dev autosave first.
- TRAP: after a state load the first key or touch can be lost (C-Gear touches need a step first): send `wait30` or a
  step.
- TRAP: each headless `g.sh` run's first text look reports nothing; `g4.py` looks once after loading, `--said` marks
  existing strings said.
- DS tests: `ds.py --save` runs before `--exec`; the screen lags RAM by 30-40 frames. Headless `handle()` leaves `pace`
  1 (real time): reset to 0.
- TRAP: a dev copy's engine rewrites the LIVE `dex.json` through the `data` junction on first peek: restore it after
  dev-copy tests.

## Open items

- `./g fiche` / `ev` / `{team_note}`: not run on D/P, HG/SS, Black, B2/W2, nor on a FireRed or Ruby team; no agent has played
  with the strategy rules yet; DS cards with ability / nature and the F1 save not seen in the window.
- Gen 5 doubles are not flagged `double`: the first `fight` of a double-battle turn says "tour joué" after only
  the first Pokémon's choice. Gen 5 triple / rotation / two-trainer battles: field reading not seen in a state.
- Trainer party balls: Gen 2 never seen in a trainer battle, Gen 1 only in glitch ones; Gen 5 two-trainer / partner
  battles assumed (numbers 18..23); HG/SS one-trainer double not seen; DS games draw balls in battle order (front
  first), the panel in party order. Not verified live.
- Glitches: Celebi Egg clone not run (bad ????? clone never obtained); English Blue's old man not run; Green's
  MissingNo. by Ditto not run to the end; no long-range trainer surely unbeaten at a game's end (the agent reserves its
  own); `state` lacks the Special stat (agent reads the STATS screen); no playing agent has tried them.
- Event legendaries: Emerald's ferry list has no labels in `menu:`; Gen 3 encounters not started in the English ROMs nor
  LeafGreen; Black / White checked only up to "the sailor offers the trip"; Gen 4 fully checked only in Platine,
  Diamant, Cœur d'Or, Âme d'Argent; Kurt's "next day" simulated by its daily flag; DS `NORMAL` lists partly from memory;
  event items lack bag icons until fetched; no agent has used `./g event`.
- Gen 3: wandering people placed at their start tile; R/S PokéNav unlabelled (Emerald ribbons / Match Call check page by
  name only); R/S Pokédex area page without place names; FRLG habitat pages without page count; Ultra Violet map /
  Pokédex screens and Fly unchecked; Emerald / FRLG move-to-forget screen, Mach Bike on Jagged Pass, party mail submenu,
  Lilycove decoration floor not seen; Pyramid bag only by test write; Vert Feuille TM case / pouch sell boxes not seen;
  R/S item PC message after withdraw / toss still reads `pc_items`.
- Gen 4: X menu's 8th button not seen; HG/SS bottom-screen messages freed after printing (not quoted); D/P forget
  screens, HG/SS SELL side, 1F receptionist, Sunday TM lady not seen; field bag screen, Mart SELL list and quantity box
  not read; HG/SS signs (A) unchecked; a Trainer Tips `panneau` line gives the whole text while the game shows its title
  until A; Pearl's pockets unchecked with items.
- Balls: Emerald / FireRed Repeat Ball anomaly unexplained; Gen 5 formula unsourced, Dive Ball and dark grass unread,
  cave rule from one cave, critical capture never seen; Gen 4 night value 3 unseen (4 seen); R/S Repeat / Timer not
  measured; D/P Safari / contest throws not seen end to end, none in a real Safari Zone / contest (HG/SS test took two
  balls a throw); a contest catch is reported "combat fini"; Gen 4 `bag:` in battle stale; `catch_note` silent on Safari
  (the template covers it); wild double battle, Lure Ball fishing and a real legendary (`catch master`) never met; Gen 3
  ball prices from items.json.
- Window: Gen 2 icon pace (8 / 72 / 136 ticks) from memory of pokecrystal; orders reminder checked only on the test
  hook's prompt; BALLS notes stay French in EN / JP; bag bubble: MD Sky has no descriptions (MESSAGE/text_*.str block
  not found), Red only in the played language, Gen 1 / 2 machines without their move, no Japanese text but Gen 3's; feed
  rise and bubble not checked by eye.
- Gen 5: other C-Gear skins not seen; height threshold 1.25 inferred (1 passes, 1.5 blocked); switch question not met in
  English White 2; species caches show "Nidoran⑮/⑭" for ♂/♀ (other font, unchecked); Gen 5 things other than boulders
  not told apart.
- Mystery Dungeon: Red: no real Kecleon shop, sticky item or special-4 mail text (test writes only); "Quit awaiting
  rescue?" and a helper's name not seen; mail-rescue objectives (kind 1) only as a picture; monster house and evolution
  not met; status Info text mapping not found; nickname unknown in the dungeon summary. Sky: egg only seen written in
  RAM. US ROMs (Red and Sky) not covered.

## History
The project started with Game Boy games driven from a Python Textual dashboard in Windows
Terminal, then gained the GBA port (Emerald and FireRed, French ROMs first), whole-map `map` / `goto` and team-balancing
rules. The dashboard was then replaced by the Rust egui window, with the engine frozen into `engine\`, 1× speed by
default, dashboard ops answered mid-command, controller takeover, real-colour minimap, feed explanations, immediate
orders and box-art game cards. The ROM list grew from 5 to 21 games (FR/EN of every Gen 1-3 version, Japanese Green, the
Ultra Violet romhack), then to 43 with the DS (Gen 4 and 5 via melonDS) and both Mystery Dungeon games, followed by
recording and replay, ball choice, event legendaries, Pokédex / box / settings tabs, engine-played mini-games and an
English UI.
