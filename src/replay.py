"""A recording played again (states/<game>/replay/, see journal.py), with a film player's moves: pause, speed, and a
jump to any moment (the window's slider).

The emulator runs a copy of the ROM with the battery the recording started with, loads the states the game loaded
and gets the buttons on their frames. A jump goes back to the nearest point it can start from at or before the
moment asked: a keyframe (runtime/replay-keys/<game>/, every minute of game, every 5 for the DS), the start of a
session (its first state), or where the replay stands, then runs the frames in between as fast as the PC goes.
The keyframes are written by a second process, at the lowest priority (`engine --replay-index GAME`), started by
the replay and stopped with it: the recording is indexed from its start, once; the next jumps are almost instant.

A keyframe holds the emulator's state, the buttons held, the stylus, the console's clock and, for the GBA (its
states do not hold it), the cartridge battery. Determinism: the same state and the same inputs on the same frames
give the same game, so a jump lands on the frame the recording had (tests/test_replay_seek.py).
"""
import base64
import bisect
import json
import os
import shutil
import subprocess
import sys
import time
import zlib
from itertools import accumulate
from pathlib import Path

import games
import journal

REPLAY_SPEEDS = (1, 2, 3, 5, 10, 0)   # 0 = as fast as the PC goes
KEYS = games.RUNTIME / "replay-keys"
KEPT = 3                              # the games whose keyframes are kept (the last ones replayed)
PICTURES = 36000                      # a jump's last frames (10 minutes) whose pictures read by Claude are made again
STEP_S = 0.04                         # a jump's work between two looks at the window's requests
FEED = 400                            # notes the window takes back after a jump


def key_every(name):
    """Frames between two keyframes: a DS state is 1.7 MB once packed (a Game Boy's 13 kB)."""
    return 18000 if games.GAMES[name]["platform"] == "nds" else 3600


def rom_copy(name, d, rec):
    """A copy of the ROM in `d` (a hard link when possible), with the recording's first battery beside it under the
    name each emulator reads: the real battery save is never read nor written."""
    src = games.rom_path(name)
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True, exist_ok=True)
    dst = d / src.name
    try:
        os.link(src, dst)
    except OSError:
        shutil.copyfile(src, dst)
    boot = rec / "boot.sav"
    if boot.exists():
        sav = games.GAMES[name]["platform"] in ("gba", "nds")   # (GB: <rom>.ram)
        shutil.copyfile(boot, dst.with_suffix(".sav") if sav else Path(str(dst) + ".ram"))
    return dst


def start_epoch(logs):
    """The hour (epoch) the first session started at: the console of a replay boots at that hour."""
    for _, path in logs[:1]:
        for _, _, code, payload in journal.read_log(path):
            if code == "S":
                return int(payload or 0) / 1000 or None
    return None


