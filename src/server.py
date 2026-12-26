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
import importlib
import io
import json
import mmap
import select
import socket
import sys
import time
from collections import deque

import numpy as np
from PIL import Image
import audio
import blender
import boxes
import emu
import fiche
import games
import ground_items
import icons
import ds_photo
import journal
from replay import Replay
import ram
import ram3
import play4
import pokedex
import ram4
import ram5
import ram_pmd
import surprise
from opreg import CMD, DASH, GAME
from game_battle import BattleMixin
from game_fly import FlyMixin
from game_map import MapMixin
from game_peek import PeekMixin
from game_states import StatesMixin, to_recycle_bin  # noqa: F401  (server.to_recycle_bin)
from game_text import TextMixin

ROOT = games.ROOT
SHOTS = games.RUNTIME
LOG = games.RUNTIME / "log.txt"
PALETTE_FILE = games.RUNTIME / "palette.txt"
HOST, PORT = games.HOST, games.PORT
FRAME_TAG, FRAME_HEADER, FRAME_SIZE = games.FRAME_TAG, games.FRAME_HEADER, games.FRAME_SIZE
PUBLISH_EVERY = 1                    # frames: every picture (59.7 images/s at normal speed)
PALETTES = tuple(games.DMG_PALETTES)  # DMG colouring modes (the window's "palette" menu)
DASH_OPS = ("peek", "palette", "sound", "speed", "pad", "stylus", "abort", "note", "replay", "forget", "hd")  # answered at once, even during a command
# ops that a game with its own command module (Game.ops: play4 for the DS games read in memory, ram_pmd for Mystery
# Dungeon) runs there, and that a game played from the picture (blind) does not have
ROUTED = ("walk", "goto", "map", "text", "fight", "run", "catch")
TOUCH_OPS = {"only": lambda g: hasattr(g.emu, "touch"), "refusal": "{op}: cette console n'a pas d'écran tactile"}
SHOTS_KEPT = 30                      # screenshots kept in agent/<game>/shots/ (the agent reads the last one)

HOLD_FRAMES = 8
AFTER_FRAMES = 20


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


def stroke_points(points):
    """`stroke`'s points "x,y x,y ...": [(x, y), ...], at least two."""
    pts = [tuple(int(v) for v in p.split(",")) for p in str(points).split()]
    if len(pts) < 2 or any(len(p) != 2 for p in pts):
        raise ValueError('stroke: at least two points "x,y x,y"')
    return pts


def map_panel(frame):
    """The touch screen under Diamond / Pearl / Platinum's region map: two thirds of plain pale blue and the orange
    magnifier in the middle, nothing else (the same picture each time; zoomed in, the panel is another one)."""
    if frame.shape[0] < 384:
        return False
    low = frame[192:384].astype(np.int16)

    def share(part, colour):
        return float((np.abs(part - np.array(colour, np.int16)).max(2) < 12).mean())
    return 0.6 < share(low, (219, 235, 235)) < 0.72 and share(low[64:128, 96:160], (235, 170, 73)) > 0.15


