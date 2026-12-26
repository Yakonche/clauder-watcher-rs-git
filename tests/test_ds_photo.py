"""The DS minimap's photographed colours (ds_photo) and the gaps filled between them (ds_map.photo_gaps)."""
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import ds_map  # noqa: E402
import ds_photo  # noqa: E402

# Platinum's camera in Jubilife City (read from RAM, the player at (173, 771)): sin / cos of half the field of view,
# aspect, near, far, position, target (fx32)
CAM = np.array([576, 4055, 0x1555, 0x96000, 0x384000, 0xAD8000, 0x25B821, 0x318EE7A, 0xAD8000, 0x20000, 0x3038000],
               np.float64)
ME = (173, 771)


def project(tx, tz):
    """Screen pixel of the middle of tile (tx, tz), at the target's height (forward projection, by hand)."""
    pos, tgt = CAM[5:8] / 4096, CAM[8:11] / 4096
    p = np.array([tx * 16 + 8, tgt[1], tz * 16 + 8])
    fwd = (tgt - pos) / np.linalg.norm(tgt - pos)
    right = np.cross(fwd, [0, 1, 0])
    right /= np.linalg.norm(right)
    up = np.cross(right, fwd)
    v = p - pos
    t = CAM[0] / CAM[1]
    return 128 + 128 * (v @ right) / ((v @ fwd) * t * CAM[2] / 4096), 96 - 96 * (v @ up) / ((v @ fwd) * t)


class GroundTest(unittest.TestCase):
    def test_pixels_land_on_their_tiles(self):
        tx, tz, far = ds_photo.ground(CAM, 192, 256)
        for dx, dz in ((0, 0), (-5, 3), (6, -5), (-7, -4), (4, 4)):
            x, y = project(ME[0] + dx, ME[1] + dz)
            self.assertTrue(0 <= x < 256 and 0 <= y < 192, (dx, dz, x, y))
            self.assertEqual((tx[int(y), int(x)], tz[int(y), int(x)]), (ME[0] + dx, ME[1] + dz))
            self.assertLess(far[int(y), int(x)], 0.1)
        # (the player in the middle of the screen, a little above it)
        x, y = project(*ME)
        self.assertAlmostEqual(x, 128, delta=1)
        self.assertTrue(80 < y < 100, y)


class PhotosTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.old = ds_photo.FOLDER
        ds_photo.FOLDER = self.tmp

    def tearDown(self):
        ds_photo.FOLDER = self.old
        shutil.rmtree(self.tmp, ignore_errors=True)

    @staticmethod
    def picture(colour_of):
        """The top screen painted tile by tile: colour_of(x, z) -> (r, g, b)."""
        tx, tz, _ = ds_photo.ground(CAM, 192, 256)
        top = np.zeros((192, 256, 3), np.uint8)
        for y in range(192):
            for x in range(256):
                top[y, x] = colour_of(int(tx[y, x]), int(tz[y, x]))
        return top

    def test_take_keeps_each_tiles_colour(self):
        colour = lambda x, z: ((x * 37) % 256, (z * 53) % 256, (x + z) % 256)  # noqa: E731
        ph = ds_photo.Photos("platine")
        ph.take("m0", CAM, self.picture(colour), skip={ME, (ME[0], ME[1] - 1)})
        got = ph.colours("m0")
        self.assertGreater(len(got), 150)
        self.assertNotIn(ME, got)
        for (x, z), rgb in got.items():
            r, g, b = colour(x, z)
            self.assertEqual(rgb, r << 16 | g << 8 | b, (x, z))
        # written for the next session (at once the first time), read back the same
        ph.save("m0", now=True)
        self.assertEqual(ds_photo.Photos("platine").colours("m0"), got)

    def test_one_odd_picture_is_voted_out(self):
        ph = ds_photo.Photos("platine")
        grey = self.picture(lambda x, z: (90, 90, 90))
        odd = grey.copy()
        odd[:40, :90] = (250, 200, 0)   # (the place's name banner, top left)
        for top in (grey, odd, grey):
            ph.take("m0", CAM, top, skip=set())
        self.assertEqual(set(ph.colours("m0").values()), {0x5A5A5A})

    def test_screen_edge_frame_is_left_out(self):
        """Platinum's 1-pixel frame of the clear colour round the 3D picture: a tile cut by the screen's edge kept
        only those pixels (dark bands across the minimap); left out, and the grey kept before is dropped."""
        ph = ds_photo.Photos("platine")
        top = self.picture(lambda x, z: (90, 90, 90))
        top[0], top[-1], top[:, 0], top[:, -1] = (36, 36, 36), (36, 36, 36), (36, 36, 36), (36, 36, 36)
        ph.take("m0", CAM, top, skip=set())
        self.assertEqual(set(ph.colours("m0").values()), {0x5A5A5A})
        (self.tmp / "platine").mkdir(exist_ok=True)
        (self.tmp / "platine" / "m1.json").write_text("[[1,2,2368548],[3,4,2368548,5921370]]")
        self.assertEqual(ds_photo.Photos("platine").colours("m1"), {(3, 4): 0x5A5A5A})

    def test_median(self):
        self.assertEqual(ds_photo.median([0x102030]), 0x102030)
        self.assertEqual(ds_photo.median([0x000000, 0xFFFFFF, 0x808080]), 0x808080)


