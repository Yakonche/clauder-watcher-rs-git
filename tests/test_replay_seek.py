"""A replay's jumps (replay.py): the keyframes on disk, the point a jump starts from, and determinism: a jump
through a keyframe or a session's start lands on the very memory the recording had at that frame (Game Boy,
GBA with its battery outside the states, DS). The emulator tests need the ROMs (rom\\), else they are skipped."""
import hashlib
import random
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import games  # noqa: E402
import journal  # noqa: E402
import replay  # noqa: E402

EPOCH = 1_800_000_000.0


def write_log(path, lines):
    path.write_text("".join(f"{a} {b} {c} {d}".rstrip() + "\n" for a, b, c, d in lines), encoding="utf-8")


class KeysTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        patch = mock.patch.object(replay, "KEYS", self.root / "keys")
        patch.start()
        self.addCleanup(patch.stop)
        (self.root / "keys").mkdir()
        self.rec = self.root / "rec"
        self.rec.mkdir()
        write_log(self.rec / "0001.log", [(0, 0, "S", "1"), (0, 0, "K", ""), (9000, 5, "A", "")])
        write_log(self.rec / "0002.log", [(0, 0, "S", "2"), (0, 0, "K", "0002-0.state.z"), (5000, 5, "A", "")])
        self.logs = journal.session_logs(self.rec)

    def test_write_read_and_validity(self):
        k = replay.Keys("cristal", {"created": "x"}, self.logs)
        hdr = {"si": 0, "f": 3600, "ei": 2, "t0": 1, "held": ["a"], "touch": None, "clock": [1.0, 3600]}
        k.write(3600, "0001-%d" % self.logs[0][1].stat().st_size, (hdr, b"state" * 100, b"\x01\x02"))
        self.assertEqual(k.frames(fresh=True), [3600])
        h, state, sram = k.read(3600)
        self.assertEqual((h["f"], h["held"], state, sram), (3600, ["a"], b"state" * 100, b"\x01\x02"))
        # the session's log changed (a cut session closed later): its keyframes no longer count
        write_log(self.rec / "0001.log", [(0, 0, "S", "1"), (0, 0, "K", ""), (800, 5, "A", "")])
        self.assertEqual(replay.Keys("cristal", {"created": "x"}, journal.session_logs(self.rec)).frames(), [])
        # another recording of that game (created again): everything thrown away
        k = replay.Keys("cristal", {"created": "x"}, self.logs)
        k.write(7200, "0001-%d" % self.logs[0][1].stat().st_size, (hdr, b"s", None))
        self.assertEqual(replay.Keys("cristal", {"created": "y"}, self.logs).frames(fresh=True), [])

    def test_only_the_last_games_are_kept(self):
        for i, name in enumerate(("red", "blue", "gold", "cristal")):
            replay.Keys(name, {}, self.logs)
            time.sleep(0.02)
            self.assertTrue((self.root / "keys" / name).exists(), i)
        left = sorted(p.name for p in (self.root / "keys").iterdir())
        self.assertEqual(left, ["blue", "cristal", "gold"])

    def test_start_point(self):
        t = replay.Track.__new__(replay.Replay)
        replay.Track.__init__(t, "cristal", self.rec)
        t.keys = types.SimpleNamespace(frames=lambda fresh=False: [3600, 7200])
        t.boot = ("boot", b"", None)
        self.assertEqual((t.lens, t.starts, t.total), ([9000, 5000], [0, 9000], 14000))
        t.open_session(0)
        t.frame = 100
        self.assertEqual(t.start_point(50), (0, ("start", 0)))          # back: the power on
        self.assertEqual(t.start_point(3000), (100, "here"))            # ahead, no keyframe on the way
        self.assertEqual(t.start_point(8000), (7200, "key"))
        self.assertEqual(t.start_point(9500), (9000, ("start", 1)))    # the next session's first state
        t.frame = 8000
        self.assertEqual(t.start_point(8500), (8000, "here"))
        # a GBA session starts only with its battery (kept since 1.3.0)
        t.gba = True
        self.assertEqual(t.start_point(9500), (8000, "here"))
        (self.rec / "0002.sav.z").write_bytes(__import__("zlib").compress(b"bat"))
        t.batteries.clear()
        self.assertEqual(t.start_point(9500), (9000, ("start", 1)))


