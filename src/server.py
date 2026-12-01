"""Emulator server for Claude: Game Boy / Color (PyBoy) and Game Boy Advance (mGBA libretro core).

Runs the current game (games.py / runtime/game.txt, or --game NAME) headless (--window: PyBoy window, GB only)
and listens on localhost (games.PORT) for line-delimited JSON commands sent by play.py.
Frames are published in shared memory (games.FRAME_TAG) for the dashboard, which reads them at its
own rate; DMG games are coloured here (Game Boy Color compatibility palette, green or grey).
The server paces the emulation itself for both backends: always 1x by default (the viewer sees and hears the
game at its real speed while the agent thinks); `speed` (set by the dashboard's F9 menu, x1..x5) speeds up commands.
The owner can take over with a game controller (dashboard op `pad`): the running command stops at once and
agent commands are refused until the dashboard gives the game back (`pad` with `release`).
"""
import base64
import io
import json
import mmap
import os
import re
import select
import shutil
import socket
import sys
import time
from collections import deque
from pathlib import Path

import numpy as np
from PIL import Image
import audio
import balls
import blender
import boxes
import emu
import games
import icons
import item_icons
import journal
import lang
import legends
import ram
import ram3
import play4
import pokedex
import ram4
import ram5
import ram_pmd

ROOT = games.ROOT
SHOTS = games.RUNTIME
LOG = games.RUNTIME / "log.txt"
PALETTE_FILE = games.RUNTIME / "palette.txt"
HOST, PORT = games.HOST, games.PORT
FRAME_TAG, FRAME_HEADER, FRAME_SIZE = games.FRAME_TAG, games.FRAME_HEADER, games.FRAME_SIZE
PUBLISH_EVERY = 1                    # frames: every picture (59.7 images/s at normal speed)
PALETTES = tuple(games.DMG_PALETTES)  # DMG colouring modes (the window's "palette" menu)
DASH_OPS = ("peek", "palette", "sound", "speed", "pad", "stylus", "abort", "note", "replay")  # answered at once, even during a command
SHOTS_KEPT = 30                      # screenshots kept in agent/<game>/shots/ (the agent reads the last one)
REPLAY_SPEEDS = (1, 2, 3, 5, 10, 0)  # 0 = as fast as the PC goes

HOLD_FRAMES = 8
AFTER_FRAMES = 20

def to_recycle_bin(paths):
    """Files to Windows' recycle bin (SHFileOperationW, FOF_ALLOWUNDO, no dialog: nothing comes in front of the
    owner's game; if that fails they stay); deleted elsewhere."""
    paths = [str(Path(p).resolve()) for p in paths]
    if not paths:
        return
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class SHFILEOPSTRUCTW(ctypes.Structure):
            _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", wintypes.LPCWSTR),
                        ("pTo", wintypes.LPCWSTR), ("fFlags", ctypes.c_ushort), ("fAnyOperationsAborted", wintypes.BOOL),
                        ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", wintypes.LPCWSTR)]
        # FO_DELETE 3; FOF_SILENT 4 | FOF_NOCONFIRMATION 0x10 | FOF_ALLOWUNDO 0x40 | FOF_NOERRORUI 0x400
        op = SHFILEOPSTRUCTW(None, 3, "\0".join(paths) + "\0\0", None, 0x4 | 0x10 | 0x40 | 0x400, False, None, None)
        ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
        return
    for p in paths:
        Path(p).unlink(missing_ok=True)


SHADE_OF_GREY = np.zeros(256, np.uint8)  # PyBoy's default DMG palette (FF, 99, 55, 00) -> shade 0..3
SHADE_OF_GREY[0x99], SHADE_OF_GREY[0x55], SHADE_OF_GREY[0x00] = 1, 2, 3


def rgb_table(colours):
    return np.array([[(c >> 16) & 255, (c >> 8) & 255, c & 255] for c in colours], np.uint8)


def dmg_tables(name, header):
    """(background, [sprites 0, sprites 1]) colour tables of a DMG palette for a game (its GBC header title)."""
    _, bg, obj0, obj1 = games.DMG_PALETTES.get(name) or games.DMG_PALETTES["gbc"]
    if bg is None:
        bg, obj0, obj1 = games.GBC_AUTO.get(header, games.GBC_AUTO["POKEMON RED"])
    return rgb_table(bg), [rgb_table(obj0), rgb_table(obj1)]



class Interrupted(BaseException):  # not caught by the commands' own `except Exception`
    """The owner took the controller in the middle of a command."""


