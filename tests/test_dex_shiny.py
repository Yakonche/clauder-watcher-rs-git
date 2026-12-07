"""The Pokédex tab's shiny flags (pokedex.shiny_mask): the species as the caught / seen flags' hex. Offline, no ROM.

python -m unittest test_dex_shiny   (from src\\)"""
import unittest

from pokedex import shiny_mask


class ShinyMaskTest(unittest.TestCase):
    def test_bits(self):
        dex = {"owned": "00" * 32}   # (Gen 2: 251 species, 32 bytes)
        got = bytes.fromhex(shiny_mask(dex, {130, 1, None, 0}))
        self.assertEqual(len(got), 32)
        self.assertEqual(int.from_bytes(got, "little"), (1 << 129) | 1)

    def test_out_of_range(self):
        self.assertEqual(shiny_mask({"owned": "0000"}, {17, 99}), "0000")
        self.assertEqual(shiny_mask({"owned": ""}, {1}), "")


if __name__ == "__main__":
    unittest.main()
