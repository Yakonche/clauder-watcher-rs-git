"""A game's recording (states/<game>/replay/): every input with its frame, the states loaded, and what was said
(Claude's thoughts and messages, the owner's orders, commands and answers), so the whole game can be played again
from its first frame, without keeping any picture: a screenshot is only the moment it was taken.

  meta.json           {"v", "game", "rom_sha1", "created", "sessions", "frames", "ms", "updated"}
  boot.sav            the cartridge battery as it was at the very first start (absent: none)
  NNNN.log[.gz]       session N (one run of the emulator): one line per event, gzip once closed
  NNNN-K.state.z      the states loaded during session N (K = 0: the one it starts from), zlib
  NNNN.sav.z          the cartridge battery session N started with (zlib): a GBA state does not hold it, so a
                      replay's jump to that session's start puts it back (replay.py)

A line: "<frames since the previous line> <ms since the previous line> <code> <payload>"
  S  session start          epoch in ms: the hour the console's clock starts at (replayed as such)
  K  state loaded           its file name ("" = power on)
  D  button down            button            U  button up     button
  T  stylus down / moved    x,y (DS)          t  stylus lifted
  C  command received       JSON              R  its answer    JSON string
  P  screenshot taken       its file name (the picture is this frame, drawn again when replayed)
  A  autosave written       (after a crash, a session is cut after its last A: the next one starts from it)
  R  state reloaded         (DS, every RELOAD_EVERY frames: saved and loaded again at once; see `reloaded`)
  N  note from the window   JSON: a feed line, a picture read by Claude

An emulator is deterministic: the same state and the same inputs on the same frames give the same game. Games with
a real-time clock (Gen 2, Ruby/Sapphire/Emerald) read the console's clock (emu.FrameClock: the session's hour plus
its frames; Gen 2 through its states, emu.settle_rtc), not the PC's; each session starts again from its own saved
state, so a difference left never outlives a session.
"""
import gzip
import json
import shutil
import time
import zlib
from pathlib import Path

VERSION = 1
RELOAD_EVERY = 18000   # (DS: frames between two reloads, 5 minutes)


def folder(states):
    return Path(states) / "replay"