class Game(PeekMixin, StatesMixin, TextMixin, BattleMixin, MapMixin, FlyMixin):
    # (its methods by theme in game_peek, game_states, game_text, game_battle, game_map, game_fly)
    def __init__(self, name, headless=True, speed=1, record=True, replay=False, gl=False):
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
        self.emu = emu.create(name, window=not headless, rom=self.rp.rom() if replay else None, clock=epoch, gl=gl)
        if self.journal:  # every button of the game goes through these two
            raw_press, raw_release = self.emu.press, self.emu.release
            # (the journal can go while the game runs: the owner deleted the recording, op `forget`)
            self.emu.press = lambda b: (self.journal and self.journal.event("D", b), raw_press(b))[1]
            self.emu.release = lambda b: (self.journal and self.journal.event("U", b), raw_release(b))[1]
            if hasattr(self.emu, "touch"):  # the stylus too: "T x,y" down or moved, "t" lifted
                raw_touch, raw_untouch = self.emu.touch, self.emu.untouch
                self.emu.touch = lambda x, y: (self.journal and self.journal.event("T", f"{int(x)},{int(y)}"), raw_touch(x, y))[1]
                self.emu.untouch = lambda: (self.journal and self.journal.event("t"), raw_untouch())[1]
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
        self.ears = None             # a press sequence listens for messages nobody asked for (surprise.Ears)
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

    def publish_bars(self):
        """The HP the game's own bars show in this picture, for the window's cards."""
        try:
            bars = self.r.hp_bars()[:games.BARS_MAX] if hasattr(self.r, "hp_bars") else []
            raw = b"".join(games.BAR.pack(1 if side == "player" else 2, place, max(0, min(hp, 0xFFFF)))
                           for side, place, hp in bars)
        except Exception:  # noqa: BLE001  (memory being rewritten, a screen it does not know: none)
            raw = b""
        self.shm.seek(games.FRAME_BARS)
        self.shm.write(raw.ljust(games.BAR.size * games.BARS_MAX, b"\0"))

    def publish(self):
        self.publish_bars()
        if self.nds and self.emu.gl and self.emu.scale > 1:   # (its 3D graphics as large as the window shows them)
            up = self.emu.gl.read_into(self.shm, FRAME_HEADER.size)
            if up is not None:
                w, h = self.emu.gl.size
                self.shm.seek(0)
                # (the height's high bit: the rows go from the bottom up)
                self.shm.write(FRAME_HEADER.pack(self.frames // PUBLISH_EVERY, self.frames, w, h | (0x8000 if up else 0)))
                return
        rgb = self.emu.picture() if self.nds else self.rgb()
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
        if self.nds and "_photos" in self.r.__dict__:   # (the DS minimap's photos: the camera followed frame by frame)
            ds_photo.track(self.r)
        if self.journal:
            self.journal.frame += 1
            if self.nds and self.journal.frame % journal.RELOAD_EVERY == 0:
                self.journal.reloaded(self.emu)
        if self.frames % PUBLISH_EVERY == 0:
            self.publish()
        if self.ears and self.frames % surprise.EVERY == 0:
            self.ears.look()
        if self.pace:
            self.next_t += 1 / (games.GB_FPS * self.pace)
            delay = self.next_t - time.perf_counter()
            if delay > 0:
                time.sleep(delay)
            elif delay < -0.25:  # fell behind (slow frame, debugger...): don't try to catch up
                self.next_t = time.perf_counter()
        return alive

    @GAME.op("tick", args=lambda c: (int(c.get("n", 60)),), quiet=True)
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

    # inputs ---------------------------------------------------------------------------------
    def press(self, button, hold=HOLD_FRAMES, after=AFTER_FRAMES):
        self.emu.press(button)
        self.tick(hold)
        self.emu.release(button)
        self.tick(after)

    @GAME.op("touch", args=lambda c: (int(c["x"]), int(c["y"]), int(c.get("n") or 6)), quiet=True, **TOUCH_OPS)
    def touch(self, x, y, hold=6, after=AFTER_FRAMES):
        """The stylus down on the bottom screen's pixel (x, y) for `hold` frames."""
        self.emu.touch(x, y)
        self.tick(max(int(hold), 1))
        self.emu.untouch()
        self.tick(after)

    @GAME.op("drag", args=lambda c: ([(int(c["x"]), int(c["y"])), (int(c["x2"]), int(c["y2"]))], int(c.get("n") or 12)),
             quiet=True, **TOUCH_OPS)
    @GAME.op("stroke", args=lambda c: (stroke_points(c["points"]), int(c.get("n") or 4)), quiet=True, **TOUCH_OPS)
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

    @GAME.op("press", args=lambda c: (c["seq"],))   # (its answer: a message that came meanwhile)
    def run_seq(self, seq):
        """seq: tokens like 'a', 'up*3', 'wait60', 'hold:right:40', 'down+start', 'touch:120,80:6' (DS), 'reset'
        (GB / GBC: power off and on at that frame, the cartridge's save kept)."""
        self.ears = surprise.Ears(self) if not self.blind else None
        try:
            self.run_tokens(seq)
            return self.ears.end("") if self.ears else ""
        finally:
            self.ears = None

    def run_tokens(self, seq):
        for tok in seq.split():
            tok = tok.lower()
            if self.ears:
                self.ears.key(tok.removeprefix("hold:").split(":")[0].split("*")[0].split("+")[0])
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

    def picture(self, top=False):
        """The screen as the agent gets it: 480 px wide (whole pixels: x2 GBA, x3 Game Boy), sharp, in the game's own
        colours (no display filter: grids and smoothing only blur what it reads), as lossless WebP bytes (a third of the PNG's size; a lossy one is ten times bigger and blurs the
        pixel art's edges). top: a DS's top screen alone (512x384)."""
        rgb = self.rgb("gbc")  # whatever palette the viewer chose: sprites in their own colours stand out
        if top:
            rgb = rgb[:192]
        k = 2 if self.nds or self.blind else 480 // rgb.shape[1]  # (a DS: 512x768, the top screen then the touch screen)
        img = Image.fromarray(rgb).resize((rgb.shape[1] * k, rgb.shape[0] * k), Image.NEAREST)
        buf = io.BytesIO()
        img.save(buf, "WEBP", lossless=True, quality=80, method=4)
        return buf.getvalue()

    def shot(self, top=False):
        """Screenshot for the agent: agent/<game>/shots/screenshot-YYYYMMDD-HHMMSS.webp (the agent may only Read
        inside its own folder; the last SHOTS_KEPT are kept). The recording only notes its name and frame. top: a DS's
        top screen alone (`top_only`)."""
        data = self.picture(top)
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

    def top_only(self, st):
        """A DS game read in memory, on the map, the player free (no menu, battle, text box, C-Gear message): the touch
        screen then shows the Pokétch / Pokégear / C-Gear, nothing the agent plays with; its picture is the top screen
        alone, half the size (half the tokens of each look at it). So does Gen 4's region map (Fly, the Town Map): the
        cursor moves with the pad on the top screen, the touch screen only has a magnifier (`map_panel`)."""
        if self.ops is not play4 or st.get("battle"):
            return False
        r = self.r
        try:
            if r.gen == 4 and r.family != "hgss" and map_panel(self.emu.frame()):
                return True
            if st.get("menu"):
                return False
            if not r.on_map() or r.busy():
                return False
            return not (hasattr(r, "cgear_box") and r.cgear_box(self.emu.frame()))
        except Exception:  # noqa: BLE001  (between two screens: both)
            return False

    # the dashboard's ops (registry DASH): a handler returns its own answer, or None for the common one (the peek)
    def dash_op(self, cmd):
        """Ops of the dashboard, answered at once, even while a command runs (see serve_peeks)."""
        op = cmd.get("op")
        entry = DASH.get(op)
        out = entry(self, op, cmd) if entry else None
        return self.peek(cmd.get("map")) if out is None else out

    @DASH.op("peek", args=CMD)
    def dash_peek(self, cmd):
        out = self.peek(cmd.get("map"))
        if self.rp:
            cut = cmd.get("cut")
            out["replay"]["notes"] = self.rp.notes_since(int(cmd.get("since", 0)), None if cut is None else int(cut))
        return out

    @DASH.op("palette", args=CMD)
    def dash_palette(self, cmd):  # colouring of DMG games
        if cmd.get("name") in PALETTES:
            self.palette = cmd["name"]
            PALETTE_FILE.write_text(self.palette)

    @DASH.op("sound", args=CMD)
    def dash_sound(self, cmd):  # volume 0..100 (0 = off, the default); "on" = old on/off form
        if "volume" in cmd:
            self.sound.set_volume(cmd["volume"], self.emu.sample_rate)
        else:
            self.sound.set_volume(100 if cmd.get("on") else 0, self.emu.sample_rate)
        out = self.peek(cmd.get("map"))
        out["sound_error"] = self.sound.error
        return out

    @DASH.op("pad", args=CMD)
    def dash_pad(self, cmd):  # the owner's controller: held buttons, or release = give the game back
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

    @DASH.op("note", args=CMD)
    def dash_note(self, cmd):  # the window's feed (thoughts, messages, orders...): into the recording
        if self.journal and not self.rp:
            self.journal.note(cmd.get("n"))
        return {"ok": True, "recording": bool(self.journal)}

    @DASH.op("replay", args=CMD)
    def dash_replay(self, cmd):  # pause / speed of a replay, a jump to a frame (the window's slider)
        if self.rp:
            self.rp.control(cmd)
        return {"ok": True, "replay": self.rp.status() if self.rp else None}

    @DASH.op("forget", args=CMD)
    def dash_forget(self, cmd):
        """Deletes a game's recording (the menu's "Relectures" tab): this game's own stops being recorded first (its
        session file is closed); another game's folder is only deleted. Never the recording being played again."""
        name = str(cmd.get("game", ""))
        if name not in games.GAMES:
            return {"error": f"FORGET: unknown game {name!r}"}
        if self.rp and name == self.name:
            return {"error": "REPLAY: this recording is being played again"}
        if name == self.name and self.journal:
            j, self.journal = self.journal, None
            if j.f:
                j.f.close()
                j.f = None
        try:
            journal.forget(ROOT / "states" / name)
        except OSError as e:
            return {"error": f"FORGET: {e}"}
        return {"ok": True}

    @DASH.op("stylus", args=CMD)
    def dash_stylus(self, cmd):  # the owner's mouse on the bottom screen (takes the game like the controller; the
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

    @DASH.op("hd", args=CMD)
    def _d_hd(self, cmd):
        """{"scale": n}: a DS's 3D graphics drawn at n times the console's size, for the window only (the agent's
        pictures stay at the console's); the answer says what is drawn (1 on the other consoles)."""
        return {"hd": self.emu.set_scale(cmd.get("scale", 1)) if self.nds else 1}

    @DASH.op("abort")
    def dash_abort(self):  # an immediate order from the owner: the running command stops now
        if self.busy:
            self.abort = "INTERRUPTED: the owner sent a new order"
        return {"ok": True, "busy": self.busy}

    @DASH.op("speed", args=CMD)
    def dash_speed(self, cmd):  # speed of commands: 1 = real speed (default) .. 5 (F9 menu)
        if "n" in cmd:
            self.speed = max(0, int(cmd["n"]))
            if self.busy:  # takes effect now, even in the middle of a command
                self.pace = self.speed
                self.next_t = time.perf_counter()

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
        if op == "catch" or "ball" in json.dumps(cmd, ensure_ascii=False).lower():
            self.catching = True   # (the window's balls table: from now until this wild battle ends, game_peek)
        try:
            msg = ground_items.note(self, op, surprise.quote(self, op, self.agent_op(op, cmd)))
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
        if self.gen >= 3 and self.ops is not ram_pmd:
            fiche.mark_yields(self.r, out)
        games.hide_foes(out)  # the agent: only what the battle screen shows
        note = self.credits_note(out)   # (the League just beaten: the credits are not to be watched)
        out["msg"] = "\n".join(filter(None, (msg, note)))
        top = self.top_only(out)
        out["screenshot"] = self.shot(top)
        if top:
            out["screenshot_part"] = "top"
        self.autosave_now()
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%H:%M:%S')} [{self.name}] {json.dumps(cmd)} {msg}\n")
        return out, False

    def agent_op(self, op, cmd):
        """An agent op's message: the guards that hold for every op, in this order, then the op's own handler (the
        registry GAME: `unknown op` when it has none)."""
        unowned = self.unowned_guard(cmd) if op in ("fight", "run") else None
        if unowned:
            return unowned
        if self.ops and op in ROUTED:   # (the DS games read in memory: play4; Mystery Dungeon: ram_pmd)
            return self.ops.run(self, op, cmd)
        if self.blind and op in ROUTED:
            return (f"{op}: pas encore disponible dans ce jeu (carte et texte pas lus en mémoire) : utilise press"
                    + (", touch, drag, stroke" if self.nds else "") + " et lis l'image")
        return GAME.call(self, op, cmd)

    @GAME.op("state")
    def op_state(self):
        # (the agent reads every message: slow text only costs time; set as the options menu would, once a game is
        # loaded, and said the one time it changes)
        was = getattr(self.r, "fast_text", lambda: None)()
        if was:
            return f"vitesse du texte réglée sur RAPIDE (elle était {was}) : inutile d'ouvrir les options pour ça"
        return ""


def mini_game(module):
    """The command of a mini-game's own module (its code stays out of this file), imported the first time it runs."""
    return lambda g, cmd: importlib.import_module(module).command(g, cmd)


# the agent ops that other modules run (the Game's own are declared on its methods: @GAME.op)
GAME.add("blend", lambda g, cmd: blender.command(g, cmd), args=CMD)   # (Gen 3: the Berry Blender, from the berry pouch)
GAME.add("voltorbe", mini_game("voltorb"), args=CMD)   # (HG/SS: Voltorb Flip played by the engine, board read in RAM)
GAME.add("concours", mini_game("contest"), args=CMD)   # (Gen 3 Hoenn: a Pokémon Contest's appeals played by the engine)
GAME.add("fouille", mini_game("dig"), args=CMD)        # (Gen 4: the Underground's wall dug by the engine, tap by tap)
GAME.add("poffin", mini_game("poffin"), args=CMD)      # (Gen 4: the Poffin House's cooking, stirred by the engine)
# (the PC's boxes as text, or the storage screen's cursor moved to a place)
GAME.add("box", lambda g, cmd: boxes.command(g, cmd), args=CMD)
# (the Pokédex as text: seen but not caught, never seen; no scrolling of the game's list)
GAME.add("dex", lambda g, arg: pokedex.text(g, arg), args=lambda c: (str(c.get("arg") or ""),))
# (the team's sheets: IVs, EVs, nature, ability, moves' power)
GAME.add("fiche", lambda g, cmd: fiche.command(g, cmd), args=CMD, only=lambda g: g.gen >= 3 and g.ops is not ram_pmd,
         refusal="fiche: seulement dans les jeux Pokémon de 3e, 4e et 5e génération (pas Donjon Mystère)")
# (Mystery Dungeon: an item of the bag; Sky: a name typed on the game's name keyboard)
GAME.add("use", lambda g, cmd: g.ops.run(g, "use", cmd), args=CMD, only=lambda g: g.ops is ram_pmd,
         refusal="use: seulement dans Donjon Mystère ; ici, le SAC par le menu du jeu")
GAME.add("type", lambda g, cmd: g.ops.run(g, "type", cmd), args=CMD, only=lambda g: g.ops is ram_pmd,
         refusal="type: seulement dans Donjon Mystère Explorateurs du Ciel ; ici, le nom se tape avec press")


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


def answer_client(srv, game):
    """One client's command, read, handled and answered; False when it stops the server (True after an error)."""
    running = True
    conn, _ = srv.accept()
    conn.setblocking(True)
    with conn:
        try:
            out, stop = game.handle(json.loads(read_line(conn)))
            running = not stop
        except Exception as e:  # report errors to client, keep serving
            out = {"error": repr(e)}
        conn.sendall((json.dumps(out) + "\n").encode())
    return running


def serve():
    headless ="--window" not in sys.argv  # the dashboard shows the screen; --window for a PyBoy window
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
    game = Game(name, headless=headless, replay=replay, gl=True)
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
            running = answer_client(srv, game)
            continue
        if game.owner and time.time() - last_check > 2:
            last_check = time.time()
            if not games.process_alive(game.owner):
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
    if game.rp:
        game.rp.close()
    game.sound.close()
    if game.journal:
        game.journal.close()
    game.emu.stop(save=not replay)


if __name__ == "__main__":
    serve()
