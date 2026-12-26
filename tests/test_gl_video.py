"""The DS's picture drawn by the graphics card (emu.NdsEmu): what the agent and the screen readers get from it."""
import unittest

import numpy as np

import emu
import games


class FakeGl:
    def __init__(self, px):
        self.px, self.reads = px, 0

    def read(self):
        self.reads += 1
        return self.px


def console(px, scale):
    e = emu.NdsEmu.__new__(emu.NdsEmu)   # (no core: only the picture's side)
    e.gl, e.scale, e.count, e._read = FakeGl(px), scale, 0, (-1, None)
    return e


class Picture(unittest.TestCase):
    def setUp(self):
        six = np.random.default_rng(1).integers(0, 64, (384, 256, 3), dtype=np.uint8)
        self.soft = (six << 2) | (six >> 4)   # (the core's own renderer: 6 bits a channel)
        self.gl = six << 2                    # (the graphics card's: the low bits empty)

    def test_the_agent_gets_the_console_s_picture_at_every_scale(self):
        for k in range(1, games.HD_MAX + 1):
            d = max(k, 3) if k == 1 else k   # (never drawn at 1: see NdsEmu.drawn)
            e = console(self.gl.repeat(d, 0).repeat(d, 1), k)
            self.assertEqual(e.drawn, d)
            self.assertEqual(e.picture().shape, (384 * k, 256 * k, 3))
            np.testing.assert_array_equal(e.frame(), self.soft)

    def test_the_picture_is_read_once_a_frame(self):
        e = console(self.gl.repeat(3, 0).repeat(3, 1), 1)
        e.picture(), e.frame(), e.picture()
        self.assertEqual(e.gl.reads, 1)
        e.count += 1
        e.picture()
        self.assertEqual(e.gl.reads, 2)

    def test_the_cracks_program_is_changed_on_its_way(self):
        import ctypes
        import gl_video
        got = []
        kind = ctypes.WINFUNCTYPE(None, ctypes.c_uint, ctypes.c_int, ctypes.POINTER(ctypes.c_char_p), ctypes.POINTER(ctypes.c_int))
        card = kind(lambda shader, n, s, sizes: got.append(b"".join(s[i] for i in range(n))))
        v = gl_video.GlVideo.__new__(gl_video.GlVideo)
        v.filled, v._source = False, None
        send = kind(v.shader_source(ctypes.cast(card, ctypes.c_void_p).value))
        send(1, 1, (ctypes.c_char_p * 1)(b"void main() {}xx"), (ctypes.c_int * 1)(14))
        self.assertEqual((got[-1], v.filled), (b"void main() {}", False))
        send(1, 2, (ctypes.c_char_p * 2)(b"bool uEnable3D;\n", gl_video.CRACK), None)
        self.assertTrue(v.filled)
        self.assertIn(b"if (l.a > 0 && r.a > 0) return l;", got[-1])
        dll = emu.NdsEmu.CORE
        if dll.exists():   # (the program to change is in the core we ship, word for word)
            self.assertEqual(dll.read_bytes().count(gl_video.CRACK), 1)

    def test_a_large_picture_says_which_way_its_rows_go(self):
        import io
        import types
        import server
        for up in (True, False):
            card = types.SimpleNamespace(size=(1024, 1536), read_into=lambda buf, at, up=up: up)
            me = types.SimpleNamespace(nds=True, frames=8, publish_bars=lambda: None, shm=io.BytesIO(), emu=types.SimpleNamespace(gl=card, scale=4))
            next(c for c in vars(server).values() if isinstance(c, type) and "publish" in vars(c)).publish(me)
            _, count, w, h = games.FRAME_HEADER.unpack(me.shm.getvalue())
            self.assertEqual((count, w, h & 0x7fff, bool(h & 0x8000)), (8, 1024, 1536, up))

    def test_the_largest_picture_fits_the_window_s_buffer(self):
        self.assertEqual(games.FRAME_BARS - games.FRAME_HEADER.size, 256 * 384 * 3 * games.HD_MAX ** 2)
        rust = (games.ROOT / "watcher" / "src" / "sys.rs") if hasattr(games, "ROOT") else None
        if rust and rust.exists():   # (the window's own copy of the number: the two must be the same)
            self.assertIn(f"HD_MAX: usize = {games.HD_MAX};", rust.read_text(encoding="utf-8"))
            self.assertIn(f"BARS_MAX: usize = {games.BARS_MAX};", rust.read_text(encoding="utf-8"))

    def test_the_hp_the_game_s_bars_show_go_with_the_picture(self):
        import mmap
        import types
        import server
        shm = mmap.mmap(-1, games.FRAME_SIZE)
        me = types.SimpleNamespace(shm=shm, r=types.SimpleNamespace(hp_bars=lambda: [("player", 2, 301), ("enemy", 0, 7)]))
        send = next(c for c in vars(server).values() if isinstance(c, type) and "publish_bars" in vars(c)).publish_bars

        def written():
            raw = shm[games.FRAME_BARS:games.FRAME_SIZE]
            return [b for b in games.BAR.iter_unpack(raw) if b[0]]
        send(me)
        self.assertEqual(written(), [(1, 2, 301), (2, 0, 7)])
        me.r.hp_bars = lambda: 1 / 0   # (memory being rewritten: no bar rather than the last ones)
        send(me)
        self.assertEqual(written(), [])
        me.r = types.SimpleNamespace()   # (a game not read in memory)
        send(me)
        self.assertEqual(written(), [])


if __name__ == "__main__":
    unittest.main()