class Gen5CameraTest(unittest.TestCase):
    """White's camera (a Pokémon Center: aimed a tile ahead of the player at (7, 12)), found by its shape in the
    memory among look-alikes, its words put in Gen 4's order."""

    class Reader:
        gen = 5

        def __init__(self, mem):
            self.mem = mem

        def ram(self):
            return self.mem

    WORDS = [0x576, 0xF0A, 0x1555, 0, 0x1000, 0x400000, 0, 0x78000, 0x90778, 0x179AD2, 0, 0x1000, 0, 0x78000,
             0x18066, 0xB7197]

    def test_found_and_read(self):
        mem = np.zeros(0x10000, np.uint8)
        # (a look-alike first: the same shape, its target far from the player)
        far = list(self.WORDS)
        far[13] = 0x780000
        mem[0x100:0x100 + 64] = np.array(far, "<i4").view(np.uint8)
        mem[0x800:0x800 + 64] = np.array(self.WORDS, "<i4").view(np.uint8)
        r = self.Reader(mem)
        self.assertEqual(ds_photo.camera5(r, (7.5, 0.0, 12.5)), ds_photo.RAM0 + 0x800)
        cam = ds_photo.read_cam(r, ds_photo.RAM0 + 0x800)
        self.assertEqual(list(cam[5:8]), [0x78000, 0x90778, 0x179AD2])
        self.assertEqual(list(cam[8:11]), [0x78000, 0x18066, 0xB7197])
        # (the player under the camera's aim: his tile, the ground at his height)
        tx, tz, _ = ds_photo.ground(cam, 192, 256, gy=0.0)
        self.assertEqual((tx[128, 128], tz[128, 128]), (7, 12))   # (his feet on the screen)


class TrackTest(unittest.TestCase):
    """The camera followed frame by frame: the last LAG + 1 frames kept (a photo takes the one the picture shows),
    a jump of more than 2 tiles (a door) holding photos back SETTLE frames."""

    class Reader:
        gen, name = 4, "platine"

        def __init__(self):
            self.mem = np.zeros(0x1000, np.uint8)
            self.set(CAM)

        def set(self, words):
            self.mem[0x100:0x100 + 44] = np.array(words, "<i4").view(np.uint8)

        def ram(self):
            return self.mem

    def test_history_and_jump(self):
        r = self.Reader()
        ph = r._photos = ds_photo.Photos("platine")
        ph.cam_p = ds_photo.RAM0 + 0x100
        for k in range(5):   # (walking west: the target 1 unit a frame)
            w = CAM.copy()
            w[[5, 8]] -= 4096 * k
            r.set(w)
            ds_photo.track(r)
        self.assertEqual(len(ph.hist), ds_photo.LAG + 1)
        self.assertEqual(ph.hist[0][8], CAM[8] - 4096 * (4 - ds_photo.LAG))
        self.assertEqual(ph.since_jump, 5)
        w = CAM.copy()
        w[[7, 10]] += 4096 * 16 * 10   # (a door: 10 tiles away at once)
        r.set(w)
        ds_photo.track(r)
        self.assertEqual(ph.since_jump, 1)