class Game:
    def __init__(self, name, headless=True, speed=1, record=True, replay=False):
        self.name = name
        self.states = ROOT / "states" / name
        self.states.mkdir(parents=True, exist_ok=True)
        self.autosave = self.states / "autosave.state"
        self.gen = games.GAMES[name]["gen"]
        self.rp = Replay(self) if replay else None  # playing a recording again: no command, nothing written
        self.journal = None
        if record and not replay and journal.wanted(self.states):
            self.journal = journal.Journal(name, self.states, games.sha1(games.rom_path(name)))
        # the hour of the console's clock: now, or the recorded one of the session being played again
        epoch = self.rp.start_epoch() if replay else int(time.time())
        self.emu = emu.create(name, window=not headless, rom=self.rp.rom() if replay else None, clock=epoch)
        if self.journal:  # every button of the game goes through these two
            raw_press, raw_release = self.emu.press, self.emu.release
            self.emu.press = lambda b: (self.journal.event("D", b), raw_press(b))[1]
            self.emu.release = lambda b: (self.journal.event("U", b), raw_release(b))[1]
            if hasattr(self.emu, "touch"):  # the stylus too: "T x,y" down or moved, "t" lifted
                raw_touch, raw_untouch = self.emu.touch, self.emu.untouch
                self.emu.touch = lambda x, y: (self.journal.event("T", f"{int(x)},{int(y)}"), raw_touch(x, y))[1]
                self.emu.untouch = lambda: (self.journal.event("t"), raw_untouch())[1]
        self.pyboy = getattr(self.emu, "pyboy", None)  # GB only: the Gen 1/2 readers and DMG colouring use it
        self.nds = games.GAMES[name]["platform"] == "nds"  # two screens, a stylus, nothing read from memory yet
        # played from the picture: no (or little) memory reading, so no walk / goto / text... (see ram4)
        self.blind = bool(games.GAMES[name].get("blind"))
        self.gen4 = self.nds and not self.blind  # Gen 4 and 5: read in memory (ram4, ram5), their commands in play4
        # Mystery Dungeon (Sky on the DS, Red Rescue Team on the GBA): its dungeons are read (ram_pmd)
        sky, red = name == "donjon_ciel", name == "donjon_rouge"
        # the module that runs walk / goto / map / text... for the games read by ram4 and ram_pmd
        self.ops = play4 if self.gen4 or (self.nds and self.gen == 5) else ram_pmd if sky or red else None
        self.r = (ram_pmd.SkyReader(name, self.emu) if sky else ram_pmd.RedReader(name, self.emu) if red else
                  ram5.Gen5Reader(name, self.emu) if self.nds and self.gen == 5 else
                  ram4.BlindReader(name, self.emu) if games.GAMES[name].get("blind") else
                  ram4.Gen4Reader(name, self.emu) if self.nds else
                  ram3.Gen3Reader(name, self.emu) if self.gen == 3 else ram.reader(name, self.pyboy))
        self.dmg = games.GAMES[name]["colour"] == "dmg"
        self.speed = speed           # during commands (1 = real speed); idle always runs at 1x
        self.busy = False            # a game command is running (dashboard ops still answered)
        self.pace = 1                # current speed factor (0 = as fast as possible)
        self.next_t = time.perf_counter()
        self.owner = None            # PID of the dashboard that owns this server
        self.srv = None              # listening socket, set by serve(): peeks are answered between frames
        self.since_peek = 0
        self.pad = deque()           # controller states to apply, one per frame at least (a quick tap stays a tap)
        self.pad_held = set()        # buttons the owner's controller holds now
        self.pad_lock = False        # the owner plays: agent commands are refused until the dashboard releases it
        self.abort = ""              # stop the running command at the next frame (the reason, for the agent)
        self.frames = 0
        self.palette = self.saved_palette()
        self.header = games.GAMES[name]["header"]
        self.tables = {}             # palette name -> its colour tables for this game
        self.sound = audio.AudioOut()  # off until the dashboard turns it on (op `sound`)
        self.shm = mmap.mmap(-1, FRAME_SIZE, tagname=FRAME_TAG)
        try:
            icons.build(name)  # party-menu icons for the dashboard, read from the ROM once
        except Exception as e:  # noqa: BLE001  (the game runs without them)
            print(f"icons: {e!r}", flush=True)
        if self.journal:
            self.journal.start(self.autosave, self.emu.battery, epoch)
        if self.autosave.exists() and not replay:
            self.load(self.autosave, note=False)
        self.last_shot = None        # the last screenshot taken (a replay shows it when Claude reads the picture)

    # frames ---------------------------------------------------------------------------------
    @staticmethod
    def saved_palette():
        try:
            p = PALETTE_FILE.read_text().strip()
        except OSError:
            p = ""
        return p if p in PALETTES else "gbc"

    def rgb(self, palette=None):
        """The current screen as 144x160x3 RGB, coloured for DMG games (`palette`: another one than the viewer's)."""
        raw = self.emu.frame()
        palette = palette or self.palette
        if not self.dmg or palette == "grey":
            return np.ascontiguousarray(raw)
        shades = SHADE_OF_GREY[raw[:, :, 0]]
        if palette not in self.tables:
            self.tables[palette] = dmg_tables(palette, self.header)
        bg, obj = self.tables[palette]
        if (obj[0] == bg).all() and (obj[1] == bg).all():
            return bg[shades]  # one ramp for everything
        return self.colour_gbc(shades, bg, obj)

    def colour_gbc(self, shades, GBC_BG, GBC_OBJ):
        """What a Game Boy Color shows for this DMG frame: background palette by shade, then the
        object palettes over the pixels that belong to sprites (OAM + VRAM tile data)."""
        mem = self.pyboy.memory
        out = GBC_BG[shades]
        lcdc = mem[0xFF40]
        if not lcdc & 2:  # sprites off
            return out
        tall = 16 if lcdc & 4 else 8
        oam = mem[0xFE00:0xFEA0]
        obp = (mem[0xFF48], mem[0xFF49])
        for i in range(39, -1, -1):  # lower OAM index wins: draw it last
            y, x, tile, attr = oam[4 * i] - 16, oam[4 * i + 1] - 8, oam[4 * i + 2], oam[4 * i + 3]
            if not (-tall < y < 144 and -8 < x < 160):
                continue
            if tall == 16:
                tile &= 0xFE
            data = np.array(mem[0x8000 + tile * 16:0x8000 + tile * 16 + tall * 2], np.uint8)
            lo, hi = data[0::2, None], data[1::2, None]
            bit = np.arange(7, -1, -1, dtype=np.uint8)[None, :]
            idx = ((hi >> bit) & 1) << 1 | ((lo >> bit) & 1)   # tall x 8 colour numbers
            if attr & 0x20:
                idx = idx[:, ::-1]
            if attr & 0x40:
                idx = idx[::-1]
            pal = obp[(attr >> 4) & 1]
            expected = np.array([(pal >> (2 * k)) & 3 for k in range(4)], np.uint8)[idx]
            y0, y1, x0, x1 = max(y, 0), min(y + tall, 144), max(x, 0), min(x + 8, 160)
            sub = (slice(y0 - y, y1 - y), slice(x0 - x, x1 - x))
            visible = (idx[sub] != 0) & (shades[y0:y1, x0:x1] == expected[sub])
            region = out[y0:y1, x0:x1]
            region[visible] = GBC_OBJ[(attr >> 4) & 1][expected[sub][visible]]
        return out

    def publish(self):
        rgb = self.rgb()
        self.shm.seek(FRAME_HEADER.size)
        self.shm.write(rgb.tobytes())
        self.shm.seek(0)
        self.shm.write(FRAME_HEADER.pack(self.frames // PUBLISH_EVERY, self.frames, rgb.shape[1], rgb.shape[0]))

    def step(self):
        """One frame: emulate, publish, keep the pace (games.GB_FPS x self.pace; 0 = unlimited)."""
        if self.abort:
            why, self.abort = self.abort, ""
            if self.busy:
                raise Interrupted(why)
        if self.pad:
            held = self.pad.popleft()
            for b in self.pad_held - held:
                self.emu.release(b)
            for b in held - self.pad_held:
                self.emu.press(b)
            self.pad_held = held
        alive = self.emu.tick(1)
        self.sound.push(self.emu.audio())
        self.frames += 1
        if self.journal:
            self.journal.frame += 1
        if self.frames % PUBLISH_EVERY == 0:
            self.publish()
        if self.pace:
            self.next_t += 1 / (games.GB_FPS * self.pace)
            delay = self.next_t - time.perf_counter()
            if delay > 0:
                time.sleep(delay)
            elif delay < -0.25:  # fell behind (slow frame, debugger...): don't try to catch up
                self.next_t = time.perf_counter()
        return alive

    def tick(self, n=1):
        """n frames, answering dashboard peeks every half second of game time."""
        for _ in range(n):
            self.step()
            self.since_peek += 1
            if self.since_peek >= 2 and self.srv is not None:  # controller and dashboard: little delay
                self.since_peek = 0
                self.serve_peeks()

    def serve_peeks(self):
        """Answer pending peek requests while a command is running; anything else is refused (busy)."""
        while True:
            r, _, _ = select.select([self.srv], [], [], 0)
            if not r:
                return
            conn, _ = self.srv.accept()
            conn.setblocking(True)
            conn.settimeout(2)
            with conn:
                try:
                    cmd = json.loads(read_line(conn))
                    # the dashboard's own ops (peek, sound, palette, speed) are answered mid-command
                    out = (self.dash_op(cmd) if cmd.get("op") in DASH_OPS
                           else {"error": "busy: another command is running"})
                    conn.sendall((json.dumps(out) + "\n").encode())
                except (OSError, ValueError):
                    pass

    def mark_owned(self, st):
        """A wild battle: whether the Pokédex already has the species ("owned" on the opponent), for the agents'
        rule "catch what you do not have". Only where the reader knows the Pokédex (`owned`)."""
        if st.get("battle") != 1 or not hasattr(self.r, "owned"):
            return
        for e in st.get("enemies") or ([st["enemy"]] if st.get("enemy") else []):
            try:
                got = self.r.owned(e.get("dex") or 0)
            except Exception:  # noqa: BLE001  (between two screens)
                got = None
            if got is not None:
                e["owned"] = got

    def unowned_guard(self, cmd):
        """`fight` or `run` in a wild battle against a species the Pokédex does not have yet: refused (the message
        says why and how to go on anyway: `fight k force` / `run force`), since an agent that chains
        `state; fight` or `press | grep ENEMY; run` in one command reads "JAMAIS CAPTURÉ" only once the Pokémon is
        K.O. or gone (seen: a Tylton on Route 114, a Blindalys fled in Petalburg Woods). None when it may go on (not
        a wild battle, species caught, Pokédex not readable, `force`, Emerald's Battle Frontier: no catching)."""
        if cmd.get("force") or self.blind:
            return None
        try:
            st = self.r.read_state()
            if st.get("battle") != 1:
                return None
            if games.GAMES[self.name].get("game3") == "emerald" and str(st.get("map_id", "")).startswith("26:"):
                return None   # (the Battle Frontier: its wild Pokémon (Battle Pyramid) cannot be caught)
            self.mark_owned(st)
        except Exception:  # noqa: BLE001  (between two screens: the fight goes on as asked)
            return None
        foes = [e for e in st.get("enemies") or ([st["enemy"]] if st.get("enemy") else [])
                if e.get("owned") is False and (e.get("hp") or 0) > 0]
        if not foes:
            return None
        names = " et ".join(f"{e.get('species', '?')} N{e.get('level', '?')}" for e in foes)
        if cmd.get("op") == "run":
            return (f"run: pas fait : {names} sauvage JAMAIS CAPTURÉ (absent du Pokédex) : capture-le (./g catch) "
                    f"au lieu de fuir ; pour fuir quand même (plus de Ball, équipe en danger) : ./g run force")
        k = int(cmd.get("n", 1))
        risk = ""
        enemies = st.get("enemies") or ([st["enemy"]] if st.get("enemy") else [])
        if 1 <= k <= 4 and hasattr(self.r, "max_damage"):
            # weakening is how a catch starts: a move that cannot knock it out, even with a critical hit (a status
            # move: 0), goes through (seen: Cage-Éclair on a Blindalys refused, the agent's grep hid the refusal and
            # it thought the move had missed). The reader bounds the damage (`max_damage(k, i)`: the levels, stats,
            # types, stages; i = the foe's place in `enemies`): (bound, the foe's HP, the move's name) or None
            try:
                got = [self.r.max_damage(k, i) for i, e in enumerate(enemies) if e in foes]
                if got and all(got):
                    worst = max(got, key=lambda d: d[0] - d[1])
                    if worst[0] < worst[1]:
                        return None
                    risk = (f"{worst[2]} peut lui faire jusqu'à {worst[0]} PV (coup critique compris), il lui en "
                            f"reste {worst[1]} : risque de K.O. ; une attaque plus faible ou de statut passe, elle. ")
            except Exception:  # noqa: BLE001  (not readable: refused as before)
                pass
        return (f"fight: pas fait : {names} sauvage JAMAIS CAPTURÉ (absent du Pokédex) : capture-le (./g catch). "
                f"{risk}Pour l'attaquer quand même (s'il ne peut pas être capturé ici) : ./g fight {k} force")

    def mark_balls(self, st):
        """A wild battle: `balls` on the state, the BALLS block of the agent's `state`: each ball of the bag, its
        multiplier and its chance per throw against this Pokémon (balls.py)."""
        try:
            got = balls.info(self, st)
        except Exception:  # noqa: BLE001  (between two screens)
            got = None
        if got:
            st["balls"] = got["lines"]

    def peek_balls(self, out):
        """`peek`'s `balls` (the window's BALLS block: balls.window rows), only in a wild battle where `state` has the
        block. Cached while the battle stands still (the foes' HP / status, the turn, the bag's balls, the menu:
        computing it reads the bag, the ROM's tables and the battle's structures)."""
        foes = out.get("enemies") or ([out["enemy"]] if out.get("enemy") else [])
        if out.get("battle") != 1 or not foes:
            self._peek_balls = None
            return
        try:
            key = (tuple((e.get("dex"), e.get("hp"), e.get("status"), e.get("turns")) for e in foes),
                   tuple(sorted(balls.owned(self).items())) if self.gen != 3 else
                   tuple(q for _, q in out.get("bag") or [] if q), out.get("menu"))
        except Exception:  # noqa: BLE001  (between two screens)
            return
        old = getattr(self, "_peek_balls", None)
        if old and old[0] == key and time.time() - old[1] < 2:
            if old[2]:
                out["balls"] = old[2]
            return
        try:
            got = balls.info(self, out)
        except Exception:  # noqa: BLE001  (between two screens)
            got = None
        rows = balls.window(got) if got else None
        self._peek_balls = (key, time.time(), rows)
        if rows:
            out["balls"] = rows

    def peek(self, with_map=False):
        """State for the dashboard; with_map: also the whole current map (its minimap)."""
        out = self.r.read_state()
        if with_map:
            try:
                fm = self.full_map()
            except Exception:  # between maps (warp, fade): no map this time
                fm = None
            out["full_map"] = fm and {k: fm[k] for k in ("rows", "exits", "colors", "kinds", "labels", "objects",
                                                         "origin", "player_icon") if k in fm}
            if fm:  # the same text as the agent's ./g map (the window can show it as is)
                out["full_map"]["text"] = self.map_view(fm)
                # a berry tree's fruit: its bag picture on the minimap (ripe, or picked today: greyed)
                objs = out["full_map"].get("objects") or []
                if any(o.get("kind") == "berry" and o.get("berry") for o in objs):
                    out["full_map"]["objects"] = [{**o, "icon": self.item_icon(o["berry"])}
                                                  if o.get("kind") == "berry" and o.get("berry") else o for o in objs]
        # (enemy is enemies[0]: the same dict, dressed once)
        for mon in out.get("party", []) + (out.get("enemies") or ([out["enemy"]] if out.get("enemy") else [])):
            self.dress(mon)
        # whether the Pokédex has each opponent's species, wild or trainer's (the window's "attrapé" mark on its card)
        if out.get("battle") and hasattr(self.r, "owned"):
            for e in out.get("enemies") or ([out["enemy"]] if out.get("enemy") else []):
                try:
                    got = self.r.owned(e.get("dex") or 0)
                except Exception:  # noqa: BLE001  (between two screens: no mark this time)
                    got = None
                if got is not None:
                    e["owned"] = got
        # the place in each language for the team panel (the agent keeps its own form)
        if self.gen == 3 and hasattr(self.r, "fr_map") and out.get("map_id", "-") != "-":  # (not Mystery Dungeon)
            key, _, _ = self.r.position()
            if key:
                out["map_fr"], out["map_en"] = self.r.fr_map(key), self.r.maps.get(key, out.get("map"))
        elif (self.gen != 3 or not hasattr(self.r, "fr_map")) and out.get("map"):
            out["map_fr"], out["map_en"] = lang.place_fr(out["map"]), out["map"]
            if self.r.jp:
                out["map_jp"] = lang.place_jp(out["map"])
        out["msg"] = ""
        out["gen"] = self.gen  # (the window: how fast the party icons move)
        self.peek_balls(out)  # (the window's BALLS block, a wild battle only)
        out["pockets"] = self.pockets(out.get("bag") or [])
        out["pokedex"] = pokedex.peek(self)   # (the window's Pokédex tab; never raises)
        out["boxes"] = boxes.peek(self)   # (the window's Boîte tab: a summary, the boxes in a file; never raises)
        # the game's own options (the window's Réglages tab): the readers that know them; None when not readable
        try:
            out["options"] = self.r.options() if hasattr(self.r, "options") else None
        except Exception:  # noqa: BLE001  (title screen, between two screens: never breaks the peek)
            out["options"] = None
        out["stylus"] = hasattr(self.emu, "touch")  # the bottom half of the picture takes the mouse as a stylus
        out["recording"] = bool(self.journal)
        if self.rp:
            out["replay"] = self.rp.status()
        out["palette"] = self.palette if self.dmg else "cgb"
        if self.dmg:  # the window's palette menu: (name, label)
            out["palettes"] = [[k, v[0]] for k, v in games.DMG_PALETTES.items()]
        out["speed"] = self.speed
        out["sound"] = self.sound.on
        out["volume"] = self.sound.volume
        out["sound_error"] = self.sound.error
        return out

    def item_icon(self, name):
        """The bag's picture of the item called `name` (in the ROM's language), None when there is none."""
        if not name:
            return None
        try:
            if hasattr(self.r, "item_slug"):
                return item_icons.path_named(self.r.item_slug(name))
            ids = self.r.item_ids() if hasattr(self.r, "item_ids") else {}
            return item_icons.path(self.gen, ids.get(name))
        except Exception:  # noqa: BLE001  (a picture only)
            return None

    def dress(self, mon):
        """For the dashboard's team cards: species name in English and French, party-menu icon, the held item's
        icon."""
        dex = mon.get("dex") or 0
        icon = self.item_icon(mon.get("item"))
        if icon:
            mon["item_icon"] = icon
        names = icons.names(dex) or lang.names("species", mon.get("species"))
        mon["name_en"], mon["name_fr"] = names.get("E", mon.get("species")), names.get("F", mon.get("species"))
        if getattr(self.r, "jp", False):
            mon["name_jp"] = names.get("J", mon.get("species"))
        mon["icon"] = icons.path(self.name, dex)
        # the rest in French and in English, for the panel (the ROM gives its own language)
        lang.dress_blocks(mon, getattr(self.r, "jp", False))

    def machine_move(self, name, number):
        """The move a TM / HM of the bag teaches (the item's name, its number); None for any other item, and when
        the reader does not know it (Gen 1 / 2)."""
        try:
            if number is None or hasattr(self.r, "item_slug"):
                return None
            if self.gen == 3:
                e = self.r.items[number] if 0 < number < len(self.r.items) else None
                mv = (e or {}).get("tm_hm_move_id")
                return self.r.local(self.r.moves[mv]) if mv and 0 < mv < len(self.r.moves) else None
            label = self.r.tm_label(number) if hasattr(self.r, "tm_label") else name   # "CT70 (Flash)"
            return label[len(name):].strip(" ()") or None if label.startswith(name) else None
        except Exception:  # noqa: BLE001  (a bubble's extra line only)
            return None

    def pockets(self, bag):
        """The bag by pocket, for the window: [{"pocket", "items": [{"name", "fr", "en"(, "jp"), "qty"(, "icon")}]}].
        Gen 1 has one pocket (the reader's flat bag). "icon" is the item's picture file, once it is there."""
        out = []
        try:
            pockets = self.r.pockets() if hasattr(self.r, "pockets") else [("items", bag)]
        except Exception:  # noqa: BLE001  (title screen, between saves)
            return out
        jp = getattr(self.r, "jp", False)
        try:
            ids = self.r.item_ids() if hasattr(self.r, "item_ids") else {}
        except Exception:  # noqa: BLE001
            ids = {}
        keys = getattr(self.r, "POCKET_KEYS", {})
        # the descriptions (the window's bubble): the reader's own (its ROM's language), the Gen 3 table by item
        # number in a Gen 3 game; Mystery Dungeon's items are other things under the same names (no Gen 3 text)
        try:
            own = self.r.item_descs() if hasattr(self.r, "item_descs") else {}
        except Exception:  # noqa: BLE001
            own = {}
        tongue = getattr(self.r, "desc_tongue", None) or games.GAMES[self.name].get("lang") or "E"
        dungeon = hasattr(self.r, "item_slug")
        for pocket, items in pockets:
            rows = []
            for name, qty in items:
                n = lang.names("items", name)
                row = {"name": name, "fr": n["F"], "en": n["E"], "qty": qty, **({"jp": n["J"]} if jp else {})}
                number = ids.get(name) if self.gen == 3 and not dungeon else None
                desc = lang.item_desc(self.name, name, number, own.get(name), tongue, others=not dungeon)
                for code, field in (("F", "desc_fr"), ("E", "desc_en"), ("J", "desc_jp")):
                    if desc.get(code) and (code != "J" or jp):
                        row[field] = desc[code]
                move = self.machine_move(name, ids.get(name))
                if move:
                    m = lang.names("moves", move)
                    row.update({"move_fr": m["F"], "move_en": m["E"], **({"move_jp": m["J"]} if jp else {})})
                icon = (item_icons.path_named(self.r.item_slug(name)) if hasattr(self.r, "item_slug")
                        else item_icons.path(self.gen, ids.get(name)))
                if icon:
                    row["icon"] = icon
                rows.append(row)
            out.append({"pocket": keys.get(pocket, pocket), "items": rows})
        return out

    # states ---------------------------------------------------------------------------------
    def load(self, path, note=True):
        if self.journal and note:  # a state loaded in the middle of a session: kept, the replay loads it too
            self.journal.state_loaded(Path(path).read_bytes())
        self.emu.load_state(path)
        self.tick(2)

    def event(self, text):
        """`./g event`: this game's event legendaries and whether each is unlocked; `./g event <name>` unlocks one
        as an Action Replay code does (the reader writes the key item and the flags: `event_unlock`). The memory
        changes between two frames, outside the buttons a recording keeps: the state that results is kept in the
        recording like a loaded state, so a replay goes on from it."""
        rows = legends.events(self.name)
        if not rows:
            out = legends.out_of_reach(self.name)
            return ("event: aucun événement à débloquer dans ce jeu"
                    + (" ; hors de portée ici : " + out if out else ""))
        if not hasattr(self.r, "event_unlock"):
            return "event: pas encore disponible dans ce jeu"

        def line(e, state):
            mark = {True: "débloqué", False: "pas débloqué"}.get(state, "état non lu")
            return f"{e['key']} : {e['pokemon']} ({legends.item(self.name, e)}) — {mark}"
        if not text.strip():
            return ("événements de ce jeu (`./g event <nom>` en débloque un) :\n"
                    + "\n".join(line(e, self.r.event_state(e["key"])) for e in rows))
        e = legends.find(self.name, text)
        if not e:
            return (f"event: « {text} » ne désigne pas un événement de ce jeu (ou en désigne plusieurs) ; ceux du "
                    "jeu : " + ", ".join(r["key"] for r in rows))
        where = f"Ensuite ({e['need']}) : {e['how']}."
        if self.r.event_state(e["key"]):
            return f"event {e['key']}: déjà débloqué. {where}"
        why = self.r.event_unlock(e["key"])
        if why:
            return f"event {e['key']}: pas débloqué : {why}"
        self.tick(2)
        if self.journal:
            tmp = self.states / "event.tmp"
            self.emu.save_state(tmp)
            self.journal.state_loaded(tmp.read_bytes())
            tmp.unlink(missing_ok=True)
        if not self.r.event_state(e["key"]):
            return f"event {e['key']}: écrit, mais le jeu ne le montre pas débloqué : dis-le au propriétaire"
        return f"event {e['key']}: débloqué, {legends.unlocked(self.name, e)}. {where}"

    def save(self, path):
        self.emu.save_state(path)

    # (the named states an agent makes with ./g save: at most this many per game; past it the least useful go to the
    # recycle bin. Emerald's agent had made 2700 of them in a month.)
    STATES_KEPT = 50

    def kept_names(self):
        """The state names memoire.md or ordres.md cite (agent/<game>/): never pruned."""
        text = ""
        for f in ("memoire.md", "ordres.md"):
            try:
                text += (ROOT / "agent" / self.name / f).read_text(encoding="utf-8") + "\n"
            except OSError:
                pass
        return {p.stem for p in self.states.glob("*.state")
                if re.search(r"(?<![\w-])" + re.escape(p.stem) + r"(?![\w-])", text)}

    def state_used(self, name):
        """A named state loaded: when (runtime use, states-used.json beside the states), for prune_states."""
        f = self.states / "states-used.json"
        try:
            used = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            used = {}
        used[name] = time.time()
        f.write_text(json.dumps(used), encoding="utf-8")

    def prune_states(self, just):
        """Past STATES_KEPT named states, the least useful go to the recycle bin: the ones neither cited in
        memoire.md / ordres.md nor just saved, the longest ago saved or loaded first. autosave is no named state.
        Returns the names removed."""
        named = [p for p in self.states.glob("*.state") if p.stem != "autosave"]
        if len(named) <= self.STATES_KEPT:
            return []
        try:
            used = json.loads((self.states / "states-used.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            used = {}
        keep = self.kept_names() | {just}
        last = lambda p: max(p.stat().st_mtime, used.get(p.stem, 0))   # noqa: E731
        spare = sorted((p for p in named if p.stem not in keep), key=last)
        out = spare[:len(named) - self.STATES_KEPT]
        to_recycle_bin(out)
        for _ in range(20):   # (what really went: the last file can still show for a moment after the call)
            if not any(p.exists() for p in out):
                break
            time.sleep(0.05)
        out = [p for p in out if not p.exists()]
        if out:
            for p in out:
                used.pop(p.stem, None)
            (self.states / "states-used.json").write_text(json.dumps(used), encoding="utf-8")
        return [p.stem for p in out]

    def save_named(self, name):
        """`./g save name`: the state, then the pruning (said in the answer, with how to keep one)."""
        self.save(self.states / f"{name}.state")
        gone = self.prune_states(name)
        if not gone:
            return f"saved {name}"
        shown = ", ".join(gone[:8]) + (f" (+{len(gone) - 8})" if len(gone) > 8 else "")
        return (f"saved {name} ; {self.STATES_KEPT} sauvegardes au plus : retirée(s), les moins utiles (ni citées dans "
                f"memoire.md, ni sauvées ou chargées récemment) : {shown}. Pour en garder une, cite son nom dans "
                "memoire.md")

    def autosave_now(self):
        """The game's own save point (after every command, and when the emulator stops), with its picture for
        the game menu."""
        if self.rp:
            return
        self.save(self.autosave)
        if self.journal:
            self.journal.autosaved()
        try:
            Image.fromarray(self.rgb()).save(self.states / "resume.webp", "WEBP", lossless=True, quality=80, method=4)
        except Exception:  # noqa: BLE001
            pass

    # inputs ---------------------------------------------------------------------------------
    def press(self, button, hold=HOLD_FRAMES, after=AFTER_FRAMES):
        self.emu.press(button)
        self.tick(hold)
        self.emu.release(button)
        self.tick(after)

    def touch(self, x, y, hold=6, after=AFTER_FRAMES):
        """The stylus down on the bottom screen's pixel (x, y) for `hold` frames."""
        self.emu.touch(x, y)
        self.tick(max(int(hold), 1))
        self.emu.untouch()
        self.tick(after)

    def stroke(self, points, frames=4, after=AFTER_FRAMES):
        """The stylus drawn through the points without lifting: `frames` frames from each point to the next (it
        moves a little every frame, so a slow stroke is smooth and a fast one still passes by every point)."""
        x0, y0 = points[0]
        self.emu.touch(x0, y0)
        self.tick(2)
        for x1, y1 in points[1:]:
            n = max(int(frames), 1)
            for k in range(1, n + 1):
                self.emu.touch(round(x0 + (x1 - x0) * k / n), round(y0 + (y1 - y0) * k / n))
                self.tick(1)
            x0, y0 = x1, y1
        self.tick(2)
        self.emu.untouch()
        self.tick(after)

    def reset_console(self):
        """`reset` in a press sequence (Game Boy / Color): the console switched off and on at this frame, the
        cartridge's battery RAM kept as it is (a save cut in the middle stays half written: the cloning glitch).
        The power-on state goes into the recording like a loaded state, so a replay goes on from it."""
        if not hasattr(self.emu, "reset"):
            raise ValueError("reset: only on Game Boy / Game Boy Color")
        self.emu.reset()
        for b in self.pad_held:  # (the owner's controller still holds these: the new console sees them too)
            self.emu.press(b)
        if self.journal:
            tmp = self.states / "reset.tmp"
            self.emu.save_state(tmp)
            self.journal.state_loaded(tmp.read_bytes())
            tmp.unlink(missing_ok=True)
        self.publish()

    def run_seq(self, seq):
        """seq: tokens like 'a', 'up*3', 'wait60', 'hold:right:40', 'down+start', 'touch:120,80:6' (DS), 'reset'
        (GB / GBC: power off and on at that frame, the cartridge's save kept)."""
        for tok in seq.split():
            tok = tok.lower()
            if tok == "reset":
                self.reset_console()
                continue
            if tok.startswith("touch:"):  # the stylus inside a sequence, for a rhythm: touch:x,y[:frames held]
                if not hasattr(self.emu, "touch"):
                    raise ValueError("touch: this console has no touch screen")
                _, xy, *n = tok.split(":")
                x, y = (int(v) for v in xy.split(","))
                self.touch(x, y, hold=int(n[0]) if n else 6, after=2)
                continue
            if tok.startswith("wait"):
                self.tick(int(tok[4:] or 60))
                continue
            if tok.startswith("hold:"):
                _, b, n = tok.split(":")
                self.press(b, hold=int(n), after=4)
                continue
            if "+" in tok:
                # two buttons together, "down+start" or "down+start:20": the first is held, the second joins it 4
                # frames later and both stay down n frames (16 = one step). A START held in the middle of a step
                # opens the menu when the step ends.
                first, _, rest = tok.partition("+")
                second, _, n = rest.partition(":")
                if first not in self.emu.buttons or second not in self.emu.buttons:
                    raise ValueError(f"unknown token {tok!r}")
                self.emu.press(first)
                self.tick(4)
                self.emu.press(second)
                self.tick(int(n or 16))
                self.emu.release(first)
                self.emu.release(second)
                self.tick(AFTER_FRAMES)
                continue
            n = 1
            if "*" in tok:
                tok, n = tok.split("*")
                n = int(n)
            if tok not in self.emu.buttons:
                raise ValueError(f"unknown token {tok!r}")
            for _ in range(n):
                if tok in ("up", "down", "left", "right"):
                    # one full tile step in overworld (16 frames) and one cursor move in menus
                    self.press(tok, hold=10, after=8)
                else:
                    self.press(tok)

    def tiles(self):
        return self.r.tiles()

    def settle(self, quiet=20, max_frames=600):
        """Tick until the tile buffer stops changing for `quiet` frames (Gen 3: until text stops printing)."""
        if self.gen == 3:
            self.tick(quiet)
            self.wait_printing(max_frames)
            return
        # (the ▼ of a box waiting for A blinks every 16 frames (0xEE <-> the border or a blank): not a change, else
        # every page of text waited the whole max_frames, 10 s; seen 2026-11-30 in Crystal)
        same = lambda a, b: a == b or all(x == y or x == 0xEE or y == 0xEE for x, y in zip(a, b))  # noqa: E731
        last, still = self.tiles(), 0
        for _ in range(max_frames // 2):
            self.tick(2)
            cur = self.tiles()
            still = still + 2 if same(cur, last) else 0
            last = cur
            if still >= quiet:
                return

    def has_text(self):
        rows = self.r.screen_text()
        # the bottom message box with something in it (short lines like "Okay..." count too)
        box = rows[12].startswith("┌") and rows[17].startswith("└")
        return ram.has_text(rows) or (box and sum(ch.isalnum() for r in rows[13:17] for ch in r[1:19]) >= 2)

    def advance_text(self, n):
        """Press A through dialogue; the result also quotes what was said (the agent only sees the end)."""
        self.said = []
        res = self.advance_text3(n) if self.gen == 3 else self.advance_text12(n)
        if self.gen == 3 and res.startswith("menu/choice visible"):
            self.note_text(final=True)   # (the question above the menu: its printer has finished)
        if self.said:
            quote = " / ".join(self.said)
            res += " | lu : " + (quote if len(quote) < 700 else "…" + quote[-700:])
        return res

    def note_text(self, final=False):
        """Remember the dialogue lines on screen, once each, in order (for advance_text)."""
        if self.gen == 3:
            # active printers; finished ones too while their box waits for A (a message's last paragraph: a field
            # script's message box (window 0), a PokéNav call) or a menu waits under them (`final`: its question)
            call = "EXECUTEMATCHCALL" in self.r.active_tasks()
            box = final or call or (self.r.callback2() == self.r.s("CB2_OVERWORLD") & ~1 and self.script_running())
            texts = self.r.texts(finished=True) if final and not self.r.lay.get("static") else self.r.texts()
            lines = [ln.strip() for window, active, text in texts
                     if active or (box and (call or window == 0)) for ln in text.split("\n") if ln.strip()]
        else:
            rows, t = self.r.screen_text(), self.r.tiles()
            # the message box: text on rows 14 and 16, between the borders (full charset: "'s" is one tile)
            if not rows[12].startswith("┌"):
                lines = []
            elif self.r.jp:  # one char per tile, ゛/゜ taken from the row above
                lines = [rows[r][1:19] for r in (14, 16)]
            else:
                lines = ["".join(self.r.chars.get(t[r * 20 + c], "·") for c in range(1, 19)) for r in (14, 16)]
        for ln in lines:
            if "│" in ln or "▶" in ln:  # a menu box (FIGHT/ITEM...), not dialogue
                continue
            ln = ln.replace("·", " ").strip(" ▼")
            # Gen 3 keeps every line of a scrolling message in the printer: compare with all of them;
            # Gen 1/2 only see the box, where battle messages repeat ("used TACKLE!")
            seen = self.said if self.gen == 3 else self.said[-4:]
            if sum(ch.isalnum() for ch in ln) < 2 or ln in seen:
                continue
            if self.said and ln.startswith(self.said[-1]):  # the same line, read while it was printing
                self.said[-1] = ln
            else:
                self.said.append(ln)

    def advance_text12(self, n):
        """Press A through dialogue up to n times; stop at menus (cursor ▶) or when the box closes."""
        # (Gen 2's PC box list has a sprite for its cursor: no ▶, but A there opens a Pokémon's menu)
        menu = lambda: 0xED in self.tiles() or bool(getattr(self.r, "storage_cursor", lambda: None)())  # noqa: E731
        for i in range(n):
            self.settle()
            self.note_text()
            if menu():
                return f"menu/choice visible after {i} presses"
            if not self.has_text():
                # may be a fade/transition between boxes: give it time before giving up
                self.tick(120)
                self.settle()
                if menu():
                    return f"menu/choice visible after {i} presses"
                if not self.has_text():
                    return f"no text after {i} presses"
            self.press("a", hold=6, after=6)
        self.settle()
        return f"pressed A {n} times"

    def battle_menu(self):
        """True when the FIGHT/PKMN/ITEM/RUN menu is up."""
        return self.r.fight_tiles in self.tiles()  # "FIGHT", "ATTAQ", "たたかう"

    def fight(self, slot):
        """Use move `slot` (1-4) and advance text until next decision or battle end."""
        if self.gen == 3:
            return self.fight3(slot)
        self.settle()
        if not self.battle_menu():
            return "not at battle menu"
        self.run_seq("left up a")
        self.settle()
        want = slot - 1
        if want >= max(self.r.lead_move_count(), 1):  # approx: lead mon
            self.press("b")
            return f"slot {slot} empty"
        # the move list cursor wraps, so read its row from the tile buffer (rows 13-16)
        for _ in range(4):
            cur = self.move_cursor()
            if cur is None or cur == want:
                break
            self.press("down" if cur < want else "up", hold=4, after=8)
        if self.move_cursor() != want:
            self.press("b")
            return f"could not select move {slot}"
        self.press("a")
        return self.advance_text(30)

    def move_cursor(self):
        t = self.tiles()
        if self.r.jp:  # Japanese: moves on rows 10, 12, 14, 16 (゛ rows between)
            for row in (10, 12, 14, 16):
                if 0xED in t[row * 20:row * 20 + 8]:
                    return (row - 10) // 2
            return None
        for row in range(12, 18):
            if 0xED in t[row * 20:row * 20 + 8]:
                return row - 13
        return None

    def run_away(self):
        if self.gen == 3:
            return self.run3()
        self.settle()
        if not self.battle_menu():
            return "not at battle menu"
        self.run_seq("left up down right a")
        return self.advance_text(10)

    def full_map(self):
        return self.r.full_map() if hasattr(self.r, "full_map") else None

    def map_view(self, fm=None):
        """The whole current map with coordinates, the player, warps and exits (op `map`)."""
        fm = fm or self.full_map()
        if not fm:
            return "pas de carte complète pour ce jeu : utilise la grille et l'image"
        _, px, py = self.r.position()
        # (the DS maps' rows start at "origin": the part shown of a matrix whose coordinates run into the hundreds;
        # the numbers printed are the map's own)
        ox, oy = fm.get("origin") or (0, 0)
        px, py = px - ox, py - oy
        rows = [list(r) for r in fm["rows"]]
        for x, y in fm.get("falls", ()):
            rows[y][x] = "|"
        for x, y in fm.get("rails", ()):
            rows[y][x] = "="
        bumpy = {(x, y) for x, y, b in fm.get("acro", ()) if b == 0xD1}
        for x, y in bumpy:
            rows[y][x] = "%"
        for x, y in fm.get("slopes", ()):
            rows[y][x] = "/"
        # trainers not beaten yet: '!' (the games' own mark when one spots the player) instead of 'N'
        fresh = [o for o in fm.get("objects") or () if o.get("trainer") == "new"]
        for o in fresh:
            if 0 <= o["y"] - oy < len(rows) and 0 <= o["x"] - ox < len(rows[0]):
                rows[o["y"] - oy][o["x"] - ox] = "!"
        if 0 <= py < len(rows) and 0 <= px < len(rows[0]):
            rows[py][px] = "@"
        w = len(rows[0])
        lines = ["    " + "".join(str(x // 10 % 10) if x % 10 == 0 else " " for x in range(ox, ox + w)),
                 "    " + "".join(str(x % 10) for x in range(ox, ox + w))]
        lines += [f"{(y + oy) % 1000:3d} " + "".join(r) for y, r in enumerate(rows)]
        legend = [(chars, text) for chars, text in (('"', '" = hautes herbes'), ("T", "T = arbre"),
                                                    ("C", "C = petit arbre à couper (CS Coupe : face à lui, "
                                                          "press a, OUI ; il repousse en changeant de carte)"),
                                                    ("H", "H = arbre à secouer (Coup d'Boule, CT02 : face à lui, press "
                                                          "a, OUI ; un Pokémon sauvage peut en tomber, parfois "
                                                          "introuvable ailleurs ; on ne passe pas)"), ("~", "~ = eau (Surf)"),
                                                    ("|", "| = cascade (se descend en surfant vers le bas ; se monte "
                                                          "par Cascade : au pied, tourné vers le haut, press \"a\", "
                                                          + (self.r.yes_label() if fm.get("falls") else "OUI") + ")"),
                                                    ("v^<>", "v ^ < > = rebord à sauter dans ce sens seulement"),
                                                    ("=", "= = rail du Vélo Cross (seul ce vélo y passe : goto "
                                                          "le suit, le long des rails et d'un rail isolé à l'autre "
                                                          "par des sauts de côté, B et la direction ensemble)"),
                                                    ("/", "/ = pente boueuse (se descend vers le bas ; ne se monte "
                                                          "qu'en Vélo Course lancé : goto le fait)"),
                                                    ("%", "% = pente bosselée (ni à pied ni en Vélo Course : seul le "
                                                          "Vélo Cross la monte et la descend, en sautillant, B tenu "
                                                          "puis la direction : goto le fait)"))
                  if any(ch in r for r in fm["rows"] for ch in chars) or (chars == "|" and fm.get("falls"))
                  or (chars == "=" and set(map(tuple, fm.get("rails", ()))) - bumpy)
                  or (chars == "/" and fm.get("slopes")) or (chars == "%" and bumpy)]
        if fresh:
            legend.append(("!", "! = dresseur pas encore battu (il te défie s'il te voit ou si tu lui parles)"))
        if legend:
            lines.append(", ".join(text for _, text in legend))
        lines.append("D = portes/escaliers/passages : "
                     + ("; ".join(f"({x},{y}) → {n}" for x, y, n in fm["warps"]) or "aucun"))
        objs = fm.get("objects") or []
        if objs:   # (the readers that tell objects apart: N is any of them on the map)
            look = {"up": "↑", "down": "↓", "left": "←", "right": "→"}
            items = [f"({o['x']},{o['y']})" for o in objs if o.get("kind") == "item"]
            people = [f"({o['x']},{o['y']}){look.get(o.get('facing'), '')}" for o in objs
                      if o.get("kind") == "person" and o.get("trainer") != "new"]
            trainers = [f"({o['x']},{o['y']}){look.get(o.get('facing'), '')}" for o in fresh]
            # (by name when the reader knows it: "rocher (Force : le pousser) (5,7), (6,7)")
            named = {}
            for o in objs:
                if o.get("kind") == "thing":
                    named.setdefault(o.get("what") or "chose", []).append(f"({o['x']},{o['y']})")
            things = [f"{what} {', '.join(at)}" for what, at in named.items()]
            berries = [f"({o['x']},{o['y']}) {self.berry_words(o)}" for o in objs if o.get("kind") == "berry"]
            lines.append("N = " + " ; ".join(part for part in (
                "dresseurs pas encore battus (!, flèche : où il regarde) : " + ", ".join(trainers) if trainers else "",
                "objets au sol : " + ", ".join(items) if items else "",
                "personnages (flèche : où il regarde) : " + ", ".join(people) if people else "",
                "choses : " + " · ".join(things) if things else "",
                "arbres à baies (face à l'arbre, A) : " + ", ".join(berries) if berries else "") if part))
        lines.append("sorties par les bords : "
                     + (", ".join(f"{side} → {n}" for side, n in fm["exits"].items()) or "aucune"))
        return "\n".join(lines)

    def berry_words(self, o):
        """A berry tree's state for ./g map: "Baie Oran prête (3)", "Baie Oran en fleur, à arroser, prochain stade
        dans ~4 h", "terreau vide", "déjà cueilli aujourd'hui"."""
        name = o.get("berry") or ""
        state = o.get("state")
        if state == "empty":
            return "terreau vide (on peut y planter une baie)"
        if state == "picked":
            return f"{name} déjà cueilli(e) aujourd'hui (repousse demain)"
        if state == "ripe":
            n = f" ×{o['count']}" if o.get("count") else ""
            fall = f" (tombent dans ~{o['hours']:g} h, puis repoussent)" if o.get("hours") is not None else ""
            return f"{name}{n} PRÊT(E) à cueillir{fall}"
        stage = {"planted": "planté(e)", "sprouted": "pousse", "taller": "grandit", "flowering": "en fleur"}
        out = f"{name} {stage.get(o.get('stage'), 'pousse')}"
        if o.get("water"):
            can = "Chobidou" if self.gen == 4 else "Arrosoir Wailmer"   # (Gen 4: dry soil loses berries)
            out += f", à arroser ({can} : plus de baies)"
        if o.get("hours") is not None:
            out += f", stade suivant dans ~{o['hours']:g} h"
        return out

    def goto(self, tx, ty):
        """Walk to map coordinates (tx, ty): BFS over the whole current map when the reader knows it
        (warps are avoided unless they are the target; a person in the way makes it re-plan), else over
        the visible 9x10 grid. Games without a collision grid (Gen 2) just walk dx then dy."""
        if self.full_map():
            return self.goto_full(tx, ty)
        return self.goto_visible(tx, ty)

    def goto_full(self, tx, ty):
        for _attempt in range(5):
            fm = self.full_map()
            key, px, py = self.r.position()
            if (px, py) == (tx, ty):
                return "arrived"
            rows = fm["rows"]
            h, w = len(rows), len(rows[0])
            gx, gy = min(max(tx, 0), w - 1), min(max(ty, 0), h - 1)  # off-map target: its edge cell first

            # surfing (Gen 3): water and land are both walked (a step onto land jumps ashore); from land the
            # water is entered by hand (Surf asked by the game)
            surfing = self.gen in (2, 3) and hasattr(self.r, "surfing") and self.r.surfing()
            # Gen 3 levels (full_map's `elev`, ram3.elevation): a step between two other levels (neither 0 nor 15)
            # is blocked, except from the water onto land at level 3 (ashore: Surf ends); the player's level
            # follows the tiles stepped on (kept on 15: over / under a bridge). Ledge jumps ignore levels
            elev = fm.get("elev")
            falls = set(fm.get("falls", ()))
            slopes = set(fm.get("slopes", ()))   # (muddy slopes: the player slides south on them)
            ledge = {(1, 0): ">", (-1, 0): "<", (0, 1): "v", (0, -1): "^"}
            dist = lambda p: abs(p[0] - gx) + abs(p[1] - gy)  # noqa: E731
            # bikes (Emerald / Ruby, PlayerAvatar.flags): the Acro Bike rides the rails (0xD6 horizontal, 0xD5
            # vertical) along their direction and reaches the isolated ones (0xD4 horizontal, 0xD3 vertical) by side
            # jumps from a rail of the same direction (B and the direction together); the Mach Bike climbs a muddy
            # slope going north at full speed (a run-up from a tile below its foot)
            flags = self.r.avatar_flags() if self.gen == 3 else 0
            bikes = {"acro": {(x, y): b for x, y, b in fm.get("acro", ())} if flags & 4 else {}, "mach": bool(flags & 2)}
            # (a bike does not enter long grass, Emerald / Ruby behaviour 0x03: Route 119's; goto stood "stopped")
            no_bike = set(map(tuple, fm.get("long_grass", ()))) if flags & 6 else set()

            def acro_move(p, n, dx, dy):
                """Acro Bike, a step from or onto a rail: "ride", "jump" (a side jump) or None (blocked)."""
                pb, nb = bikes["acro"].get(p), bikes["acro"].get(n)
                if pb == 0xD1 or nb == 0xD1:   # (a bumpy slope: bunny hops, from and onto it or flat ground only)
                    return "hop" if pb in (None, 0xD1) and nb in (None, 0xD1) else None
                if (pb in (0xD4, 0xD6) and dy) or (pb in (0xD3, 0xD5) and dx):
                    return "jump" if nb in ((0xD4, 0xD6) if dy else (0xD3, 0xD5)) else None
                return "ride" if nb is None or (nb == 0xD6 and dx) or (nb == 0xD5 and dy) else None

            def plan(start, z, surf, goals, ashore=True, climb=False, board=False):
                """BFS over states (x, y, level, surfing): (prev, the first state on a goal or None, the state
                closest to (gx, gy)). A goal is entered even when not walkable (a person, a sign). ashore=False: the
                waters a surfer reaches start from (tiles '~' or levels 1 and 15, down waterfalls too), backwards;
                climb: up waterfalls too (Waterfall); board: Surf starts from a bank (land at level 3 beside water at
                another level, pret IsPlayerFacingSurfableFishableWater)."""
                s0 = (*start, z, surf)
                prev, q, best = {s0: None}, deque([s0]), s0
                while q:
                    cur = q.popleft()
                    if dist(cur) < dist(best):
                        best = cur
                    if cur[:2] in goals:
                        return prev, cur, best
                    x, y, z, surf = cur
                    ok = '."~' if surf else '."'
                    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                        n = (x + dx, y + dy)
                        if not (0 <= n[0] < w and 0 <= n[1] < h):
                            continue
                        c, ns = rows[n[1]][n[0]], surf
                        if surf and c == "N" and n in goals and elev and z and int(elev[n[1]][n[0]], 16) not in (0, z):
                            # a person / item ball on land is not reached from the water: A from a surfer at level
                            # 1 finds no object at level 3 (pret GetObjectEventIdByPosition's elevation check; seen:
                            # goto stopped on the water above Route 104's PP ball, A did nothing): ashore beside it
                            continue
                        if board and not surf and c == "~" and n not in falls and rows[y][x] in '."' \
                                and elev[y][x] == "3" and elev[n[1]][n[0]] not in "03f":
                            s = (*n, int(elev[n[1]][n[0]], 16), True)   # (Surf from this bank)
                            if s not in prev:
                                prev[s] = cur
                                q.append(s)
                            continue
                        if n in no_bike and n not in goals:
                            continue
                        if bikes["acro"] and not surf and ((x, y) in bikes["acro"] or n in bikes["acro"]):
                            move = acro_move((x, y), n, dx, dy)
                            if move is None or move == "hop" and c in "v^<>":
                                continue
                            if n in bikes["acro"]:
                                c = "."   # (a rail: ridden or jumped onto on this bike)
                        if c == ledge[(dx, dy)]:
                            n = (n[0] + dx, n[1] + dy)  # one step onto a ledge jumps over it (one way)
                            if not (0 <= n[0] < w and 0 <= n[1] < h and rows[n[1]][n[0]] in ok):
                                continue
                        elif not (n in goals or c in ok):
                            continue
                        elif ((x, y) in slopes or n in slopes) and (dx, dy) != (0, 1) and not (
                                bikes["mach"] and (dx, dy) == (0, -1)
                                and ((x, y) in slopes or y + 1 < h and rows[y + 1][x] in '."')):
                            continue  # (a muddy slope is gone down only, up on the Mach Bike with a run-up)
                        elif (n in falls and (dx, dy) != (0, 1)) if ashore else (
                                ((x, y) in falls or n in falls) and (not dy if climb else dy != -1)):
                            continue  # (a waterfall is climbed only by Waterfall; ashore=False goes backwards)
                        elif elev and c in ok:
                            m = int(elev[n[1]][n[0]], 16)
                            if not ashore and c != "~" and m not in (1, 15):
                                continue
                            if z and m not in (0, 15, z):
                                if not (surf and ashore and m == 3 and c != "~"):
                                    continue  # (another level: a bridge's or a platform's side, a ledge over water)
                                ns = False    # (ashore: Surf ends)
                        elif surf and c != "~":
                            ns = False  # (ashore Surf has ended: no way back onto the water)
                        if elev:
                            m = int(elev[n[1]][n[0]], 16)
                            s = (*n, z if m == 15 else m, ns)
                        else:
                            s = (*n, z, ns)
                        if s not in prev:
                            prev[s] = cur
                            q.append(s)
                return prev, None, best

            z0 = self.r.elevation()[0] if elev else 0
            water_goal = self.gen == 3 and rows[gy][gx] == "~" and (gx, gy) == (tx, ty)
            # surfing towards water the surfer does not reach (another lake, above a waterfall): a bank's hint too
            other_water = water_goal and surfing and elev and plan((px, py), z0, True, {(gx, gy)})[1] is None
            if water_goal and (not surfing or other_water):
                yes, bank, here, banks, climb = self.r.yes_label(), None, "", {}, ""
                if elev:
                    # Surf starts from land at level 3 facing water at another level (pret
                    # IsPlayerFacingSurfableFishableWater): this water's banks, the nearest one walked to
                    def banks_of(water):
                        out = {}
                        for x, y, _, _ in water:
                            if rows[y][x] != "~" or (x, y) in falls or elev[y][x] in "03f":
                                continue
                            for dx, dy, face in ((1, 0, "left"), (-1, 0, "right"), (0, 1, "up"), (0, -1, "down")):
                                bx, by = x + dx, y + dy
                                if 0 <= bx < w and 0 <= by < h and rows[by][bx] in '."' and elev[by][bx] == "3":
                                    out.setdefault((bx, by), face)
                        return out
                    gz = int(elev[gy][gx], 16)
                    banks = banks_of(plan((gx, gy), gz, True, set(), ashore=False)[0])
                    _, hit, _ = plan((px, py), z0, surfing, set(banks))
                    bank = hit and (hit[:2], banks[hit[:2]])
                    if not bank and not surfing and falls:
                        # above a waterfall: the banks of the waters below it (then up the falls by Waterfall)
                        below = banks_of(plan((gx, gy), gz, True, set(), ashore=False, climb=True)[0])
                        _, hit, _ = plan((px, py), z0, False, set(below))
                        if hit:
                            bank = (hit[:2], below[hit[:2]])
                            climb = (f" ; cette eau est au-dessus d'une cascade : goto jusqu'à son pied, puis "
                                     f"press \"a\" pour Cascade et {yes}")
                    if not surfing and self.r.elevation()[1] != 3 and any(
                            0 <= px + dx < w and 0 <= py + dy < h and rows[py + dy][px + dx] == "~"
                            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))):
                        here = "Surf ne part pas d'ici (pont ou rebord au-dessus de l'eau) ; "
            if water_goal and other_water and not bank:
                pass  # (no bank reached: the plan below, its closest point or a waterfall's foot)
            elif water_goal and (not surfing or other_water):
                if bank and bank[0] == (px, py):
                    return (f"({tx},{ty}) est sur l'eau : tu es au bord : press \"{bank[1]}\" (vers l'eau), press "
                            f"\"a\" et réponds {yes} à Surf (il faut Surf dans l'équipe et son badge) ; sur l'eau, goto "
                            f"marche sur l'eau et accoste{climb} (at {px},{py})")
                if bank:
                    (bx, by), face = bank
                    other = "une autre eau : " if surfing else ""
                    return (f"({tx},{ty}) est sur l'eau : {other}{here}Surf part du bord ({bx},{by}) : goto {bx} {by}, "
                            f"press \"{face}\" (vers l'eau), press \"a\" et réponds {yes} à Surf (il faut Surf dans "
                            f"l'équipe et son badge) ; sur l'eau, goto marche sur l'eau et accoste{climb} "
                            f"(at {px},{py})")
                if banks:
                    return (f"({tx},{ty}) est sur l'eau : {here}aucun bord d'où Surf part vers cette eau n'est "
                            f"accessible d'ici à pied (bords : " + ", ".join(f"({x},{y})" for x, y in list(banks)[:4])
                            + f") ; elle se rejoint peut-être en surfant depuis une autre eau (at {px},{py})")
                return (f"({tx},{ty}) est sur l'eau : {here}va au bord, tourne-toi vers l'eau (press \"<direction>\"), "
                        f"press \"a\" et réponds {yes} à Surf (il faut Surf dans l'équipe et son badge) ; sur l'eau, "
                        f"goto marche sur l'eau et accoste (at {px},{py})")

            prev, hit, target = plan((px, py), z0, surfing, {(gx, gy)})
            if hit is None and elev and not water_goal and rows[gy][gx] != "~":
                # land reached only by surfing (Route 119's top pool -> the riverside, an island): the first bank of
                # a path that may board the water
                bprev, s, _ = plan((px, py), z0, surfing, {(gx, gy)}, board=True)
                bank = None
                while s is not None and bprev[s] is not None:
                    if s[3] and not bprev[s][3]:
                        bank = (bprev[s][:2], s[:2])
                    s = bprev[s]
                if bank:
                    (bx, by), (wx, wy) = bank
                    face = {(1, 0): "right", (-1, 0): "left", (0, 1): "down", (0, -1): "up"}[(wx - bx, wy - by)]
                    where = "tu es au bord : " if (bx, by) == (px, py) else f"Surf part du bord ({bx},{by}) : goto {bx} {by}, "
                    return (f"({tx},{ty}) ne se rejoint qu'en surfant : {where}press \"{face}\" (vers l'eau), press \"a\" "
                            f"et réponds {self.r.yes_label()} à Surf (il faut Surf dans l'équipe et son badge) ; sur l'eau, "
                            f"goto {tx} {ty} marche sur l'eau et accoste (at {px},{py})")
            if hit is None and no_bike:
                # long grass in a bike's way: the path through it on foot, and where to get back on after it
                grass = set(no_bike)
                no_bike.clear()
                gprev, s, _ = plan((px, py), z0, surfing, {(gx, gy)})
                no_bike |= grass
                steps = []
                while s is not None:
                    steps.append(s[:2])
                    s = gprev[s]
                steps.reverse()
                inside = [k for k, p in enumerate(steps) if p in grass]
                if inside:
                    bx, by = steps[min(inside[-1] + 1, len(steps) - 1)]
                    return (f"({tx},{ty}) : le chemin passe par de l'herbe longue (\") où un vélo ne roule pas : descends "
                            f"du vélo (press \"select\" s'il est enregistré), goto {bx} {by} à pied (après l'herbe), "
                            f"remonte, puis goto {tx} {ty} (at {px},{py})")
            if hit is None and self.gen == 3 and not water_goal and (
                    fm.get("acro") and not bikes["acro"] or slopes and not bikes["mach"]):
                saved, how = dict(bikes), None
                if fm.get("acro") and not saved["acro"]:
                    bikes.update(acro={(x, y): b for x, y, b in fm["acro"]}, mach=False)
                    aprev, s, _ = plan((px, py), z0, surfing, {(gx, gy)})
                    used = set()
                    while s is not None:
                        used.add(bikes["acro"].get(s[:2]))
                        s = aprev[s]
                    if 0xD1 in used:
                        how = ("Vélo Cross", "par une pente bosselée (%), que seul le Vélo Cross monte et descend, en "
                                             "sautillant (sur ce vélo goto le fait : B tenu, puis la direction)")
                    elif used - {None}:
                        how = ("Vélo Cross", "par les rails du Vélo Cross (sur ce vélo goto les suit : le long des rails, "
                                             "et d'un rail isolé à l'autre par des sauts de côté)")
                if not how and slopes and not saved["mach"]:
                    bikes.update(acro={}, mach=True)
                    if plan((px, py), z0, surfing, {(gx, gy)})[1]:
                        how = ("Vélo Course", "par une pente boueuse, qui ne se monte qu'en Vélo Course lancé (sur ce "
                                              "vélo goto la monte)")
                bikes.update(saved)
                if how:
                    return (f"({tx},{ty}) ne se rejoint que {how[1]} : monte sur le {how[0]} (press \"select\" s'il est "
                            f"enregistré, sinon SAC, OBJETS RARES) ; le magasin de vélos de Lavandia échange Vélo Course "
                            f"et Vélo Cross ; puis goto {tx} {ty} (at {px},{py})")
            target = hit or target
            path = []
            while prev[target] is not None:
                path.append(target[:2])
                target = prev[target]
            path.reverse()
            if not path and (gx, gy) == (px, py) and (tx, ty) != (px, py):
                return self.walk(tx - px, ty - py)  # step off the map edge into the next map
            if not path and (gx, gy) in falls:
                return (f"({tx},{ty}) est dans une cascade : on ne s'y arrête pas (en descendant, le courant emporte "
                        f"jusqu'au pied ; elle se monte d'un coup par Cascade) (at {px},{py})")
            if not path and (px, py - 1) in falls and (px, py) not in falls and ty < py:
                # (facing north already, "up" would push into the current and turn the player south)
                up = self.r.bus.u8(self.r.player_object() + 0x18) & 0xF == 2
                turn = "" if up else "tourne-toi vers le haut (press \"up\"), "
                return (f"({px},{py}) est au pied d'une cascade : pour la monter, {turn}press \"a\" pour Cascade, "
                        f"puis {self.r.yes_label()} ; puis goto {tx} {ty}")
            if not path:
                return f"no path (at {px},{py})"
            # walk straight runs; stop to re-plan when something blocks
            cx, cy, i = px, py, 0
            replan = False
            while i < len(path):
                dx, dy = path[i][0] - cx, path[i][1] - cy
                j = i
                if bikes["acro"] and abs(dx) + abs(dy) == 1 and acro_move((cx, cy), path[i], dx, dy) == "jump":
                    if not self.side_jump(dx, dy):
                        replan = True
                        break
                    cx, cy = path[i]
                    i += 1
                    continue
                if bikes["acro"] and abs(dx) + abs(dy) == 1 and acro_move((cx, cy), path[i], dx, dy) == "hop":
                    k = i
                    while k + 1 < len(path) and abs(path[k + 1][0] - path[k][0]) + abs(path[k + 1][1] - path[k][1]) == 1 \
                            and acro_move(path[k], path[k + 1], path[k + 1][0] - path[k][0],
                                          path[k + 1][1] - path[k][1]) == "hop":
                        k += 1
                    hopped = self.bunny_hop(path[i:k + 1])
                    # (a wild battle or a trainer after the last hop, as after a walk; or one that stopped the hops)
                    held = self.held_after_walk(f"walked {k - i + 1} steps") if hopped else ""
                    if not hopped:
                        self.tick(20)
                        held = ("battle started" if self.r.in_battle() else "interrupted by a dialogue"
                                if self.waiting_text() or self.script_running() else "")
                    if held and not held.startswith("walked"):
                        _, x, y = self.r.position()
                        return held + f" (at {x},{y})"
                    if not hopped:
                        replan = True
                        break
                    cx, cy = path[k]
                    i = k + 1
                    continue
                if bikes["mach"] and path[i] in slopes and dy == -1:
                    k = i
                    while k < len(path) - 1 and path[k] in slopes:
                        k += 1
                    self.mach_climb(path[k][1])
                    _, x, y = self.r.position()
                    if (x, y) != path[k]:
                        replan = True   # (the bike rolled on past it)
                        break
                    cx, cy = path[k]
                    i = k + 1
                    continue
                if abs(dx) + abs(dy) > 1:  # a ledge: one press jumps two tiles
                    n, dx, dy = 1, (dx > 0) - (dx < 0), (dy > 0) - (dy < 0)
                else:
                    while j + 1 < len(path) and (path[j + 1][0] - path[j][0], path[j + 1][1] - path[j][1]) == (dx, dy) \
                            and not (bikes["mach"] and path[j + 1] in slopes and dy == -1) \
                            and not (bikes["acro"] and acro_move(path[j], path[j + 1], dx, dy) in ("jump", "hop")):
                        j += 1
                    n = j - i + 1
                res = self.walk(dx * n, dy * n)
                if not res.startswith("walked"):
                    if res.startswith("blocked"):
                        replan = True
                        break
                    _, x, y = self.r.position()
                    return res + f" (at {x},{y})"
                cx, cy = path[j]
                i = j + 1
            if not replan and (gx, gy) != (tx, ty) and (cx, cy) == (gx, gy):
                return self.walk(tx - gx, ty - gy)
            if not replan and (cx, cy) != (gx, gy):
                if (cx, cy - 1) in falls and (cx, cy) not in falls and ty < cy:
                    # (facing north already, "up" would push into the current and turn the player south)
                    up = self.r.bus.u8(self.r.player_object() + 0x18) & 0xF == 2
                    turn = "" if up else "tourne-toi vers le haut (press \"up\"), "
                    return (f"closest reachable point ({cx},{cy}), au pied d'une cascade : pour la monter, {turn}"
                            f"press \"a\" pour Cascade, puis {self.r.yes_label()} ; puis goto {tx} {ty}")
                return f"closest reachable point ({cx},{cy}): target ({tx},{ty}) not reachable from here"
            if not replan and any((x, y) == (tx, ty) for x, y, _ in fm["warps"]):
                # a door opens (animation, fade) before the map changes: up to ~1 s
                for _ in range(15):
                    self.tick(4)
                    if self.r.position()[0] != key:
                        self.tick(60)
                        self.settle()
                        return "map changed (door/stairs)"
                # exit mats, stairs and arrow warps work by pushing a direction while on them: the way we
                # came first, then the others; a push that only moves us is undone
                for ddx, ddy in dict.fromkeys([(dx, dy), (0, -1), (1, 0), (-1, 0), (0, 1)]):
                    before = self.r.position()
                    self.walk(ddx, ddy)
                    after = self.r.position()
                    if after[0] != key:
                        return "map changed (door/stairs)"
                    if after != before:
                        self.walk(-ddx, -ddy)
        _, x, y = self.r.position()
        return "arrived" if (x, y) == (tx, ty) else f"stopped at {x},{y}"

    def goto_visible(self, tx, ty):
        """BFS over the visible 9x10 block grid to map coords (tx,ty), then walk the path.
        Games without a collision grid (Gen 2) just walk dx then dy."""
        for _attempt in range(4):
            grid = self.r.walk_grid()
            _, px, py = self.r.position()
            if (px, py) == (tx, ty):
                return "arrived"
            if grid is None:
                return self.walk(tx - px, ty - py)
            goal = (ty - py + 4, tx - px + 4)
            start = (4, 4)
            ok = ".@~" if self.gen == 3 and hasattr(self.r, "surfing") and self.r.surfing() else ".@"
            prev = {start: None}
            q = deque([start])
            best = start
            dist = lambda p: abs(p[0] - goal[0]) + abs(p[1] - goal[1])  # noqa: E731
            while q:
                cur = q.popleft()
                if dist(cur) < dist(best):
                    best = cur
                if cur == goal:
                    break
                for dr, dc in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    n = (cur[0] + dr, cur[1] + dc)
                    if n in prev:
                        continue
                    if 0 <= n[0] < 9 and 0 <= n[1] < 10:
                        if "~" in ok and grid[n[0]][n[1]] == "~" and grid[cur[0]][cur[1]] not in "~@":
                            continue  # (ashore Surf has ended)
                        if grid[n[0]][n[1]] in ok or n == goal:
                            prev[n] = cur
                            q.append(n)
            target = goal if goal in prev else best
            path = []
            while target != start:
                path.append(target)
                target = prev[target]
            path.reverse()
            if not path:
                return f"no path (at {px},{py})"
            r0, c0 = start
            for r, c in path:
                res = self.walk(c - c0, r - r0)
                if not res.startswith("walked"):
                    _, x, y = self.r.position()
                    return res + f" (at {x},{y})"
                r0, c0 = r, c
        _, x, y = self.r.position()
        return f"stopped at {x},{y}"

    def walk(self, dx, dy):
        """Walk until coordinates change by (dx,dy) or blocked/interrupted. Gen 3 runs (B held: running
        shoes once the player has them, no effect before). Ending on a door: its map is waited for."""
        res = self.walk_run(dx, dy)
        if self.gen in (2, 3):   # (Gen 2 has `stepping` too since its full map: a ledge hop ends cleanly)
            # the last step's end (a hop ashore lasts ~30 frames): a press sent during it is lost
            for _ in range(30):
                if not self.r.stepping():
                    break
                self.tick(2)
        if res.startswith("walked") and self.gen == 3:
            # a step onto a door ends before the door opens: the map changes a moment later (else the next
            # command found itself in another map)
            key, x, y = self.r.position()
            fm = self.full_map()
            if fm and any((wx, wy) == (x, y) for wx, wy, _ in fm["warps"]):
                for _ in range(20):
                    self.tick(4)
                    if self.r.position()[0] != key:
                        self.tick(60)
                        self.settle()
                        return res + " ; map changed (door)"
            return self.held_after_walk(res)
        return res

    def held_after_walk(self, res):
        """Gen 3, after a walk's last step: a wild battle, a trainer who saw the player or a scene starting there
        holds the player at the step's end (PlayerAvatar.tileTransitionState stays 2; nothing happening: 0 the next
        frame) or runs a script (a trainer's: Rubis, from the last step's start, its text ~100 frames later), and the
        battle shows ~100 frames later (Emerald, Task_BattleStart 5 frames after the step): waited for, so walk /
        goto say it instead of "walked" / "arrived" (the next command said "battle started after 0 steps")."""
        for _ in range(12):
            if not self.r.ready():
                return res
            if self.r.bus.u8(self.r.s("gPlayerAvatar") + 3) != 2 and not self.script_running():
                return res
            self.tick(1)
        done = res.split()[1]
        for _ in range(60):
            if self.r.in_battle():
                return f"battle started after {done} steps"
            if self.waiting_text() or self.r.menu():
                return f"interrupted by a dialogue after {done} steps"
            if self.r.bus.u8(self.r.s("gPlayerAvatar") + 3) != 2 and not self.script_running():
                return res   # (it was only a pause)
            self.tick(5)
        return res

    def side_jump(self, dx, dy):
        """Acro Bike: one tile sideways (onto an isolated rail): B and the direction pressed together (pret
        sAcroBikeTricksList: both new presses within 4 frames), the bike hops in ~17 frames and keeps its facing.
        True when the player moved."""
        d = {(1, 0): "right", (-1, 0): "left", (0, 1): "down", (0, -1): "up"}[(dx, dy)]
        before = self.r.position()
        self.emu.release("b")
        self.tick(2)
        self.emu.press("b")
        self.emu.press(d)
        try:
            self.tick(4)
            self.emu.release(d)
            for _ in range(40):
                self.tick(1)
                if self.r.position() != before and self.r.bus.u8(self.r.s("gPlayerAvatar") + 3) == 0:
                    break
        finally:
            self.emu.release(d)
            self.emu.release("b")
        self.tick(4)
        return self.r.position() != before

    def bunny_hop(self, tiles):
        """Acro Bike over a bumpy slope (Jagged Pass, behaviour 0xD1): only a bunny hop enters it (riding into it
        collides; on foot and on the Mach Bike too): B held ~50 frames stands the bike on its back wheel and hops in
        place (PlayerAvatar.acroBikeState +8 = 3, a hop every 16 frames), a direction held then hops a tile per hop, up
        or down the slope alike (the tile changes as the hop starts); B released on flat ground ends it (on the slope
        the bike keeps hopping). True when the player stands on the last of `tiles` (a path, one tile apart)."""
        av = self.r.s("gPlayerAvatar")
        d = None
        self.emu.press("b")
        try:
            for _ in range(90):
                self.tick(1)
                if self.r.bus.u8(av + 8) == 3:
                    break
            else:
                return False
            for t in tiles:
                _, x, y = self.r.position()
                nd = {(1, 0): "right", (-1, 0): "left", (0, 1): "down", (0, -1): "up"}.get((t[0] - x, t[1] - y))
                if nd is None:
                    return False
                if nd != d:
                    if d:
                        self.emu.release(d)
                    d = nd
                    self.emu.press(d)
                for _ in range(40):
                    self.tick(1)
                    if self.r.position()[1:] == tuple(t):
                        break
                else:
                    return False
        finally:   # (B released as the last hop starts: on flat ground it lands with the wheel down, no hop more)
            if d:
                self.emu.release(d)
            self.emu.release("b")
        for _ in range(30):   # (landed: wheel down; on the slope it hops on in place)
            self.tick(1)
            tts, state = self.r.bus.u8(av + 3), self.r.bus.u8(av + 8)
            if (tts, state) in ((0, 0), (2, 3)):
                break
        return self.r.position()[1:] == tuple(tiles[-1])

    def mach_climb(self, top):
        """Mach Bike up a muddy slope (pret ForcedMovement_MuddySlope slides the player south unless going north
        faster than PLAYER_SPEED_FAST; from the slope's foot it slid back): a tile back south for the run-up, then up
        held until the row `top` above the slope; the bike rolls on a tile or two after the release."""
        self.walk(0, 1)
        self.emu.press("up")
        try:
            for _ in range(150):
                self.tick(1)
                if self.r.position()[2] <= top:
                    break
        finally:
            self.emu.release("up")
        last, still = self.r.position(), 0
        for _ in range(60):   # (until the bike stands)
            self.tick(2)
            p = self.r.position()
            still = still + 1 if p == last and not self.r.stepping() else 0
            if still >= 6:
                break
            last = p

    def walk_run(self, dx, dy):
        # B (running shoes) only on foot: on the Acro Bike it stands the bike on its back wheel, under the
        # water the player did not move at all
        if self.gen != 3 or self.blind or not self.r.avatar_flags() & 1:
            return self.walk_steps(dx, dy)
        self.emu.press("b")
        try:
            return self.walk_steps(dx, dy)
        finally:
            self.emu.release("b")

    def step_press(self, d, before):
        """One step's press. Gen 3: held until the player's tile changes (it changes as the step starts), so a
        fast step (running, surfing, a bike) does not run into a second one (a 10-frame press did: one tile too
        far on the water); else 10 frames."""
        if self.gen != 3 or self.blind:
            self.press(d, hold=10, after=8)
            return
        # on a bike, a direction pressed before the last step ends adds speed (Mach Bike: 3 steps asked, 5
        # tiles gone): first the end of that step
        if self.r.on_bike():
            for _ in range(30):
                if not self.r.stepping():
                    break
                self.tick(1)
        self.emu.press(d)
        try:
            for _ in range(24):
                self.tick(1)
                if self.r.position() != before:
                    break
        finally:
            self.emu.release(d)
        self.tick(8)

    def walk_steps(self, dx, dy):
        steps = []
        if dx:
            steps += ["right" if dx > 0 else "left"] * abs(dx)
        if dy:
            steps += ["down" if dy > 0 else "up"] * abs(dy)
        done, start = 0, self.r.position()
        for k, d in enumerate(steps):
            # a waterfall's current took the player further down: the steps already gone are not pressed
            if self.gen == 3 and k >= abs(dx) and dy > 0 and self.r.position()[0] == start[0] \
                    and self.r.position()[2] - start[2] >= k - abs(dx) + 1:
                done += 1
                continue
            # a wild Pokémon or a trainer who saw the player: pressing on would move cursors in the battle
            # or answer the dialogue
            if self.r.in_battle():
                return f"battle started after {done} steps"
            if self.gen == 3 and self.waiting_text():
                return f"interrupted by a dialogue after {done} steps"
            before = self.r.position()
            self.step_press(d, before)
            for _ in range(10):  # wait for movement to settle
                if self.r.position() != before:
                    break
                self.tick(2)
            if self.gen == 3 and self.r.surfing():
                # on a waterfall the current pushes the player south tile after tile: until its foot
                for _ in range(200):
                    p = self.r.position()
                    if self.r.behaviour_at(p[1], p[2]) != 0x13 and not self.r.stepping():
                        break
                    self.tick(2)
            after = self.r.position()
            if after == before:
                # blocked; tried to turn+move once more
                self.step_press(d, before)
                after = self.r.position()
                if after == before:
                    # pushing against a door mat or a cave exit starts a warp: the fade takes a while
                    # before the map changes, so give it time before calling it a wall
                    for _ in range(20):
                        self.tick(4)
                        after = self.r.position()
                        if after[0] != before[0]:
                            break
                if after == before and self.r.in_battle():
                    return f"battle started after {done} steps"
                if after == before:
                    return f"blocked after {done}/{len(steps)} steps going {d}"
            done += 1
            if self.r.in_battle():  # (the map key reads differently during a battle)
                return f"battle started after {done} steps"
            if after[0] != before[0]:
                self.tick(90)
                self.settle()
                if self.gen == 3 and self.r.in_battle():
                    # (Emerald moves its save blocks as a battle starts: for a frame the position reads zeros)
                    return f"battle started after {done - (self.r.position()[1:] == before[1:])} steps"
                return f"map changed after {done} steps"
        return f"walked {done} steps"

    # Gen 3 (GBA): menus and text come from RAM (ram3), not from a tile buffer ----------------
    def fly_map3(self):
        """The Fly map when it is open and its cursor read (ram3's hoenn_map / frlg_map), else None."""
        r = self.r
        m = r.frlg_map() if r.lay.get("badge1") == 0x820 else r.hoenn_map()
        return m if m and m["fly"] and not m.get("moving") and not r.screen_black() else None

    def menu_wait3(self, test, frames=120):
        """Ticks until the reader's `menu:` line passes `test` (returned), else "" after `frames`."""
        for _ in range(frames // 3):
            m = self.r.menu() or ""
            if test(m):
                return m
            self.tick(3)
        m = self.r.menu() or ""
        return m if test(m) else ""

    def cursor_on3(self, prefix, want):
        """Moves a list's cursor (the reader's `prefix (... cursor i/n = ...`) to row `want` (1-based) with up / down,
        checking every press; the menu line at the end ("" when lost)."""
        m = ""
        for _ in range(12):
            m = self.r.menu() or ""
            at = re.search(r"cursor (\d+)/(\d+)", m) if m.startswith(prefix) else None
            if not at:
                return ""
            if int(at.group(1)) == want:
                return m
            self.press("down" if int(at.group(1)) < want else "up", hold=4, after=8)
        return ""

    def fly3(self, place):
        """`fly <place>` (Gen 3): flies to a place of the Fly map. From the field (or its START menu / the party screen):
        START, POKéMON, the first Pokémon that knows Fly, its FLY, then on the map the reader's presses (map_keys) take
        the cursor to the place's nearest cell, A, and the landing is awaited; from the Fly map already open: the cursor
        and A only. Nothing is pressed for a place unknown, ambiguous or not visited yet (the answer lists them) nor
        without a Pokémon that knows Fly; the game's own refusals (the badge, indoors / caves) are quoted from its message,
        then its menus are closed again."""
        r = self.r
        if r.in_battle():
            return "fly: pas en combat"
        if not r.ready():
            return "fly: pas de partie chargée"
        fly = r.local(r.moves[r.FLY_MOVE])
        found, places = r.fly_match(place) if place.strip() else ([], r.fly_places())
        if not places:
            return "fly: carte de Vol pas lue dans ce jeu : passe par le menu POKéMON avec press et regarde l'image"

        def names(ps):
            return ", ".join(p[1] for p in ps) or "aucune"
        todo = [p for p in places if not p[2]]
        listing = (f"destinations (déjà visitées) : {names([p for p in places if p[2]])}"
                   + (f" ; pas encore visitées (vol impossible) : {names(todo)}" if todo else ""))
        if not place.strip():
            return f"fly: {listing} ; ./g fly <lieu> (un bout du nom suffit)"
        if not found:
            elsewhere = r.fly_elsewhere(place)
            if elsewhere:   # (FRLG: Kanto and the Sevii maps; the Fly map shows the player's own only)
                return (f"fly: {elsewhere} n'est pas sur la carte de Vol d'ici (on ne vole que vers les lieux de la "
                        f"carte où tu es : {r.fly_region_name()}) ; {listing}")
            return f"fly: aucune destination de la carte de Vol ne s'appelle « {place} » ; {listing}"
        if len(found) > 1:
            return f"fly: « {place} » désigne plusieurs lieux : {names(found)} ; précise (un bout du nom suffit)"
        sec, name, visited, cells = found[0]
        if not visited:
            return f"fly: {name} pas encore visité : le jeu n'y vole pas ; {listing}"
        start = r.position()
        if not self.fly_map3():
            why = self.fly_open3(fly)
            if why:
                return why
        return self.fly_to3(sec, name, cells, start)

    def fly_open3(self, fly):
        """From the field: START, POKéMON, the Pokémon with Fly, FLY, until the Fly map is read; "" then, else why not
        (the game's refusal quoted, its menus closed again)."""
        r = self.r
        frlg = r.lay.get("badge1") == 0x820
        who = next((m for m in r.party() if any(mv["name"] == fly for mv in m["moves"])), None)
        if not who:
            return f"fly: aucun Pokémon de l'équipe ne connaît {fly} (la CS02 l'apprend)"
        field = r.s("CB2_OVERWORLD") & ~1
        menu = r.menu() or ""
        last, still = None, 0
        for _ in range(100) if not menu else ():   # (a step or a door just taken ends first: 64 frames without a move)
            here = (r.position(), r.screen_black() or r.stepping())
            still = still + 4 if here == last and not here[1] else 0
            if still >= 64:
                break
            last = here
            self.tick(4)
        if not menu and (r.callback2() != field or self.script_running() or self.waiting_text()):
            return "fly: un texte, une scène ou un autre écran est en cours : finis-le d'abord (./g text, ./g state)"
        if menu and not menu.startswith(("start_menu (", "party (cursor", "party_action (")):
            return f"fly: ferme d'abord ce menu ({menu.split(' (')[0]}) : press \"b\""
        # the game's own rules (party menu: the Fly badge, Overworld_MapTypeAllowsTeleportAndFly: town, city, route,
        # ocean route): Emerald / FRLG say so with texts found in the ROM, nothing is pressed; Ruby / Sapphire's texts
        # are quoted from the game itself (below)
        badge = 2 if frlg else 5
        said = r.fly_refusals()
        why, text = (("il te manque le badge n°%d (%s) pour voler hors combat" % (badge + 1, r.lay["badges"][badge]),
                      said.get("badge")) if not r.event_flag(r.lay["badge1"] + badge) else
                     ("on ne vole que dehors (ville, route, mer) : pas dans un bâtiment, une grotte ni sous l'eau ; "
                      "sors d'abord", said.get("here")) if r.bus.u8(r.s("gMapHeader") + 0x17) not in (1, 2, 3, 6) else
                     ("", ""))
        if why and text:
            return f"fly: impossible : {why} (le jeu dit « {text} ») ; rien n'a été pressé"

        def confirm(now, then, frames):
            """A on `now`'s menu until `then`'s shows up (a screen fading in ignores the first presses)."""
            for _ in range(3):
                self.press("a", hold=4, after=10)
                m = self.menu_wait3(lambda m: m.startswith(then), frames)
                if m or not (r.menu() or "").startswith(now):
                    return m
            return ""
        for _ in range(3) if not menu else ():   # (just after a landing / a warp, START waits a few frames)
            self.press("start", hold=4, after=10)
            menu = self.menu_wait3(lambda m: m.startswith("start_menu ("), 60)
            if menu or r.menu():
                break
        if not menu:
            return "fly: le menu START ne s'ouvre pas ici : regarde l'image"
        if menu.startswith("start_menu ("):
            labels = menu.split(" ; ", 1)[1].rstrip(")").split(" / ") if " ; " in menu else []
            k = next((i for i, t in enumerate(labels) if r.place_key(t) == "pokemon"), None)
            if k is None or not self.cursor_on3("start_menu (", k + 1):
                return "fly: POKéMON pas trouvé dans le menu START : regarde l'image"
            menu = confirm("start_menu (", "party (cursor", 150)
            self.tick(20)   # (the party screen slides in)
        if menu.startswith("party (cursor"):
            if not self.cursor_on3("party (cursor", who["slot"] + 1):
                return "fly: le curseur de l'équipe ne se place pas : regarde l'image"
            menu = confirm("party (cursor", "party_action (", 60)
        if not menu.startswith(f"party_action ({who['nick']} :"):
            return f"fly: le sous-menu de {who['nick']} ne s'ouvre pas : regarde l'image"
        labels = menu.split(" ; ", 1)[1].rstrip(")").split(" / ") if " ; " in menu else []
        k = next((i for i, t in enumerate(labels) if r.place_key(t) == r.place_key(fly)), None)
        if k is None or not self.cursor_on3("party_action (", k + 1):
            return f"fly: {fly} pas trouvé dans le sous-menu de {who['nick']} : regarde l'image"
        before = {t for _, _, t in r.texts()}   # (Ruby / Sapphire: the popup's labels stay a window's text)
        self.press("a", hold=4, after=6)
        said, wait = "", 0
        for _ in range(100):   # (the party fades out, then the map fades in; a refusal is a message over the party)
            if self.fly_map3():
                self.tick(30)   # (the map fades in)
                return ""
            if not said and r.callback2() != field:
                said = " ".join(t for _, _, t in r.texts() if t not in before)
            wait += bool(said)
            if wait > 15:   # (a new message for 60 frames and still no map: the game refused)
                break
            self.tick(4)
        if not said and not why:
            return "fly: la carte de Vol ne s'ouvre pas : regarde l'image"
        self.wait_printing()
        for _ in range(8):   # (the message, the party screen, the START menu: B until the field)
            self.press("b", hold=4, after=30)
            if r.callback2() == field and not r.menu() and not r.screen_black():
                break
        said = " ".join(said.split())
        return (f"fly: impossible : {why or 'refusé par le jeu'}" + (f" (le jeu dit « {said} »)" if said else "")
                + " ; menus refermés")

    def fly_to3(self, sec, name, cells, start):
        """On the Fly map: the cursor to the place's nearest cell (map_keys, checked after each try), A, the landing."""
        r = self.r
        m = None
        for _ in range(4):
            m = self.fly_map3()
            if not m:
                self.tick(20)
                continue
            x, y = m["x"], m["y"]
            if (x, y) in cells:
                break
            tx, ty = min(cells, key=lambda c: (abs(c[0] - x) + abs(c[1] - y), c))
            self.run_seq(r.map_keys(tx - x, ty - y))
            self.tick(12)
        m = self.fly_map3()
        if not m or (m["x"], m["y"]) not in cells:
            at = f" (il est en ({m['x']},{m['y']}))" if m else ""
            return f"fly: le curseur de la carte n'atteint pas {name}{at} : regarde l'image ; la carte reste ouverte"
        if m["mapsec"] != sec or m["type"] not in (2, 4):
            return (f"fly: sous le curseur ({m['x']},{m['y']}) : {m['name'] or '?'}, pas une destination : "
                    f"rien n'a été validé, la carte reste ouverte")
        for _ in range(3):   # (a map still fading in ignores A)
            self.press("a", hold=4, after=30)
            if not self.fly_map3():
                break
        field = r.s("CB2_OVERWORLD") & ~1
        phase, base = 0, set()   # (the map closes, the bird takes off from here on the field, the new map loads, the landing)
        for _ in range(1500):   # (the warp's own callback lasts a few frames only: read every 2)
            self.tick(2)
            cb = r.callback2()
            black = r.screen_black()
            if phase == 0 and cb == field and not black:   # (the field's own tasks before the take-off's)
                base = set(r.active_tasks())
            phase += (phase == 0 and cb == field and not black) or (phase == 1 and (cb != field or black))
            if (phase == 2 or r.position() != start) and cb == field and not black and r.ready():
                break
        else:
            return f"fly: A validé sur {name}, mais pas encore atterri : regarde l'image (./g state)"
        for _ in range(40):   # (the bird lands: its tasks end, the player gets back control; the name popup may stay)
            self.tick(5)
            if not {t for t in r.active_tasks() if "MAPNAMEPOPUP" not in t} - base:
                break
        here = r.position()
        moved = "" if here != start else " (là où tu étais déjà)"
        return f"fly: vol vers {name} : atterri à {r.map_name()} x={here[1]} y={here[2]}{moved}"

    def wait_printing(self, max_frames=400):
        """Until no text printer is still drawing characters (state 0 = handle char)."""
        for _ in range(max_frames // 4):
            if not self.r.text_printing():
                return
            self.tick(4)

    def script_running(self):
        try:  # Ruby / Sapphire: sScriptContext1Status
            sym = "sScriptContext1Status" if self.r.lay.get("static") else "sGlobalScriptContextStatus"
            v = self.r.bus.u8(self.r.s(sym))
        except (KeyError, ValueError):
            return False
        return v in (0, 1)  # running / waiting (2 = shut down)

    def waiting_text(self):
        """A printer waits for A (active, not drawing), or a script runs with a message on screen (the
        end of a message waits in the script). A script without message (clock, naming screen...) is
        left alone: A there would answer for the player."""
        if self.r.text_waiting():
            return True
        # Emerald's PokéNav calls (a trainer calls while the player walks): their printer is not kept, the
        # call's task waits for A after each part, then closes the box
        if self.gen == 3 and "EXECUTEMATCHCALL" in self.r.active_tasks():
            return True
        if self.gen == 3 and self.r.shop_message():   # (a Poké Mart's message on its goods screen: its task waits)
            return True
        on_field = self.r.callback2() == self.r.s("CB2_OVERWORLD") & ~1
        return on_field and self.script_running() and self.r.message_box_visible()

    def advance_text3(self, n):
        for i in range(n):
            self.wait_printing()
            self.tick(6)
            menu = self.r.menu()
            if menu:
                self.tick(6)   # (a yes / no ignores input its first 5 frames)
                menu = self.r.menu() or menu
                return f"menu/choice visible ({menu}) after {i} presses"
            if self.r.in_battle() and not self.waiting_text():
                # between battle messages the action menu shows up a few frames after the text: an A
                # pressed then would pick FIGHT for the player
                for _ in range(30):
                    self.tick(4)
                    if self.waiting_text() or self.r.menu():
                        break
                menu = self.r.menu()
                if menu:
                    return f"menu/choice visible ({menu}) after {i} presses"
            if not self.waiting_text() and not self.r.in_battle():
                # a transition between two messages, or a cutscene (someone walks up): while a script runs,
                # wait up to 6 s for the next message or menu
                for _ in range(36):
                    self.tick(10)
                    if self.waiting_text() or self.r.menu() or not (self.script_running() or _ < 9):
                        break
                # Waterfall: the script has ended, the climb goes on (~40 frames a tile)
                for _ in range(300):
                    if not (self.gen == 3 and "USEWATERFALL" in " ".join(self.r.active_tasks())):
                        break
                    self.tick(4)
                self.wait_printing()
                menu = self.r.menu()
                if menu:
                    self.tick(6)   # (a yes / no ignores input its first 5 frames)
                    menu = self.r.menu() or menu
                    return f"menu/choice visible ({menu}) after {i} presses"
                if not self.waiting_text():
                    return f"no text after {i} presses"
            self.note_text()
            self.press("a", hold=4, after=10)
        self.wait_printing()
        return f"pressed A {n} times"

    def battle_wait(self, max_frames=2400, key="a"):
        """After an action: let the turn play out (A on messages) until the next decision or the end.
        key="b" after a ball: B reads the messages too, closes the Pokédex page and answers NO to "give a
        nickname?" (a battle yes/no that is no menu task)."""
        for f in range(max_frames // 10):
            self.tick(10)
            if not self.r.in_battle():
                outcome = {1: "won", 2: "LOST: whited out, back at the last Pokémon Center / home", 3: "draw",
                           4: "fled", 7: "caught"}.get(self.r.bus.u8(self.r.s("gBattleOutcome")), "")
                self.tick(60)
                return "battle ended" + (f" ({outcome})" if outcome else "")
            menu = self.r.menu()
            if menu:
                return f"menu/choice visible ({menu})"
            if f % 3 == 2 and self.waiting_text():
                self.press(key, hold=4, after=6)
            elif f % 15 == 14:  # boxes that are not text printers (level-up stats) also wait for A
                self.press(key, hold=4, after=6)
        return "still busy"

    def cursor_to(self, cursor_addr, want):
        """2x2 battle menus: 0 top-left, 1 top-right, 2 bottom-left, 3 bottom-right."""
        for _ in range(4):
            cur = self.r.bus.u8(cursor_addr)
            if cur == want:
                return True
            if (cur & 1) != (want & 1):
                self.press("right" if want & 1 else "left", hold=4, after=8)
            elif (cur & 2) != (want & 2):
                self.press("down" if want & 2 else "up", hold=4, after=8)
        return self.r.bus.u8(cursor_addr) == want

    def safari_menu3(self):
        """Gen 3, a Safari Zone battle (gBattleTypeFlags 0x80): True while its own command menu waits (BALL,
        POKéBLOCK / BAIT, GO NEAR / ROCK, RUN), False while it plays; None outside one. Ruby / Sapphire's safari
        input handler (bx_battle_menu_t6_2) is not one `menu` names: told by its name."""
        if not self.r.in_battle() or not self.r.bus.u32(self.r.s("gBattleTypeFlags")) & 0x80:
            return None
        return self.r.menu() == "battle_action" or "T6_2" in (self.r.battle_controller() or "")

    def safari_wait(self, key="a"):
        """A Safari Zone battle: the turn plays (key on its texts) until the menu is back ("menu") or the battle ends
        (its outcome, French)."""
        for f in range(240):
            self.tick(10)
            if not self.r.in_battle():
                out = self.r.bus.u8(self.r.s("gBattleOutcome"))
                self.tick(60)
                return {7: "capturé", 6: "le Pokémon s'est enfui", 8: "plus de Safari Balls", 4: "fuite"}.get(out, "fini")
            if self.safari_menu3():
                return "menu"
            if f % 3 == 2 and self.waiting_text() or f % 15 == 14:
                self.press(key, hold=4, after=6)
        return "busy"

    def safari3(self, ball=""):
        """`catch` in a Safari Zone battle: BALL, the menu's first command, throws a Safari Ball (no bag there)."""
        r = self.r
        if ball and balls.norm(ball) not in "safari":
            return "catch: Zone Safari : seules ses Safari Balls se lancent ici (`catch`) ; rien n'a été lancé"
        if not self.safari_menu3() and self.safari_wait() != "menu":
            return "catch: le combat du Safari n'attend pas de commande : regarde l'image"
        left = r.bus.u8(r.s("gNumSafariBalls"))
        if not left:
            return "catch: plus de Safari Balls ; rien n'a été lancé"
        st = r.read_state()
        self.mark_owned(st)
        got = balls.info(self, st)
        row = got["rows"][0] if got and got["rows"] else None
        if not self.cursor_to(r.s("gActionSelectionCursor"), 0) or not self.safari_menu3():
            return "catch: le curseur n'est pas sur BALL : rien n'a été lancé, regarde l'image"
        self.press("a", hold=4, after=30)
        end = self.safari_wait("b")
        head = (f"catch: {row['name']} lancée ({balls.label(row)})" if row else "catch: Safari Ball lancée") + \
            f", il en reste {r.bus.u8(r.s('gNumSafariBalls')) if end == 'menu' else left - 1}"
        if end == "menu":
            return head + ", raté : le combat continue"
        if end == "capturé":
            return head + ", capturé : battle ended (caught)"
        return head + (f", raté : {end}, combat fini" if end != "busy" else " : le combat joue encore, regarde l'image")

    def fight3(self, slot):
        if self.safari_menu3() is not None:   # (its first command is BALL: no move here)
            return ("fight: Zone Safari : pas d'attaque ici ; `catch` lance une Safari Ball, `run` fuit, les autres "
                    "commandes (POKéBLOC / APPÂT, APPROCHER / CAILLOU) à la main avec press ; rien n'a été fait")
        if self.r.menu() == "battle_move":  # already in the move list (an extra A): back to the actions
            self.press("b", hold=4, after=20)
        if self.r.menu() != "battle_action":
            self.battle_wait(1800)
            if self.r.menu() != "battle_action":
                return "not at battle menu"
        if not self.cursor_to(self.r.s("gActionSelectionCursor"), 0):
            return "could not select FIGHT"
        action_ctl = self.r.bus.u32(self.r.s("gBattlerControllerFuncs")) & ~1
        self.press("a", hold=4, after=20)
        for _ in range(30):
            if self.r.menu() == "battle_move":
                break
            self.tick(4)
        else:
            # move input handler without a known address (other language/controller): it is the one that
            # replaced the action handler and stays put while the move list waits
            ctl = self.r.bus.u32(self.r.s("gBattlerControllerFuncs")) & ~1
            self.tick(20)
            if (ctl == action_ctl or ctl in self.r.funcs  # a known function is not an unknown move handler
                    or ctl != self.r.bus.u32(self.r.s("gBattlerControllerFuncs")) & ~1):
                return "move menu did not open"
            self.r.funcs[ctl] = "LEARNED_HANDLEINPUTCHOOSEMOVE"
        moves = [self.r.bus.u16(self.r.s("gBattleMons") + 0xC + 2 * k) for k in range(4)]
        if slot < 1 or slot > 4 or not moves[slot - 1]:
            self.press("b")
            return f"slot {slot} empty"
        if not self.cursor_to(self.r.s("gMoveSelectionCursor"), slot - 1):
            self.press("b")
            return f"could not select move {slot}"
        self.press("a", hold=4, after=10)
        return self.battle_wait()

    def run3(self):
        if self.safari_menu3() is not None:   # (RUN is the menu's 4th command there too)
            if not self.safari_menu3() and self.safari_wait() != "menu":
                return "not at battle menu"
            if not self.cursor_to(self.r.s("gActionSelectionCursor"), 3):
                return "could not select RUN"
            self.press("a", hold=4, after=10)
            return self.battle_wait()
        if self.r.menu() == "battle_move":
            self.press("b", hold=4, after=20)
        if self.r.menu() != "battle_action":
            self.battle_wait(1800)
            if self.r.menu() != "battle_action":
                return "not at battle menu"
        if not self.cursor_to(self.r.s("gActionSelectionCursor"), 3):
            return "could not select RUN"
        self.press("a", hold=4, after=10)
        return self.battle_wait()

    def catch3(self, ball=""):
        """Throw a ball: the one named (`ball`: English or French, a part of its name), else the best value against
        this Pokémon (balls.choose; the first of the pocket when nothing is known). BAG in the action menu, pocket
        by left/right (Emerald gBagPosition.pocket u8 +5 = 1; FRLG gBagMenuState.pocket u16 +6 = 2; Ruby / Sapphire
        sCurrentBagPocket = 1), top of the list, down to the ball's row (the reader's `menu` tells the cursor), A,
        then A on USE. The Safari Zone: its own menu (safari3)."""
        if self.safari_menu3() is not None:
            return self.safari3(ball)
        if self.r.menu() == "battle_move":
            self.press("b", hold=4, after=20)
        if self.r.menu() != "battle_action":
            self.battle_wait(1800)
            if self.r.menu() != "battle_action":
                return "not at battle menu"
        st = self.r.read_state()
        if not any("BALL" in name.upper() for name, _ in st["bag"]):
            return "no Poké Ball in the bag"
        if st.get("battle") == 2:
            return "catch: c'est le Pokémon d'un dresseur : il ne se capture pas, combats (./g fight 1..4)"
        self.mark_owned(st)
        row, got, why = balls.choose(self, st, ball)
        if why:
            return why
        order = [i for i, _, _ in got["facts"]["balls"]] if got else []
        game3 = games.GAMES[self.name]["game3"]
        pocket_at, want = {"frlg": (self.r.s("gBagMenuState") + 6, 2) if game3 == "frlg" else None,
                           "rs": (self.r.s("sCurrentBagPocket"), 1) if game3 == "rs" else None,
                           }.get(game3) or (self.r.s("gBagPosition") + 5, 1)
        if not self.cursor_to(self.r.s("gActionSelectionCursor"), 1):
            return "could not select BAG"
        self.press("a", hold=4, after=150)  # fade into the bag
        for _ in range(5):
            if self.r.bus.u8(pocket_at) == want:
                break
            self.press("right" if self.r.bus.u8(pocket_at) < want else "left", hold=4, after=30)
        else:
            self.press("b", hold=4, after=150)
            return "could not reach the Poké Balls pocket"
        for _ in range(8 + len(order)):
            self.press("up", hold=4, after=6)
        if row:
            here = None
            for _ in range(3 * len(order)):   # (the list scrolls: one row a press)
                at = re.search(r"cursor (\d+)/\d+ = (.*?) x\d+ ;", self.r.menu() or "")
                here = at and at.group(2)
                if not at or here == row["name"]:
                    break
                self.press("down" if int(at.group(1)) - 1 < order.index(row["id"]) else "up", hold=4, after=10)
            if here is None:   # (the list is not read: by count from the top)
                if 1 in order and row["id"] != 1:   # (a Master Ball in the pocket: no blind count)
                    self.press("b", hold=4, after=150)
                    return ("catch: la liste du sac n'est pas lue et il contient une Master Ball : rien n'a été lancé, "
                            "passe par le SAC à la main (press) en regardant l'image")
                for _ in range(order.index(row["id"])):
                    self.press("down", hold=4, after=10)
            elif here != row["name"]:
                self.press("b", hold=4, after=150)
                return f"catch: {row['name']} pas trouvée dans la poche du sac (curseur sur {here}) : regarde l'image"
        self.press("a", hold=4, after=30)  # the ball -> USE / CANCEL
        self.press("a", hold=4, after=30)  # USE
        result = self.battle_wait(key="b")
        if not row:
            return result
        return (f"catch: {row['name']} lancée ({balls.label(row)})"
                + (", capturé : " + result if result.startswith("battle ended (caught)") else
                   ", raté : le combat continue" if "battle_action" in result else " : " + result))

    def picture(self):
        """The screen as the agent gets it: 480 px wide (whole pixels: x2 GBA, x3 Game Boy), sharp, in the game's own
        colours (no display filter: grids and smoothing only blur what it reads), as lossless WebP bytes (a third of the PNG's size; a lossy one is ten times bigger and blurs the
        pixel art's edges)."""
        rgb = self.rgb("gbc")  # whatever palette the viewer chose: sprites in their own colours stand out
        k = 2 if self.nds or self.blind else 480 // rgb.shape[1]  # (a DS: 512x768, the top screen then the touch screen)
        img = Image.fromarray(rgb).resize((rgb.shape[1] * k, rgb.shape[0] * k), Image.NEAREST)
        buf = io.BytesIO()
        img.save(buf, "WEBP", lossless=True, quality=80, method=4)
        return buf.getvalue()

    def shot(self):
        """Screenshot for the agent: agent/<game>/shots/screenshot-YYYYMMDD-HHMMSS.webp (the agent may only Read
        inside its own folder; the last SHOTS_KEPT are kept). The recording only notes its name and frame."""
        data = self.picture()
        self.last_shot = data
        name = time.strftime("screenshot-%Y%m%d-%H%M%S.webp")
        folder = ROOT / "agent" / self.name / "shots"
        if not folder.parent.is_dir():
            return ""
        folder.mkdir(exist_ok=True)
        (folder / name).write_bytes(data)
        old = sorted(folder.glob("screenshot-*.webp"))[:-SHOTS_KEPT]
        for p in old:
            try:
                p.unlink()
            except OSError:
                pass
        if self.journal:
            self.journal.event("P", name)
        return f"shots/{name}"

    def dash_op(self, cmd):
        """Ops of the dashboard, answered at once, even while a command runs (see serve_peeks)."""
        op = cmd.get("op")
        if op == "palette" and cmd.get("name") in PALETTES:  # colouring of DMG games
            self.palette = cmd["name"]
            PALETTE_FILE.write_text(self.palette)
        elif op == "sound":  # volume 0..100 (0 = off, the default); "on" = old on/off form
            if "volume" in cmd:
                self.sound.set_volume(cmd["volume"], self.emu.sample_rate)
            else:
                self.sound.set_volume(100 if cmd.get("on") else 0, self.emu.sample_rate)
        elif op == "pad":  # the owner's controller: held buttons, or release = give the game back
            if cmd.get("release"):
                self.pad_lock = False
                self.pad.append(set())
                if hasattr(self.emu, "touch"):
                    self.emu.untouch()
            else:
                held = {b for b in cmd.get("held", []) if b in self.emu.buttons}
                self.pad.append(held)
                if held:  # a button pressed: the owner plays (letting go of every button keeps it so)
                    self.pad_lock = True
                    if self.busy:
                        self.abort = "INTERRUPTED: the owner took the controller"
            return {"ok": True, "lock": self.pad_lock}
        elif op == "note":  # the window's feed (thoughts, messages, orders...): into the recording
            if self.journal and not self.rp:
                self.journal.note(cmd.get("n"))
            return {"ok": True, "recording": bool(self.journal)}
        elif op == "replay":  # pause / speed of a replay
            if self.rp:
                self.rp.control(cmd)
            return {"ok": True, "replay": self.rp.status() if self.rp else None}
        elif op == "stylus":  # the owner's mouse on the bottom screen (takes the game like the controller; the
            # agent's own stylus commands are `touch`, `drag`, `stroke`)
            if hasattr(self.emu, "touch") and not self.rp:
                if cmd.get("down"):
                    self.emu.touch(cmd.get("x", 0), cmd.get("y", 0))
                    self.pad_lock = True
                    if self.busy:
                        self.abort = "INTERRUPTED: the owner took the stylus"
                else:
                    self.emu.untouch()
            return {"ok": True, "lock": self.pad_lock}
        elif op == "abort":  # an immediate order from the owner: the running command stops now
            if self.busy:
                self.abort = "INTERRUPTED: the owner sent a new order"
            return {"ok": True, "busy": self.busy}
        elif op == "speed" and "n" in cmd:  # speed of commands: 1 = real speed (default) .. 5 (F9 menu)
            self.speed = max(0, int(cmd["n"]))
            if self.busy:  # takes effect now, even in the middle of a command
                self.pace = self.speed
                self.next_t = time.perf_counter()
        out = self.peek(cmd.get("map"))
        if op == "sound":
            out["sound_error"] = self.sound.error
        if self.rp and op == "peek":
            out["replay"]["notes"] = self.rp.notes_since(int(cmd.get("since", 0)))
        return out

    def handle(self, cmd):
        op = cmd.get("op")
        msg = ""
        if cmd.get("owner"):  # the dashboard adopts this server (see serve: --owner)
            self.owner = int(cmd["owner"])
        if op in DASH_OPS:  # no autosave, no log, no screenshot
            return self.dash_op(cmd), False
        if op == "quit":
            self.autosave_now()
            return {"msg": "bye"}, True
        if self.rp:
            return {"error": "REPLAY: a recording is being played, the game takes no command"}, False
        if self.pad_lock:
            return {"error": "PAUSED: the owner is playing with the controller. Stop here and end the step "
                             "with a one-sentence summary."}, False
        self.pace = self.speed
        self.busy = True
        if self.journal:
            self.journal.event("C", json.dumps(cmd, ensure_ascii=False, separators=(",", ":")))
        try:
            unowned = self.unowned_guard(cmd) if op in ("fight", "run") else None
            if unowned:
                msg = unowned
            elif self.ops and op in ("walk", "goto", "map", "text", "fight", "run", "catch"):
                msg = self.ops.run(self, op, cmd)
            elif op == "use":   # (Mystery Dungeon: an item of the bag)
                msg = (self.ops.run(self, op, cmd) if self.ops is ram_pmd else
                       "use: seulement dans Donjon Mystère ; ici, le SAC par le menu du jeu")
            elif op == "type":   # (Mystery Dungeon Sky: a name typed on the game's name keyboard)
                msg = (self.ops.run(self, op, cmd) if self.ops is ram_pmd else
                       "type: seulement dans Donjon Mystère Explorateurs du Ciel ; ici, le nom se tape avec press")
            elif self.blind and op in ("walk", "goto", "map", "text", "fight", "run", "catch"):
                msg = (f"{op}: pas encore disponible dans ce jeu (carte et texte pas lus en mémoire) : utilise press"
                       + (", touch, drag, stroke" if self.nds else "") + " et lis l'image")
            elif op in ("touch", "drag", "stroke") and not hasattr(self.emu, "touch"):
                msg = f"{op}: cette console n'a pas d'écran tactile"
            elif op == "touch":
                self.touch(int(cmd["x"]), int(cmd["y"]), hold=int(cmd.get("n") or 6))
            elif op == "drag":
                self.stroke([(int(cmd["x"]), int(cmd["y"])), (int(cmd["x2"]), int(cmd["y2"]))], frames=int(cmd.get("n") or 12))
            elif op == "stroke":
                pts = [tuple(int(v) for v in p.split(",")) for p in str(cmd["points"]).split()]
                if len(pts) < 2 or any(len(p) != 2 for p in pts):
                    raise ValueError('stroke: at least two points "x,y x,y"')
                self.stroke(pts, frames=int(cmd.get("n") or 4))
            elif op == "press":
                self.run_seq(cmd["seq"])
            elif op == "walk":
                msg = self.walk(int(cmd.get("dx", 0)), int(cmd.get("dy", 0)))
            elif op == "fight":
                msg = self.fight(int(cmd.get("n", 1)))
            elif op == "run":
                msg = self.run_away()
            elif op == "catch":
                msg = (self.catch3(str(cmd.get("ball") or "")) if self.gen == 3 else
                       "catch: GBA only, use press (ITEM/PACK menu) here")
            elif op == "fly":   # (Gen 3: fly to a town of the Fly map by its name)
                msg = (self.fly3(str(cmd.get("place") or "")) if self.gen == 3 and not self.blind and not self.ops else
                       "fly: seulement en 3e génération (GBA) ; ici, Vol par le menu POKéMON avec press")
            elif op == "blend":   # (Gen 3: the Berry Blender played frame by frame, from the berry pouch)
                msg = blender.command(self, cmd)
            elif op == "voltorbe":   # (HG/SS: Voltorb Flip played by the engine, the board read in RAM: voltorb.py)
                import voltorb   # (its own module: the mini-game's code stays out of this file)
                msg = voltorb.command(self, cmd)
            elif op == "concours":   # (Gen 3 Hoenn: a Pokémon Contest's appeals played by the engine: contest.py)
                import contest   # (its own module: the mini-game's code stays out of this file)
                msg = contest.command(self, cmd)
            elif op == "fouille":   # (Gen 4: the Underground's wall dug by the engine, tap by tap: dig.py)
                import dig   # (its own module: the mini-game's code stays out of this file)
                msg = dig.command(self, cmd)
            elif op == "box":   # (the PC's boxes as text, or the storage screen's cursor moved to a place)
                msg = boxes.command(self, cmd)
            elif op == "dex":   # (the Pokédex as text: seen but not caught, never seen; no scrolling of the game's list)
                msg = pokedex.text(self, str(cmd.get("arg") or ""))
            elif op == "event":   # (an event legendary unlocked as an Action Replay code does)
                msg = self.event(str(cmd.get("name") or ""))
            elif op == "poffin":   # (Gen 4: the Poffin House's cooking, stirred by the engine: poffin.py)
                import poffin   # (its own module: the mini-game's code stays out of this file)
                msg = poffin.command(self, cmd)
            elif op == "goto":
                msg = self.goto(int(cmd["dx"]), int(cmd["dy"]))
            elif op == "map":
                msg = self.map_view()
            elif op == "text":
                msg = self.advance_text(int(cmd.get("n", 20)))
            elif op == "tick":
                self.tick(int(cmd.get("n", 60)))
            elif op == "save":
                msg = self.save_named(cmd["name"])
            elif op == "load":
                self.load(self.states / f"{cmd['name']}.state")
                self.state_used(cmd["name"])
                msg = f"loaded {cmd['name']}"
            elif op == "state":
                # (the agent reads every message: slow text only costs time; set as the options menu would, once a
                # game is loaded, and said the one time it changes)
                was = getattr(self.r, "fast_text", lambda: None)()
                if was:
                    msg = f"vitesse du texte réglée sur RAPIDE (elle était {was}) : inutile d'ouvrir les options pour ça"
            else:
                raise ValueError(f"unknown op {op!r}")
        except Interrupted as why:  # the owner took over: let go of the command's buttons, keep the controller's
            for b in self.emu.buttons:
                if b not in self.pad_held:
                    self.emu.release(b)
            msg = str(why)
        finally:
            self.busy = False
            self.pace = 1
            self.next_t = time.perf_counter()
        if self.journal:
            self.journal.event("R", json.dumps(msg, ensure_ascii=False))
        if hasattr(self.r, "look_texts") and op != "text":
            self.r.look_texts()  # what the game said during this command (shown under `screen:`)
        out = self.r.read_state()
        self.mark_owned(out)
        self.mark_balls(out)
        games.hide_foes(out)  # the agent: only what the battle screen shows
        out["msg"] = msg
        out["screenshot"] = self.shot()
        self.autosave_now()
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%H:%M:%S')} [{self.name}] {json.dumps(cmd)} {msg}\n")
        return out, False


class Replay:
    """A recording played again (states/<game>/replay/, see journal.py): the emulator runs a copy of the ROM with
    the battery the recording started with, loads the states the game loaded and gets the buttons on their frames.
    The window's notes come back at their frames, for its feed."""

    def __init__(self, game):
        self.g = game
        self.dir = journal.folder(game.states)
        self.meta = journal.meta(game.states) or {}
        self.logs = journal.session_logs(self.dir)
        self.si = -1                # session being played
        self.events, self.ei = [], 0
        self.frame = 0              # frame in the session
        self.done = 0               # frames of the sessions already played
        self.total = max(int(self.meta.get("frames", 0)), 1)
        self.t0 = 0                 # epoch ms of the session's start
        self.paused, self.ended = False, not self.logs
        self.speed = 1
        self.notes = []             # (number, epoch ms, note)
        self.shot = None

    def rom(self):
        """A copy of the ROM in runtime/replay/ (a hard link when possible), with the recording's first battery
        beside it under the name each emulator reads: the real battery save is never read nor written."""
        src = games.rom_path(self.g.name)
        d = games.RUNTIME / "replay"
        shutil.rmtree(d, ignore_errors=True)
        d.mkdir(parents=True, exist_ok=True)
        dst = d / src.name
        try:
            os.link(src, dst)
        except OSError:
            shutil.copyfile(src, dst)
        boot = self.dir / "boot.sav"
        if boot.exists():
            sav = games.GAMES[self.g.name]["platform"] in ("gba", "nds")   # (GB: <rom>.ram)
            shutil.copyfile(boot, dst.with_suffix(".sav") if sav else Path(str(dst) + ".ram"))
        return dst

    def start_epoch(self):
        """The hour (epoch) the first session started at: the console of a replay boots at that hour."""
        for _, path in self.logs[:1]:
            for _, _, code, payload in journal.read_log(path):
                if code == "S":
                    return int(payload or 0) / 1000 or None
        return None

    def next_session(self):
        self.done += self.frame
        self.frame = 0
        self.si += 1
        if self.si >= len(self.logs):
            self.ended = True
            self.note({"k": "l", "m": "★", "c": "user", "t": "Fin de l'enregistrement"}, int(time.time() * 1000))
            return
        self.events, self.ei = journal.read_log(self.logs[self.si][1]), 0

    def step(self):
        """One frame of the recording (or a still picture while paused / at the end)."""
        g = self.g
        if self.paused or self.ended:
            g.publish()
            time.sleep(1 / 60)
            return
        if self.si < 0:
            self.next_session()
            return
        while self.ei < len(self.events) and self.events[self.ei][0] <= self.frame:
            _, ms, code, payload = self.events[self.ei]
            self.ei += 1
            if code == "S":
                self.t0 = int(payload or 0)
                if hasattr(g.emu, "clock") and self.t0:  # the console's clock: this session's own hour
                    g.emu.clock.base, g.emu.clock.frames = self.t0 / 1000, 0
            elif code == "D":
                g.emu.press(payload)
            elif code == "U":
                g.emu.release(payload)
            elif code == "T" and hasattr(g.emu, "touch"):
                x, _, y = payload.partition(",")
                g.emu.touch(int(x), int(y))
            elif code == "t" and hasattr(g.emu, "untouch"):
                g.emu.untouch()
            elif code == "K" and payload:
                g.emu.load_bytes(journal.state_bytes(self.dir, payload))
            elif code == "P":
                self.shot = g.picture()
            elif code == "N":
                try:
                    self.note(json.loads(payload), self.t0 + ms)
                except ValueError:
                    pass
        if self.ei >= len(self.events):
            # the session's last event (its autosave): the next session starts from that very state
            self.next_session()
            return
        g.pace = self.speed
        g.step()
        self.frame += 1

    def note(self, n, t):
        if isinstance(n, dict) and n.get("k") == "img":  # the picture Claude read: the last screenshot's frame
            if not self.shot:
                return
            n = {"k": "img", "webp": base64.b64encode(self.shot).decode()}
        self.notes.append((len(self.notes) + 1, t, n))

    def notes_since(self, seq):
        return [list(x) for x in self.notes[seq:seq + 300]]

    def control(self, cmd):
        if "pause" in cmd:
            self.paused = bool(cmd["pause"])
        if "speed" in cmd and int(cmd["speed"]) in REPLAY_SPEEDS:
            self.speed = int(cmd["speed"])
        self.g.next_t = time.perf_counter()

    def status(self):
        return {"frame": self.done + self.frame, "total": self.total, "session": self.si + 1,
                "sessions": len(self.logs), "paused": self.paused, "ended": self.ended, "speed": self.speed,
                "created": self.meta.get("created", ""), "last": len(self.notes)}



def read_line(conn):
    data = b""
    while not data.endswith(b"\n"):
        chunk = conn.recv(65536)
        if not chunk:
            break
        data += chunk
    return data


def single_instance():
    """Hold an exclusive lock on runtime/server.lock for the life of the process; exit if another server has it."""
    import msvcrt
    f = open(games.RUNTIME / "server.lock", "a+")
    f.seek(0)
    for left in range(9, -1, -1):  # a client checking the lock (games.server_alive) holds it for an instant
        try:
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            break
        except OSError:
            if not left:
                sys.exit("another server is already running")
            time.sleep(0.1)
    return f


def process_alive(pid):
    """Windows: is this process still running? (OpenProcess + GetExitCodeProcess == STILL_ACTIVE)"""
    import ctypes
    k32 = ctypes.windll.kernel32
    h = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return False
    code = ctypes.c_ulong()
    ok = k32.GetExitCodeProcess(h, ctypes.byref(code))
    k32.CloseHandle(h)
    return bool(ok) and code.value == 259


def serve():
    headless = "--window" not in sys.argv  # the dashboard shows the screen; --window for a PyBoy window
    name = sys.argv[sys.argv.index("--game") + 1] if "--game" in sys.argv else games.current()
    replay = "--replay" in sys.argv  # play this game's recording again instead of the game itself
    if replay:
        name = sys.argv[sys.argv.index("--replay") + 1]
    lock = single_instance()  # noqa: F841  (kept open = locked)
    # bind before opening the emulator: a second server must die without a window.
    # SO_EXCLUSIVEADDRUSE (not SO_REUSEADDR, which on Windows lets two servers share the port)
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    port_file = games.RUNTIME / "server.port"
    port_file.unlink(missing_ok=True)  # (a previous server's)
    try:
        srv.bind((HOST, PORT))
    except OSError:  # another program holds the usual port: any free one (the clients read server.port)
        srv.bind((HOST, 0))
    port = srv.getsockname()[1]
    srv.listen(16)  # agent commands + dashboard polling can queue up behind a long command
    port_file.write_text(str(port), encoding="ascii")
    srv.setblocking(False)
    game = Game(name, headless=headless, replay=replay)
    game.srv = srv
    # --owner PID (the dashboard): when it is gone, save and stop, so closing the dashboard closes
    # everything. A server started by a plain ./g has no owner until a dashboard's peek adopts it.
    game.owner = int(sys.argv[sys.argv.index("--owner") + 1]) if "--owner" in sys.argv else None
    last_check = time.time()
    print(f"{name} listening on {HOST}:{port}", flush=True)
    running = True
    while running:
        r, _, _ = select.select([srv], [], [], 0)
        if r:
            conn, _ = srv.accept()
            conn.setblocking(True)
            with conn:
                try:
                    out, stop = game.handle(json.loads(read_line(conn)))
                    running = not stop
                except Exception as e:  # report errors to client, keep serving
                    out = {"error": repr(e)}
                conn.sendall((json.dumps(out) + "\n").encode())
        else:
            if game.owner and time.time() - last_check > 2:
                last_check = time.time()
                if not process_alive(game.owner):
                    game.autosave_now()
                    break
            if game.rp:
                game.rp.step()
                continue
            # idle: the game keeps running at normal speed; a PyBoy window returns False when closed
            alive = game.step()
            if not alive:
                game.autosave_now()
                running = False
    port_file.unlink(missing_ok=True)
    game.sound.close()
    if game.journal:
        game.journal.close()
    game.emu.stop(save=not replay)


if __name__ == "__main__":
    serve()
