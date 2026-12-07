"""The Pokédex's forms (forms.py): each generation's records decoded from bytes laid out as the games write them,
the letters of Unown, the forms' names per game, and the peek's "forms" (records + the team's and boxes' forms).
Offline, no ROM.

python -m unittest test_forms   (from src\\)"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import forms   # noqa: E402
from ds_common import form_of   # noqa: E402


def seen_bit(d, at, n):
    """Set the Pokédex flag of species n in the array at `at` of bytearray d."""
    d[at + (n - 1) // 8] |= 1 << ((n - 1) % 8)


class FakeReader:
    def __init__(self, family=None):
        self.family = family


class FakeGame:
    def __init__(self, gen, name, family=None):
        self.gen, self.name, self.r = gen, name, FakeReader(family)


class LettersTest(unittest.TestCase):
    def test_gen2(self):
        self.assertEqual(forms.unown_gen2(0x0000), 1)     # A
        self.assertEqual(forms.unown_gen2(0xFFFF), 26)    # Z
        self.assertEqual(forms.gen2_form(201, 0xFFFF), {"form": 25})
        self.assertEqual(forms.gen2_form(25, 0xFFFF), {})

    def test_gen3(self):
        self.assertEqual(forms.unown_gen3(0), 0)
        self.assertEqual(forms.unown_gen3(0x03030303), 255 % 28)   # (? is 27)
        self.assertEqual(forms.unown_gen3(0x00000001), 1)
        self.assertEqual(forms.gen3_form("emerald", 201, 1), {"form": 1})
        self.assertEqual(forms.gen3_form("firered", 386, 0), {"form": 1})   # (FireRed: Attack Forme)
        self.assertEqual(forms.gen3_form("ultraviolet", 386, 0), {})       # (not known)
        self.assertEqual(forms.gen3_form("ruby", 25, 0), {})

    def test_ds_form_byte(self):
        self.assertEqual(form_of({"fateful_gender_form": (5 << 3) | 2}), 5)
        self.assertEqual(form_of({"fateful_gender_form": 4}), 0)


class RecordsTest(unittest.TestCase):
    def test_gen2(self):
        dex = bytes([3, 1, 26, 0] + [0] * 22)
        self.assertEqual(forms.decode_gen2(dex, 5), {201: {"seen": [4, 2, 0, 25], "caught": [2, 0, 25]}})
        self.assertEqual(forms.decode_gen2(bytes(26), 0), {})
        self.assertEqual(forms.decode_gen2(bytes(26), 1), {201: {"seen": [0], "caught": []}})

    def test_gen3(self):
        seen = bytearray(52)
        self.assertEqual(forms.decode_gen3(bytes(seen), 1, 3), {})
        seen_bit(seen, 0, 201)
        seen_bit(seen, 0, 386)
        self.assertEqual(forms.decode_gen3(bytes(seen), 0x03030303, 3), {201: {"seen": [3]}, 386: {"seen": [3]}})
        self.assertEqual(forms.decode_gen3(bytes(seen), 0, None), {201: {"seen": [0]}})

    def blank4(self, family):
        """A Pokédex as the game starts it (pokeplatinum Pokedex_Init: the form records all ones)."""
        d = bytearray(forms.DEX4[family].size)
        d[0x43] = d[0x83] = 0xFF
        for at in range(0x108, 0x128):
            d[at] = 0xFF
        if family == "pt":
            d[0x31C:0x322] = b"\xFF" * 6
        if family == "hgss":
            d[0x128:0x144] = b"\xFF" * 28
            d[0x338:0x33F] = b"\xFF" * 7
        return d

    def test_gen4_platinum(self):
        # the research catches (Platinum): a Trash Cloak Burmy, a Defense Forme Deoxys, a West Sea Shellos, an
        # Origin Forme Giratina (its byte left at 0xFF), Rotom Heat then Wash
        d = self.blank4("pt")
        self.assertEqual(forms.decode_gen4(bytes(d), "pt"), {})   # (nothing seen: the 0xFF bytes say nothing)
        for n in (412, 386, 422, 487, 479, 201):
            seen_bit(d, 0x44, n)
        d[0x10A] = 0xFE                    # Burmy: slot 0 = 2, the rest empty
        d[0x43], d[0x83] = 0xF2, 0xFF      # Deoxys: slot 0 = 2
        d[0x108] = 0xFC                    # Shellos: West Sea in both slots
        d[0x31C:0x320] = (0xFFFFFFFF & ~0x3F | 1 | 2 << 3).to_bytes(4, "little")
        d[0x10C:0x10F] = bytes([7, 0, 27])
        got = forms.decode_gen4(bytes(d), "pt")
        self.assertEqual(got, {412: {"seen": [2]}, 386: {"seen": [2]}, 422: {"seen": [0]}, 487: {"seen": [1]},
                               479: {"seen": [1, 2]}, 201: {"seen": [7, 0, 27]}})

    def test_gen4_two_forms(self):
        d = self.blank4("pt")
        seen_bit(d, 0x44, 423)
        d[0x109] = 0xFE                    # Gastrodon: West first, then East
        self.assertEqual(forms.decode_gen4(bytes(d), "pt"), {423: {"seen": [0, 1]}})

    def test_gen4_hgss(self):
        d = self.blank4("hgss")
        for n in (172, 201):
            seen_bit(d, 0x44, n)
        d[0x33E] = 0b11_11_10_01           # Pichu: female, then Spiky-eared (the other slots empty)
        d[0x10C:0x10E] = bytes([3, 4])
        d[0x128] = 4
        got = forms.decode_gen4(bytes(d), "hgss")
        self.assertEqual(got[172], {"seen": [0, 1]})
        self.assertEqual(got[201], {"seen": [3, 4], "caught": [4]})

    def test_gen4_dp(self):
        d = self.blank4("dp")
        seen_bit(d, 0x44, 479)             # (Rotom: no forms recorded in Diamond / Pearl)
        self.assertEqual(forms.decode_gen4(bytes(d), "dp"), {})

    def test_gen5(self):
        d = bytearray(forms.DEX5["b2w2"].size)
        d[0x2FC + 9] = 0x40                # B2: Therian Thundurus seen
        d[0x2FC + 11 + 9] = 0x10           # B2: Resolute Keldeo seen shiny
        d[0x2FC] = 0x05                    # Unown A and C seen
        got = forms.decode_gen5(bytes(d), "b2w2")
        self.assertEqual(got, {642: {"seen": [1], "shiny": []}, 647: {"seen": [1], "shiny": [1]},
                               201: {"seen": [0, 2], "shiny": []}})
        self.assertEqual(forms.decode_gen5(bytes(forms.DEX5["bw"].size), "bw"), {})


class NamesTest(unittest.TestCase):
    def test_tables(self):
        self.assertEqual(forms.species_of(1, "red"), {})
        g2 = forms.species_of(2, "crystal")
        self.assertEqual(list(g2), [201])
        self.assertEqual(len(g2[201]), 26)
        self.assertEqual(len(forms.species_of(3, "emerald")[201]), 28)
        self.assertNotIn(386, forms.species_of(3, "ultraviolet"))
        self.assertNotIn(386, forms.species_of(3, "vertfeuille"))   # (one Deoxys form per Gen 3 game)
        dp, pt, hg = (forms.species_of(4, "x", f) for f in ("dp", "pt", "hgss"))
        self.assertNotIn(479, dp)
        self.assertIn(479, pt)
        self.assertEqual(hg[172][1], ("Troizépi", "Spiky-eared"))
        self.assertEqual(len(pt[493]), 18)
        bw, b2 = forms.species_of(5, "x", "bw"), forms.species_of(5, "x", "b2w2")
        self.assertEqual(len(bw[493]), 17)
        self.assertNotIn(646, bw)
        self.assertEqual(len(b2[646]), 3)
        self.assertEqual(len(b2[649]), 5)
        for t in (dp, pt, hg, bw, b2):
            for n, names in t.items():
                self.assertTrue(all(len(p) == 2 and all(p) for p in names), n)

    def test_gen5_bits_fit(self):
        for fam, table in (("bw", forms.G5_FIRST), ("b2w2", forms.G5_FIRST_B2W2)):
            last = max(first + count for first, count in table.values())
            self.assertLessEqual(last, 8 * forms.FORM_LEN[fam])
            self.assertTrue(all(len(forms.NAMES.get(n) or forms.UNOWN_LETTERS) == count
                                for n, (_, count) in table.items() if n != 201), fam)

    def test_dex4_offsets(self):
        # pokeplatinum: recordedLanguages[MAX_SPECIES + 1] after the Unown order, 4 flags, then the u32 (aligned);
        # pokeheartgold: + unownCaughtOrder[28], caughtLanguages[ROUND_UP(493, 4)]
        self.assertEqual(forms.DEX4["pt"].offset("rotom"), 0x10C + 28 + 494 + 4 + 2)
        self.assertEqual(forms.DEX4["hgss"].offset("rotom"), 0x10C + 28 + 28 + 496 + 4)
        self.assertEqual(forms.DEX4["hgss"].offset("pichu"), forms.DEX4["hgss"].offset("rotom") + 6)

    def test_json_names(self):
        got = forms.names(FakeGame(2, "crystal"))
        self.assertEqual(got["201"][0], ["A", "A"])
        self.assertEqual(len(got["201"]), 26)


class PeekTest(unittest.TestCase):
    def test_merge(self):
        species = forms.species_of(4, "platinum", "pt")
        got = {201: {"seen": [7, 0], "caught": []}, 479: {"seen": [1]}, 25: {"seen": [0]}}
        had = forms.rows_of([{"dex": 201, "form": 7}, {"dex": 479, "form": 2, "shiny": True},
                             {"dex": 25, "form": 0}, {"dex": 201, "form": 3, "egg": True}])
        had |= {(201, 0, False), (493, 10, True)}
        self.assertEqual(forms.merge(species, got, had), {
            "201": {"seen": [7, 0], "have": [0, 7]},
            "479": {"seen": [1], "have": [2], "have_shiny": [2]},
            "493": {"have": [10], "have_shiny": [10]}})

    def test_gen3_rows_without_form(self):
        species = forms.species_of(3, "ruby")
        got = forms.merge(species, {}, forms.rows_of([{"dex": 386}, {"dex": 201, "form": 4}]))
        self.assertEqual(got, {"201": {"have": [4]}})   # (Gen 3 Deoxys: no forms listed)

    def test_peek_never_raises(self):
        class Broken:
            gen, name = 4, "broken-forms-test"
            r = None   # (no reader: family unknown, nothing read)
        self.assertEqual(forms.peek(Broken(), [], set()), {})
        g = FakeGame(1, "red-forms-test")
        self.assertEqual(forms.peek(g, [{"dex": 1}], set()), {})


if __name__ == "__main__":
    unittest.main()