def ram(e, platform):
    if platform == "nds":
        return hashlib.sha1(e.read(0x02000000, 0x400000)).hexdigest()
    if platform == "gba":
        return hashlib.sha1(e.read(0x02000000, 0x40000) + e.read(0x03000000, 0x8000)).hexdigest()
    return hashlib.sha1(e.read(0x8000, 0x8000)).hexdigest()   # (video and work RAM, the cartridge's, the CPU's)


class Determinism:
    """A recording of two sessions made here (buttons at random frames, an autosave, the next session from it),
    then played: frame by frame (the reference), as fast as possible with keyframes, from a keyframe, from the
    second session's start. The memory must be the same at the frames compared."""
    NAME, LEN, EVERY = "", 0, 0

    def setUp(self):
        if not games.rom_path(self.NAME).exists():
            self.skipTest(f"no ROM for {self.NAME}")
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        patch = mock.patch.object(replay, "KEYS", self.root / "keys")
        patch.start()
        self.addCleanup(patch.stop)
        (self.root / "keys").mkdir()
        self.platform = games.GAMES[self.NAME]["platform"]

    def record(self, e, states):
        rnd = random.Random(7)
        j = journal.Journal(self.NAME, states)
        battery = self.root / "battery.sav"
        autosave = states / "autosave.state"
        buttons = sorted(e.buttons)
        saved = None
        for session, epoch in enumerate((EPOCH, EPOCH + 3600)):
            if session:
                if getattr(e, "sram", None) is not None:
                    battery.write_bytes(bytes(e.sram))
                if getattr(e, "clock", None):
                    e.clock.base, e.clock.frames = epoch, 0
                e.load_bytes(autosave.read_bytes())
            j.start(autosave, battery if session else None, epoch)
            held = set()
            for _ in range(self.LEN):
                if rnd.random() < 0.08:
                    b = rnd.choice(buttons)
                    if b in held:
                        e.release(b)
                        held.discard(b)
                        j.event("U", b)
                    else:
                        e.press(b)
                        held.add(b)
                        j.event("D", b)
                e.tick(1)
                j.frame += 1
                if session == 0 and j.frame == 200:
                    saved = e.save_bytes()     # (a state the game saves, loaded again in the next session)
                if session == 1 and j.frame == self.LEN // 2:
                    e.load_bytes(saved)
                    j.state_loaded(saved)
                if self.platform == "nds" and j.frame % self.EVERY == 0:
                    j.reloaded(e)   # (as the game does every journal.RELOAD_EVERY frames)
            for b in held:
                e.release(b)
                j.event("U", b)
            e.save_state(autosave)
            j.autosaved()
            j.close()
        return journal.folder(states)

    def check(self, t, e, marks, boot):
        # the reference: frame by frame, as a replay at normal speed
        t.boot = boot
        t.jump_to_session(0)
        ref = {}
        while not t.ended and t.pos() < marks[-1] + 1:
            t.fire_due()
            if t.ei >= len(t.events):
                t.next_session()
                continue
            e.tick(1)
            t.frame += 1
            if t.pos() in marks:
                ref[t.pos()] = ram(e, self.platform)
        self.assertEqual(sorted(ref), marks)
        # as fast as possible, writing keyframes (the indexer)
        k = replay.Keys(self.NAME, {}, t.logs)
        t.jump_to_session(0)
        written = []
        for m in marks:
            t.run_fast(m, key=lambda tr: (k.write(tr.pos(), tr.tag(), tr.snapshot()), written.append(tr.pos())))
            self.assertEqual(ram(e, self.platform), ref[m], f"fast run, frame {m}")
        self.assertIn(self.EVERY, written)
        # the slider's picture of a keyframe (the indexer's): a small WebP the window decodes
        ix = types.SimpleNamespace(emu=e, look=None)
        webp = replay.Indexer.thumb(ix)
        self.assertTrue(webp.startswith(b"RIFF") and webp[8:12] == b"WEBP" and len(webp) < 40000, len(webp))
        k.write_thumb(self.EVERY, "x", webp)
        self.assertTrue((k.dir / f"{self.EVERY:011d}-x.webp").exists())
        # from a keyframe, after having gone elsewhere (another button held, the end of the recording)
        t.run_fast(t.total)
        t.restore(k.read(self.EVERY))
        t.run_fast(marks[0])
        self.assertEqual(ram(e, self.platform), ref[marks[0]], "from a keyframe")
        # from the second session's first state (a GBA: with that session's battery)
        t.jump_to_session(0)
        t.run_fast(self.EVERY + 3)
        t.jump_to_session(1)
        t.run_fast(marks[2])
        self.assertEqual(ram(e, self.platform), ref[marks[2]], "from the second session's start")
        # from the state the game loaded in the middle of the second session (not a GBA: its battery)
        if self.platform != "gba":
            self.assertEqual([x[0] for x in t.loads], [self.LEN + self.LEN // 2])
            t.jump_to_session(0)
            t.run_fast(self.EVERY + 3)
            t.jump_to_load(*t.loads[0][1:])
            t.run_fast(marks[3])
            self.assertEqual(ram(e, self.platform), ref[marks[3]], "from a state loaded mid-session")
        else:
            self.assertEqual(t.loads, [])
        # back to the very start (the power on), then forward again
        t.jump_to_session(0)
        t.run_fast(marks[1])
        self.assertEqual(ram(e, self.platform), ref[marks[1]], "from the power on")


class GameBoy(Determinism, unittest.TestCase):
    NAME, LEN, EVERY = "cristal", 3000, 1000

    def test_jumps_land_on_the_recorded_frame(self):
        self.run_platform()

    def run_platform(self):
        import emu
        states = self.root / "states" / self.NAME
        states.mkdir(parents=True)
        rom = replay.rom_copy(self.NAME, self.root / "romcopy", self.root / "none")
        e = emu.create(self.NAME, window=False, rom=rom, clock=EPOCH)
        self.addCleanup(e.stop, False)
        probe = replay.Track(self.NAME, self.root)   # (no sessions: only to take the power on's snapshot)
        probe.emu = e
        boot = probe.snapshot()
        rec = self.record(e, states)
        t = replay.Track(self.NAME, rec)
        t.emu, t.every = e, self.EVERY
        self.assertEqual((len(t.logs), t.total), (2, 2 * self.LEN))
        if self.platform == "gba":   # (its states do not hold the battery: the recording keeps each session's)
            self.assertTrue((rec / "0002.sav.z").exists())
        marks = [self.EVERY + 37, self.LEN + 5, self.LEN + self.EVERY + 11, 2 * self.LEN - 1]
        self.check(t, e, marks, boot)


class Gba(GameBoy):
    NAME, LEN, EVERY = "rubis", 2400, 800


class DmgLook(unittest.TestCase):
    def test_a_game_boy_game_is_coloured_as_in_the_window(self):
        if not games.rom_path("rouge").exists():
            self.skipTest("no ROM for rouge")
        import emu
        e = emu.create("rouge", window=False, clock=EPOCH)
        self.addCleanup(e.stop, False)
        e.tick(400)
        rgb = replay.look("rouge", e).rgb()
        self.assertEqual(rgb.shape, (144, 160, 3))
        self.assertTrue((rgb[:, :, 0] != rgb[:, :, 2]).any())   # (not grey)


class Ds(GameBoy):
    NAME, LEN, EVERY = "diamant", 900, 300


if __name__ == "__main__":
    unittest.main()