def meta(states):
    try:
        return json.loads((folder(states) / "meta.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def forget(states):
    """Deletes a game's recording (the owner asked, in the menu's "Relectures" tab). A game that has a save is not
    recorded again (see `wanted`): a recording only ever starts from the very first frame."""
    if folder(states).exists():
        shutil.rmtree(folder(states))


def wanted(states):
    """A game is recorded from its first frame: a game that has a recording, or one that has no save yet."""
    return meta(states) is not None or not (Path(states) / "autosave.state").exists()


def session_logs(d):
    """[(number, path)] of the sessions, in order (closed .log.gz or still open .log)."""
    out = {}
    for p in Path(d).glob("[0-9][0-9][0-9][0-9].log*"):
        out[int(p.name[:4])] = p
    return sorted(out.items())


def read_log(path):
    """The events of one session: [(frame, ms, code, payload)], frame and ms counted from the session's start."""
    path = Path(path)
    raw = gzip.decompress(path.read_bytes()) if path.suffix == ".gz" else path.read_bytes()
    out, frame, ms = [], 0, 0
    for line in raw.decode("utf-8", "replace").split("\n"):
        parts = line.split(" ", 3)
        if len(parts) < 3:
            continue
        try:
            frame += int(parts[0])
            ms += int(parts[1])
        except ValueError:
            continue
        out.append((frame, ms, parts[2], parts[3] if len(parts) > 3 else ""))
    return out


class Journal:
    def __init__(self, name, states, rom_sha1=""):
        self.name, self.states, self.dir = name, Path(states), folder(states)
        self.rom_sha1 = rom_sha1
        self.f = None
        self.n = 0                 # session number
        self.frame = 0             # frames emulated in this session
        self.keys = 0              # states stored in this session
        self.at = (0, 0)           # frame and ms of the last line
        self.t0 = time.time()
        self.before = (0, 0)       # frames and ms of the sessions before this one
        self.meta_t = 0.0

    # writing -----------------------------------------------------------------------------------------
    def start(self, autosave, battery=None, epoch=None):
        """Opens a new session: from the autosave when the game has one (stored as this session's first state),
        else from power on (anything recorded before is void: nothing was ever saved)."""
        autosave = Path(autosave)
        self.dir.mkdir(parents=True, exist_ok=True)
        m = meta(self.states)
        if not autosave.exists() or m is None:
            for p in self.dir.glob("*"):
                if p.is_file():
                    p.unlink()
            m = {"v": VERSION, "game": self.name, "rom_sha1": self.rom_sha1,
                 "created": time.strftime("%Y-%m-%d %H:%M:%S"), "sessions": 0, "frames": 0, "ms": 0}
            if battery is not None and Path(battery).exists():
                (self.dir / "boot.sav").write_bytes(Path(battery).read_bytes())
        self.close_open_logs()
        logs = session_logs(self.dir)
        self.before = (sum(ev[-1][0] for ev in map(read_log, (p for _, p in logs)) if ev),
                       int(m.get("ms", 0)))
        self.n = (logs[-1][0] if logs else 0) + 1
        # (the session's hour: the one the console's clock was started at, so a replay starts it at the same)
        self.frame, self.keys, self.at, self.t0 = 0, 0, (0, 0), float(epoch or time.time())
        self.f = open(self.dir / f"{self.n:04d}.log", "a", encoding="utf-8", newline="\n")
        if battery is not None and Path(battery).exists():
            (self.dir / f"{self.n:04d}.sav.z").write_bytes(zlib.compress(Path(battery).read_bytes(), 6))
        self.event("S", str(int(self.t0 * 1000)))
        if autosave.exists():
            self.state_loaded(autosave.read_bytes())
        else:
            self.event("K", "")
        self.m = m
        self.write_meta()

    def close_open_logs(self):
        """A session that was not closed (crash, power cut): cut after its last autosave, then compressed."""
        for _, p in session_logs(self.dir):
            if p.suffix != ".log":
                continue
            lines = p.read_text(encoding="utf-8", errors="replace").split("\n")
            last = max((i for i, ln in enumerate(lines) if ln.split(" ", 3)[2:3] == ["A"]), default=-1)
            kept = "\n".join(lines[:last + 1])
            if last < 0:
                p.unlink()
                for z in [*self.dir.glob(p.name[:4] + "-*.state.z"), *self.dir.glob(p.name[:4] + ".sav.z")]:
                    z.unlink()
                continue
            (p.parent / (p.name + ".gz")).write_bytes(gzip.compress((kept + "\n").encode("utf-8"), 9))
            p.unlink()

    def event(self, code, payload=""):
        if self.f is None:
            return
        ms = int((time.time() - self.t0) * 1000)
        self.f.write(f"{self.frame - self.at[0]} {ms - self.at[1]} {code} {payload}".rstrip() + "\n")
        self.at = (self.frame, ms)

    def note(self, obj):
        self.event("N", json.dumps(obj, ensure_ascii=False, separators=(",", ":")))
        self.f.flush()

    def state_loaded(self, data):
        name = f"{self.n:04d}-{self.keys}.state.z"
        (self.dir / name).write_bytes(zlib.compress(data, 6))
        self.keys += 1
        self.event("K", name)

    def reloaded(self, emu):
        """DS: the state saved and loaded again at once, here and when replayed. melonDS's recompiler starts again
        after a load: a game continued from a load does not run exactly as one that was not stopped. A replay's
        jumps start from these points (their keyframes), where the recording itself went through a load."""
        emu.load_bytes(emu.save_bytes())
        self.event("R")

    def autosaved(self):
        self.event("A")
        self.f.flush()
        if time.time() - self.meta_t > 20:
            self.write_meta()

    def write_meta(self):
        self.meta_t = time.time()
        self.m.update(sessions=self.n, frames=self.before[0] + self.frame,
                      ms=self.before[1] + int((time.time() - self.t0) * 1000),
                      updated=time.strftime("%Y-%m-%d %H:%M:%S"))
        (self.dir / "meta.json").write_text(json.dumps(self.m), encoding="utf-8")

    def close(self):
        """The emulator stops (its autosave is written): the session is complete."""
        if self.f is None:
            return
        self.write_meta()
        self.f.close()
        self.f = None
        self.close_open_logs()


def state_bytes(d, name):
    return zlib.decompress((Path(d) / name).read_bytes())


def session_battery(d, n):
    """The cartridge battery session n started with (None: not kept, a recording made before 1.3.0)."""
    try:
        return zlib.decompress((Path(d) / f"{n:04d}.sav.z").read_bytes())
    except (OSError, zlib.error):
        return None