class Keys:
    """The keyframes of a game's recording: runtime/replay-keys/<game>/<frame>-<session>-<log size>.key. They are
    thrown away when the recording is another one (info.json: its creation and ROM); a session whose log changed
    (a session cut after a crash, closed later) loses its own."""

    def __init__(self, name, meta, logs):
        self.dir = KEYS / name
        stamp = {"created": meta.get("created", ""), "rom_sha1": meta.get("rom_sha1", "")}
        info = self.dir / "info.json"
        try:
            same = json.loads(info.read_text(encoding="utf-8")) == stamp
        except (OSError, ValueError):
            same = False
        if not same:
            shutil.rmtree(self.dir, ignore_errors=True)
            self.dir.mkdir(parents=True, exist_ok=True)
            info.write_text(json.dumps(stamp), encoding="utf-8")
        os.utime(info)
        # the other games' keyframes: only those of the last games replayed are kept
        others = sorted((p for p in KEYS.iterdir() if p.is_dir() and p != self.dir),
                        key=lambda p: (p / "info.json").stat().st_mtime if (p / "info.json").exists() else 0)
        for p in others[:max(len(others) - (KEPT - 1), 0)]:
            shutil.rmtree(p, ignore_errors=True)
        self.valid = {f"{n:04d}-{p.stat().st_size}" for n, p in logs}
        self.list, self.t = [], 0.0

    def frames(self, fresh=False):
        """The frames that have a keyframe, in order (looked at again every 3 s: the indexer adds some)."""
        if fresh or time.time() - self.t > 3:
            out = []
            for p in self.dir.glob("*.key"):
                a, _, b = p.stem.partition("-")
                if b in self.valid and a.isdigit():
                    out.append(int(a))
            self.list, self.t = sorted(out), time.time()
        return self.list

    def file(self, frame):
        for p in self.dir.glob(f"{frame:011d}-*.key"):
            if p.stem.partition("-")[2] in self.valid:
                return p
        return None

    def write(self, frame, tag, snap):
        """`snap`: (header, state, battery or None). Written whole, through a temporary file."""
        hdr, state, sram = snap
        z = zlib.compress(state, 1)
        s = zlib.compress(sram, 1) if sram is not None else b""
        head = json.dumps({**hdr, "state": len(z), "sram": len(s) if sram is not None else None}).encode()
        tmp = self.dir / f"{frame:011d}.tmp"
        tmp.write_bytes(head + b"\n" + z + s)
        os.replace(tmp, self.dir / f"{frame:011d}-{tag}.key")

    def write_thumb(self, frame, tag, webp):
        """The screen at a keyframe, small (<frame>-<tag>.webp): the window's slider shows it under the mouse."""
        tmp = self.dir / f"{frame:011d}.webp.tmp"
        tmp.write_bytes(webp)
        os.replace(tmp, self.dir / f"{frame:011d}-{tag}.webp")

    def read(self, frame):
        raw = self.file(frame).read_bytes()
        nl = raw.index(b"\n")
        hdr = json.loads(raw[:nl])
        z0 = nl + 1
        state = zlib.decompress(raw[z0:z0 + hdr["state"]])
        sram = zlib.decompress(raw[z0 + hdr["state"]:]) if hdr.get("sram") is not None else None
        return hdr, state, sram


