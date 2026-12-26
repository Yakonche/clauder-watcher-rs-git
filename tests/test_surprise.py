"""Messages nobody asked for (surprise.py): quoted in the answer of the command they interrupted."""
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import play4  # noqa: E402
import surprise  # noqa: E402

REPEL = "L’effet de Repousse\nse dissipe..."


def ds(busy=True, texts=(REPEL,), battle=False, on_map=True):
    """A DS game whose scene is running, the texts its next look finds."""
    r = types.SimpleNamespace(busy=lambda: r.now, on_map=lambda: on_map, in_battle=lambda: battle, now=busy)
    left = [list(texts)]
    r.look_texts = lambda: left.pop() if left else []
    return types.SimpleNamespace(r=r, gen=4, tick=lambda n: None)


class Quote(unittest.TestCase):
    def quote(self, g, op="goto", msg="une scène ou un dialogue a commencé (./g text), en 5,5", box=True):
        with mock.patch.object(play4, "box_open", lambda g: box), mock.patch.object(play4, "box_still", lambda g: None):
            return surprise.quote(g, op, msg)

    def test_a_ds_walk_stopped_by_a_message(self):
        self.assertTrue(self.quote(ds()).endswith("en 5,5 | lu : L’effet de Repousse se dissipe..."))
        self.assertIn("lu : ", self.quote(ds(), "walk", "2 pas, en 5,5"))   # (it came with the last step)

    def test_nothing_to_quote(self):
        for g in (ds(busy=False), ds(battle=True), ds(on_map=False), ds(texts=("Joliberges",))):
            self.assertEqual(self.quote(g, msg="arrivé en 5,5"), "arrivé en 5,5")
        self.assertEqual(self.quote(ds(), box=False, msg="x"), "x")         # (a scene without a text box)
        self.assertEqual(self.quote(ds(), "press", ""), "")
        self.assertEqual(self.quote(ds(), msg="déjà | lu : ça"), "déjà | lu : ça")

    def test_gen3_waits_for_the_print(self):
        g = types.SimpleNamespace(gen=3, waits=3, r=types.SimpleNamespace())

        def tick(n):
            g.waits -= 1
        g.tick, g.r.text_printing = tick, lambda: g.waits > 0
        g.note_text = lambda final=False: g.said.extend([] if g.waits > 0 or not final else ["L'effet de REPOUSSE", "se dissipe…"])
        self.assertEqual(surprise.quote(g, "walk", "interrupted by a dialogue after 2 steps"),
                         "interrupted by a dialogue after 2 steps | lu : L'effet de REPOUSSE se dissipe…")
        self.assertEqual(surprise.quote(g, "walk", "walked 2 steps"), "walked 2 steps")


class EarsTest(unittest.TestCase):
    def hear(self, keys, **more):
        """A press sequence: [(key, whether the message is open then)], 5 looks a key; what it answers."""
        g = ds(busy=False, **more)
        ears = surprise.Ears(g)
        for key, now in keys:
            ears.key(key)
            g.r.now = now
            for _ in range(5):
                ears.look()
        return ears.end("")

    def test_a_message_closed_by_the_next_keys(self):
        said = "un message est apparu pendant la marche | lu : L’effet de Repousse se dissipe..."
        self.assertEqual(self.hear([("left", False), ("right", True), ("b", False)]), said)
        self.assertEqual(self.hear([("left", False), ("right", True)]), said)

    def test_a_trainer_s_words_before_the_battle(self):
        self.assertIn("lu : Toi, là !", self.hear([("left", False), ("right", True), ("a", False)], battle=True,
                                                  texts=("Toi, là ! En garde !",)))

    def test_what_the_player_opened(self):
        self.assertEqual(self.hear([("up", False), ("a", True), ("b", False)]), "")

    def test_no_message(self):
        self.assertEqual(self.hear([("left", False), ("right", True)], texts=("Joliberges",)), "")
        self.assertEqual(self.hear([("left", False)]), "")


class Press(unittest.TestCase):
    def test_press_gives_its_answer(self):
        import opreg
        import server  # noqa: F401  (its ops)
        g = types.SimpleNamespace(run_seq=lambda seq: "un message | lu : " + seq)
        self.assertEqual(opreg.GAME.call(g, "press", {"op": "press", "seq": "a"}), "un message | lu : a")


if __name__ == "__main__":
    unittest.main()
