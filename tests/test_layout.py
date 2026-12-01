"""Declared memory structures (src/layout.py)."""
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from layout import Layout  # noqa: E402

MON = Layout("test_mon", 12,
             ("species", 0), ("moves", 1, "u8", 4), ("exp", 5, "u24be"), ("hp", 8, "u16be"), ("ot", 10, "u16"))
DATA = bytes([156, 1, 2, 3, 4, 0x01, 0x02, 0x03, 0x00, 0x40, 0x34, 0x12])


class LayoutTests(unittest.TestCase):
    def test_read_every_field(self):
        self.assertEqual(MON.read(DATA), {"species": 156, "moves": [1, 2, 3, 4], "exp": 0x010203, "hp": 64,
                                          "ot": 0x1234})

    def test_base_and_buffers(self):
        padded = bytes(3) + DATA
        for buf in (padded, bytearray(padded), memoryview(padded), np.frombuffer(padded, np.uint8)):
            self.assertEqual(MON.read(buf, base=3)["hp"], 64)

    def test_get_and_offset(self):
        self.assertEqual(MON.get(DATA, "exp"), 0x010203)
        self.assertEqual(MON.offset("hp"), 8)

    def test_signed_little_endian_and_bytes(self):
        lay = Layout("t", 6, ("x", 0, "s16"), ("raw", 2, "bytes", 4))
        self.assertEqual(lay.read(b"\xff\xff" + b"abcd"), {"x": -1, "raw": b"abcd"})

    def test_fast_path_and_its_fallback(self):
        lay = Layout("t", 10, ("a", 0, "u16"), ("b", 4, "s32"), ("c", 8, "u8", 2))
        self.assertIsNotNone(lay._struct)
        data = bytes(range(1, 11))
        slow = {n: f.decode(data, 0) for n, f in lay.fields.items()}
        self.assertEqual(lay.read(data), slow)
        self.assertEqual(lay.read(np.frombuffer(data, np.uint8)), slow)
        self.assertEqual(lay.read_array(data * 3, 3), [slow] * 3)
        self.assertEqual(lay.get(data, "b"), slow["b"])
        # too short for the whole structure but not for its first field: the field-by-field path, as before
        self.assertEqual(lay.get(data[:2], "a"), slow["a"])
        with self.assertRaises(Exception):
            lay.read(data[:2])
        self.assertIsNone(MON._struct)   # (big-endian fields: field by field)

    def test_bad_declarations(self):
        with self.assertRaises(ValueError):
            Layout("t", 2, ("x", 1, "u16"))      # past the end
        with self.assertRaises(ValueError):
            Layout("t", 2, ("x", 0, "u12"))      # unknown kind


if __name__ == "__main__":
    unittest.main()