class Track:
    """A recording's events and where the emulator stands in them: what the player and the indexer share.
    `pos()`: the frame in the whole recording; the events of that frame not played yet start at `ei`."""
    emu = None

    def __init__(self, name, d):
        self.name, self.dir = name, Path(d)
        self.gba = games.GAMES[name]["platform"] == "gba"
        self.logs = journal.session_logs(self.dir)
        # the states the game loaded in the middle of its sessions (frame, session, event): a jump can start there
        # too (not a GBA's: its battery is not in its states, nor known there)
        self.lens, self.reloads, self.loads = [], False, []
        for s, (_, p) in enumerate(self.logs):
            ev = journal.read_log(p)
            at = sum(self.lens)
            self.lens.append(ev[-1][0] if ev else 0)
            self.reloads = self.reloads or any(e[2] == "R" for e in ev)
            if not self.gba:
                self.loads += [(at + e[0], s, i) for i, e in enumerate(ev) if e[2] == "K" and e[3] and e[0] > 0]
        self.load_frames = [x[0] for x in self.loads]
        self.starts = [0, *accumulate(self.lens)][:len(self.lens)]
        self.total = max(sum(self.lens), 1)
        self.si, self.events, self.ei, self.frame, self.t0 = -1, [], 0, 0, 0
        self.held, self.touched = set(), None
        self.ended = not self.logs
        self.every = key_every(name)
        # DS: keyframes only where the recording reloaded its state (journal.reloaded): there, a load is exact
        self.reload_keys = games.GAMES[name]["platform"] == "nds"
        self.key = None
        self.boot = None   # the emulator at power on (snapshot): a jump to the very start goes back to it
        # frames run at once by a jump between two looks at the clock (a DS frame costs 13 times a Game Boy's)
        self.chunk = 512 if games.GAMES[name]["platform"] not in ("gba", "nds") else 48
        self.batteries = {}

    def pos(self):
        return (self.starts[self.si] if self.si >= 0 else 0) + self.frame

    def cursor(self):
        return (len(self.logs), 0) if self.ended else (self.si, self.ei)

    def session_at(self, frame):
        return max(bisect.bisect_right(self.starts, frame) - 1, 0)

    def open_session(self, s):
        self.si, self.events, self.ei, self.frame = s, journal.read_log(self.logs[s][1]), 0, 0
        self.ended = False

    def next_session(self):
        if self.si + 1 >= len(self.logs):
            self.ended = True
            self.on_end()
            return
        self.open_session(self.si + 1)

    def on_end(self):
        pass

    def on_picture(self):
        pass

    def on_note(self, payload, ms):
        pass

    def fire_due(self):
        """The events of the current frame not played yet."""
        while self.ei < len(self.events) and self.events[self.ei][0] <= self.frame:
            _, ms, code, payload = self.events[self.ei]
            self.ei += 1
            self.fire(code, payload, ms)

    def fire(self, code, payload, ms):
        """One event: a session's hour, a button down / up, the stylus, a state, a picture, a note."""
        e = self.emu
        if code == "S":
            self.t0 = int(payload or 0)
            if getattr(e, "clock", None) and self.t0:  # the console's clock: this session's own hour
                e.clock.base, e.clock.frames = self.t0 / 1000, 0
        elif code == "D":
            e.press(payload)
            self.held.add(payload)
        elif code == "U":
            e.release(payload)
            self.held.discard(payload)
        elif code == "T" and hasattr(e, "touch"):
            x, _, y = payload.partition(",")
            e.touch(int(x), int(y))
            self.touched = [int(x), int(y)]
        elif code == "t" and hasattr(e, "untouch"):
            e.untouch()
            self.touched = None
        elif code == "K" and payload:
            e.load_bytes(journal.state_bytes(self.dir, payload))
        elif code == "R":
            e.load_bytes(e.save_bytes())
            if self.key:
                self.key(self)
        elif code == "P":
            self.on_picture()
        elif code == "N":
            self.on_note(payload, ms)

    def run_fast(self, stop, deadline=None, key=None):
        """Frames as fast as the PC goes until the frame `stop` (its events not played yet), or until `deadline`
        (perf_counter). `key(self)`: called on every keyframe's frame (DS: at its reloads). True when `stop` is
        reached."""
        periodic = key if key and not self.reload_keys else None
        self.key = key if self.reload_keys else None
        try:
            while not self.ended and self.pos() < stop:
                self.fire_due()
                if self.ei >= len(self.events):
                    # the session's last event (its autosave): the next session starts from that very state
                    self.next_session()
                    continue
                n = min(self.events[self.ei][0] - self.frame, stop - self.pos(), self.chunk)
                if periodic:
                    n = min(n, self.every - self.pos() % self.every)
                self.emu.fast(n)
                self.frame += n
                if periodic and self.pos() % self.every == 0:
                    periodic(self)
                if deadline and time.perf_counter() > deadline:
                    return self.pos() >= stop
            return True
        finally:
            self.key = None

    # keyframes ------------------------------------------------------------------------------------------
    def snapshot(self):
        e = self.emu
        clock = getattr(e, "clock", None)
        hdr = {"si": self.si, "f": self.frame, "ei": self.ei, "t0": self.t0, "held": sorted(self.held),
               "touch": self.touched, "clock": [clock.base, clock.frames] if clock else None}
        sram = bytes(e.sram) if self.gba and getattr(e, "sram", None) is not None else None
        return hdr, e.save_bytes(), sram

    def tag(self):
        n, p = self.logs[self.si]
        return f"{n:04d}-{p.stat().st_size}"

    def put_battery(self, sram):
        e = self.emu
        if sram is not None and self.gba and getattr(e, "sram", None) is not None:
            data = sram[:len(e.sram)]
            e.sram[:len(data)] = data

    def set_inputs(self, held, touch):
        e = self.emu
        for b in self.held - held:
            e.release(b)
        for b in held - self.held:
            e.press(b)
        self.held = set(held)
        if touch and hasattr(e, "touch"):
            e.touch(*touch)
        elif self.touched and hasattr(e, "untouch"):
            e.untouch()
        self.touched = touch

    def restore(self, snap):
        """The emulator put back at a keyframe (its clock first: a Game Boy state's cartridge clock is set with it)."""
        hdr, state, sram = snap
        si = hdr["si"]
        if si != self.si or not self.events:
            self.events = journal.read_log(self.logs[si][1])
        self.si, self.frame, self.ei, self.t0, self.ended = si, hdr["f"], hdr["ei"], hdr["t0"], False
        clock = getattr(self.emu, "clock", None)
        if clock and hdr.get("clock"):
            clock.base, clock.frames = hdr["clock"]
        self.emu.load_bytes(state)
        self.put_battery(sram)
        self.set_inputs(set(hdr["held"]), hdr["touch"])

    def can_start(self, s):
        """Can a jump start at session s's first frame? Its first state is in the recording; a GBA also needs the
        battery that session started with (the very first: the power on's)."""
        if s == 0:
            return self.boot is not None
        return not self.gba or self.battery_of(s) is not None

    def jump_to_session(self, s):
        """To session s's first frame: its own S and K events (frame 0) put the clock and the state back."""
        if s == 0:
            hdr, state, sram = self.boot
            clock = getattr(self.emu, "clock", None)
            if clock and hdr.get("clock"):
                clock.base, clock.frames = hdr["clock"]
            self.emu.load_bytes(state)
            self.put_battery(sram)
        else:
            self.put_battery(self.battery_of(s))
        self.set_inputs(set(), None)
        self.open_session(s)

    def jump_to_load(self, s, i):
        """To the state the game loaded at session s's event i: the hour, the buttons and the stylus of that moment
        (read in the session's events before it); the load itself is then played (fire_due)."""
        self.open_session(s)
        held, touch, t0 = set(), None, 0
        for _, _, code, payload in self.events[:i]:
            if code == "S":
                t0 = int(payload or 0)
            elif code == "D":
                held.add(payload)
            elif code == "U":
                held.discard(payload)
            elif code == "T":
                x, _, y = payload.partition(",")
                touch = [int(x), int(y)]
            elif code == "t":
                touch = None
        self.t0, self.frame, self.ei = t0, self.events[i][0], i
        clock = getattr(self.emu, "clock", None)
        if clock and t0:
            clock.base, clock.frames = t0 / 1000, self.frame
        self.set_inputs(held, touch)

    def battery_of(self, s):
        """The battery session s started with (GBA: kept by the recording since 1.3.0; None: not kept)."""
        if s not in self.batteries:
            self.batteries[s] = journal.session_battery(self.dir, self.logs[s][0])
        return self.batteries[s]