class GapsTest(unittest.TestCase):
    def test_a_tile_never_seen_takes_its_neighbours_colour(self):
        rows = ["...", "...", "..."]
        colours = [[1] * 3 for _ in range(3)]
        photo = {(10 + x, 20 + y): 0x204060 for x in range(3) for y in range(3) if (x, y) != (1, 1)}
        ds_map.photo_gaps(photo, colours, rows, 10, 20)
        self.assertEqual(colours[1][1], 0x204060)
        # (outside the part shown or not loaded: left alone)
        colours = [[1] * 3 for _ in range(3)]
        ds_map.photo_gaps(photo, colours, ["...", ". .", "..."], 10, 20)
        self.assertEqual(colours[1][1], 1)


class VoidTest(unittest.TestCase):
    def test_the_part_shown_stops_at_the_black_void(self):
        """A room in a 12 x 12 piece, a gap in its bottom wall onto walkable tiles the top screen shows black (Lucio's
        room): the part shown is the room and the void's first row, not the whole piece."""
        import types
        grid = {(x, y): "." for x in range(12) for y in range(12)}
        for x in range(6):
            grid[(x, 0)] = grid[(x, 5)] = "#"
        for y in range(6):
            grid[(0, y)] = grid[(5, y)] = "#"
        grid[(2, 5)] = "."   # (the gap)
        photo = {(x, y): 0x504a8f for x in range(1, 5) for y in range(1, 5)}
        photo.update({(x, y): 0x000000 for x in range(12) for y in range(6, 8)})
        reader = types.SimpleNamespace(player_icon=lambda: None)
        args = (reader, "m", grid, (2, 2), [], lambda x, y: "", {}, "building")
        whole = ds_map.ds_full_map(*args)
        self.assertEqual((len(whole["rows"][0]), len(whole["rows"])), (12, 12))
        fm = ds_map.ds_full_map(*args, photo)
        self.assertEqual(fm["origin"], (0, 0))
        self.assertEqual((len(fm["rows"][0]), len(fm["rows"])), (6, 7))
        self.assertEqual(fm["colors"][6][2], 0)
        # (every tile known: the whole room, what is out of reach behind a wall too, no margin; another room, apart, not)
        grid[(8, 2)] = "."
        drawn = {p: 0x504a8f if p[0] < 9 and p[1] < 6 or p == (11, 11) else 0 for p in grid}
        fm = ds_map.ds_full_map(*args, drawn)
        self.assertEqual((fm["origin"], len(fm["rows"][0]), len(fm["rows"])), ((0, 0), 9, 6))


class FillerTest(unittest.TestCase):
    def test_overworld_filler_pieces_are_off_the_map(self):
        """Gen 4: the tiles of matrix 0's cells naming no map (Route 223's west band) leave the window's map."""
        import types
        import ram4_field
        fake = types.SimpleNamespace(
            headers=lambda: 0x100, H_SIZE=24, ram=lambda: None,
            map_header=types.SimpleNamespace(get=lambda mem, field, at: 0),   # (map_matrix 0: the overworld)
            matrix_maps=lambda mx: (2, 1, (0, 468)))
        land = ({}, 2, 0, 0)
        grid = {(5, 3): "#", (31, 0): "#", (32, 0): "~", (40, 9): "."}
        self.assertEqual(ram4_field.Gen4Field.no_filler(fake, grid, 468, land), {(32, 0): "~", (40, 9): "."})
        fake.map_header = types.SimpleNamespace(get=lambda mem, field, at: 7)   # (a building's matrix: untouched)
        self.assertEqual(ram4_field.Gen4Field.no_filler(fake, grid, 468, land), grid)