class Replay(Track):
    """The recording played in the emulator server (engine --server --replay GAME): the window's notes come back at
    their frames, for its feed; `control` pauses, changes the speed, jumps."""

    def __init__(self, game):
        self.g = game
        super().__init__(game.name, journal.folder(game.states))
        self.meta = journal.meta(game.states) or {}
        self.paused, self.speed = False, 1
        self.notes, self.cursors = [], []   # (number, epoch ms, note); the event each came from (session, index)
        self.shot = None
        self.cut = 0                        # jumps made: the window starts its feed again at each
        self.target, self.seek_from = None, 0
        self.keys = Keys(game.name, self.meta, self.logs)
        self.indexer = None

    @property
    def emu(self):
        return self.g.emu

    def rom(self):
        return rom_copy(self.name, games.RUNTIME / "replay", self.dir)

    def start_epoch(self):
        return start_epoch(self.logs)

    # playing ----------------------------------------------------------------------------------------------
    def step(self):
        """One frame of the recording, a piece of a jump, or a still picture while paused / at the end."""
        g = self.g
        if self.si < 0 and not self.ended:
            self.boot = self.snapshot()
            self.start_indexer()
            self.next_session()
            return
        if self.target is not None:
            self.seek_step()
            return
        if self.paused or self.ended:
            g.publish()
            time.sleep(1 / 60)
            return
        self.fire_due()
        if self.ei >= len(self.events):
            self.next_session()
            return
        g.pace = self.speed
        g.step()
        self.frame += 1

    def on_end(self):
        self.note({"k": "l", "m": "★", "c": "user", "t": "Fin de l'enregistrement"}, int(time.time() * 1000))

    def on_picture(self):
        # (a jump makes again only the pictures of its last minutes: the window's feed shows no more)
        far = self.target is not None and self.target - self.pos() > PICTURES
        self.shot = None if far else self.g.picture()

    def on_note(self, payload, ms):
        try:
            self.note(json.loads(payload), self.t0 + ms)
        except ValueError:
            pass

    def note(self, n, t, cursor=None):
        if isinstance(n, dict) and n.get("k") == "img":  # the picture Claude read: the last screenshot's frame
            if not self.shot:
                return
            n = {"k": "img", "webp": base64.b64encode(self.shot).decode()}
        self.notes.append((len(self.notes) + 1, t, n))
        self.cursors.append(cursor or ((len(self.logs), 0) if self.ended else (self.si, self.ei - 1)))

    def notes_since(self, seq, cut=None):
        if cut is not None and cut != self.cut:
            return []   # (the window has not seen the last jump yet: it takes the feed again from status' `last`)
        return [list(x) for x in self.notes[seq:seq + 300]]

    # jumps --------------------------------------------------------------------------------------------------
    def start_point(self, target):
        """The nearest frame at or before `target` a jump can start from: (frame, how) with how = "here", "key"
        or ("start", session)."""
        best = (-1, None)
        keys = self.keys.frames(fresh=True)
        k = bisect.bisect_right(keys, target)
        if k:
            best = (keys[k - 1], "key")
        for s in range(self.session_at(target), -1, -1):
            if self.can_start(s):
                if self.starts[s] > best[0]:
                    best = (self.starts[s], ("start", s))
                break
        k = bisect.bisect_right(self.load_frames, target)
        if k and self.load_frames[k - 1] > best[0]:
            _, s, i = self.loads[k - 1]
            best = (self.load_frames[k - 1], ("load", s, i))
        here = self.pos()
        if not self.ended and self.si >= 0 and best[0] <= here <= target:
            best = (here, "here")
        return best

    def begin_seek(self, target):
        target = max(0, min(int(target), self.total))
        if self.si < 0:
            return
        at, how = self.start_point(target)
        if how is None:
            return
        before = self.cursor()
        if how != "here":
            if how == "key":
                snap = self.keys.read(at)
            else:
                snap = None
            point = (snap[0]["si"], snap[0]["ei"]) if snap else (how[1], how[2] if how[0] == "load" else 0)
            if point > before:   # forward: the notes on the way, without their pictures
                self.skip_notes(before, point)
            else:
                i = bisect.bisect_left(self.cursors, point)
                del self.notes[i:], self.cursors[i:]
            self.shot = None
            if snap:
                self.restore(snap)
            elif how[0] == "load":
                self.jump_to_load(how[1], how[2])
            else:
                self.jump_to_session(how[1])
        self.target, self.seek_from = target, self.pos()
        self.cut += 1
        self.g.next_t = time.perf_counter()

    def skip_notes(self, a, b):
        """The notes of the events from cursor a (included) to b (excluded), read in the logs: a jump forward."""
        for s in range(a[0], min(b[0], len(self.logs) - 1) + 1):
            ev = self.events if s == self.si else journal.read_log(self.logs[s][1])
            t0 = self.t0 if s == self.si else 0
            lo = a[1] if s == a[0] else 0
            hi = b[1] if s == b[0] else len(ev)
            for i in range(lo, min(hi, len(ev))):
                _, ms, code, payload = ev[i]
                if code == "S":
                    t0 = int(payload or 0)
                elif code == "N":
                    try:
                        n = json.loads(payload)
                    except ValueError:
                        continue
                    if not (isinstance(n, dict) and n.get("k") == "img"):
                        self.note(n, t0 + ms, (s, i))

    def seek_step(self):
        """A piece of the jump (STEP_S of work), then the picture where it is."""
        done = self.run_fast(self.target, time.perf_counter() + STEP_S)
        g = self.g
        g.frames += 1   # (a new picture for the window, even paused)
        g.publish()
        if done or self.ended:
            self.target = None
            self.cut += 1
            g.next_t = time.perf_counter()

    def control(self, cmd):
        if "pause" in cmd:
            self.paused = bool(cmd["pause"])
        if "speed" in cmd and int(cmd["speed"]) in REPLAY_SPEEDS:
            self.speed = int(cmd["speed"])
        if "seek" in cmd:
            self.begin_seek(cmd["seek"])
        self.g.next_t = time.perf_counter()

    def ready(self):
        """The parts of the recording a jump reaches at once: [from, to] frames (keyframes, session starts)."""
        spans = [[k, k + self.every] for k in [*self.keys.frames(), *self.load_frames]]
        spans += [[self.starts[s], self.starts[s] + self.every] for s in range(len(self.logs))
                  if s == 0 or not self.gba or self.battery_of(s) is not None]
        out = []
        for a, b in sorted(spans):
            if out and a <= out[-1][1]:
                out[-1][1] = max(out[-1][1], b)
            else:
                out.append([a, b])
        return [[a, min(b, self.total)] for a, b in out]

    def status(self):
        return {"frame": self.pos(), "total": self.total, "session": self.si + 1, "sessions": len(self.logs),
                "paused": self.paused, "ended": self.ended, "speed": self.speed,
                "created": self.meta.get("created", ""), "last": len(self.notes), "cut": self.cut,
                "seek": self.target, "seek_from": self.seek_from, "starts": self.starts, "ready": self.ready(),
                "every": self.every,
                "indexing": bool(self.indexer and self.indexer.poll() is None)}

    # the indexer ----------------------------------------------------------------------------------------------
    def start_indexer(self):
        """The keyframes still missing, written by a second process at the lowest priority (stopped with this one)."""
        if os.environ.get("CLAUDE_POKEMON_NO_INDEX"):
            return
        keys = self.keys.frames(fresh=True)
        if (keys[-1] if keys else 0) + self.every >= self.total or (self.reload_keys and not self.reloads):
            return   # (all there; a DS recording made before 1.3.0 has no reload: no keyframe to make)
        if games.FROZEN:
            args = [sys.executable, "--replay-index", self.name, "--owner", str(os.getpid())]
        else:
            args = [str(games.ROOT / ".venv" / "Scripts" / "pythonw.exe"), str(games.ROOT / "src" / "claude_pokemon.py"),
                    "--replay-index", self.name, "--owner", str(os.getpid())]
        try:
            self.indexer = subprocess.Popen(args, cwd=games.ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                            stderr=subprocess.DEVNULL,
                                            creationflags=subprocess.CREATE_NO_WINDOW | subprocess.IDLE_PRIORITY_CLASS)
        except OSError as e:
            print(f"replay index: {e!r}", flush=True)

    def close(self):
        if self.indexer and self.indexer.poll() is None:
            self.indexer.terminate()