class LightTest(unittest.TestCase):
    """The hour's light: a photo of the night shown as by day (figures of the French Platinum's Route 212)."""
    NIGHT = (0x416B, (1897, -3600, -466), (0x41CE, 0x294A, 0x41CE, 0x2D08))
    NOON = (0x52D6, (-1934, -3548, -296), (0x3DEF, 0x2D69, 0x4210, 0x39CE))

    def setUp(self):
        self.old, self.tmp = ds_photo.FOLDER, Path(tempfile.mkdtemp())
        ds_photo.FOLDER = self.tmp
        self.night, self.noon = (ds_photo.pack(ds_photo.lit(*v, 0.866)) for v in (self.NIGHT, self.NOON))

    def tearDown(self):
        ds_photo.FOLDER = self.old
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_the_light_of_an_hour(self):
        self.assertEqual([self.night >> s & 63 for s in (36, 30, 24)], [37, 37, 55])
        self.assertEqual(self.noon, ds_photo.DAY)
        self.assertIsNone(ds_photo.lit(0x416B, (0, -9000, 0), self.NIGHT[2], 0.866))   # (not a direction)

    def test_the_whole_map_follows_the_hour(self):
        ph = ds_photo.Photos("platine")
        ph.lights["m0"] = self.night
        top = np.full((192, 256, 3), (74, 111, 110), np.uint8)
        ph.take("m0", CAM, top, set())
        by_night = dict(ph.colours("m0"))
        self.assertEqual(set(by_night.values()), {0x4A6F6E})
        ph.lights["m0"] = self.noon
        by_day = ph.colours("m0")
        self.assertEqual(by_day.keys(), by_night.keys())
        self.assertEqual(set(by_day.values()), {74 * 62 // 37 << 16 | 111 * 62 // 37 << 8 | 110 * 62 // 55})
        ph.save("m0", now=True)
        self.assertEqual(ds_photo.Photos("platine").colours("m0"), by_day)   # (the light is kept; not read yet: DAY)

    def test_a_whole_map_at_once_is_the_same(self):
        rng = np.random.default_rng(1)
        lights = [0, self.night, self.noon]
        tiles = {(i, 0): [int(v) | lights[int(k)] for v, k in zip(rng.integers(0, 1 << 24, n), rng.integers(0, 3, n))]
                 for i, n in enumerate(rng.integers(1, ds_photo.KEEP + 1, 300).tolist())}
        for light in lights:
            self.assertEqual(ds_photo.all_relit(tiles, light),
                             {k: ds_photo.median(ds_photo.relit(c, light)) for k, c in tiles.items()})

    def test_the_fog_is_taken_off(self):
        ph = ds_photo.Photos("platine")
        ph.lights["m0"] = self.noon
        top = np.full((192, 256, 3), (150, 150, 150), np.uint8)
        ph.take("m0", CAM, top, set(), fog=(np.array([200.0, 200.0, 200.0]), lambda x, z: 0.5))
        self.assertEqual(set(ph.colours("m0").values()), {0x646464})
        ph = ds_photo.Photos("platine")   # (too thick: as it is, its light unknown)
        ph.lights["m1"] = self.noon
        ph.take("m1", CAM, top, set(), fog=(np.array([200.0, 200.0, 200.0]), lambda x, z: 0.9))
        self.assertEqual({c >> 24 for v in ph.maps["m1"].values() for c in v}, {0})


if __name__ == "__main__":
    unittest.main()