class Indexer(Track):
    """The keyframes of a recording, written from where they stop to its end (engine --replay-index GAME --owner
    PID): an emulator of its own, without picture, sound nor window; it stops when the replay's server is gone."""

    def __init__(self, name, owner=None):
        super().__init__(name, journal.folder(games.ROOT / "states" / name))
        self.owner = owner
        self.keys = Keys(name, journal.meta(self.dir.parent) or {}, self.logs)
        import emu
        rom = rom_copy(name, games.RUNTIME / "replay-index", self.dir)
        self.emu = emu.create(name, window=False, rom=rom, clock=start_epoch(self.logs))
        self.have = set(self.keys.frames(fresh=True))
        self.look = look(name, self.emu) if games.GAMES[name]["colour"] == "dmg" else None

    def write_key(self, _track):
        if self.pos() not in self.have:
            self.keys.write(self.pos(), self.tag(), self.snapshot())
            try:
                self.keys.write_thumb(self.pos(), self.tag(), self.thumb())
            except Exception as e:  # noqa: BLE001  (a keyframe without its picture still serves the jumps)
                print(f"thumb: {e!r}", flush=True)
            self.have.add(self.pos())

    def thumb(self):
        """The screen as the emulator drew it (a Game Boy's own colours; a DS's two screens at half size), lossy
        WebP: a few kB."""
        import io

        import numpy as np
        from PIL import Image
        img = Image.fromarray(np.ascontiguousarray(self.look.rgb() if self.look else self.emu.frame()))
        if img.width > 240:
            img = img.resize((img.width // 2, img.height // 2), Image.BILINEAR)
        buf = io.BytesIO()
        img.save(buf, "WEBP", quality=72, method=4)
        return buf.getvalue()

    def run(self):
        if not self.logs:
            return
        keys = sorted(self.have)
        if keys:
            self.restore(self.keys.read(keys[-1]))
        else:
            self.open_session(0)
        while not self.ended and self.pos() < self.total:
            self.run_fast(self.total, time.perf_counter() + 2, self.write_key)
            if self.owner and not games.process_alive(self.owner):
                break
        self.emu.stop(save=False)


def look(name, emulator):
    """A Game Boy (not Color) game's screen coloured as the window shows it (server.Game.rgb, the viewer's palette)."""
    import server

    class Look:
        rgb = server.Game.rgb
        colour_gbc = server.Game.colour_gbc

    lk = Look()
    lk.emu, lk.pyboy, lk.dmg, lk.tables = emulator, emulator.pyboy, True, {}
    lk.palette, lk.header = server.Game.saved_palette(), games.GAMES[name]["header"]
    return lk


def index_main(args):
    name = args[0]
    owner = int(args[args.index("--owner") + 1]) if "--owner" in args else None
    try:
        Indexer(name, owner).run()
    except Exception as e:  # noqa: BLE001  (a replay without keyframes still plays; its jumps are only slower)
        (games.RUNTIME / "replay-index.log").write_text(repr(e), encoding="utf-8")
