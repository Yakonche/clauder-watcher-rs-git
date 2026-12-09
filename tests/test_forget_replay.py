"""Deleting a recording (the menu's "Relectures" tab): journal.forget and the server's `forget` op."""
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import journal  # noqa: E402
import server  # noqa: E402


def recording(states):
    d = journal.folder(states)
    d.mkdir(parents=True)
    (d / "meta.json").write_text('{"v": 1}', encoding="utf-8")
    (d / "0001.log.gz").write_bytes(b"x")
    return d


class Forget(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)

    def test_forget_deletes_the_folder_and_stops_recording(self):
        states = self.root / "states" / "cristal"
        recording(states)
        (states / "autosave.state").write_bytes(b"s")
        journal.forget(states)
        self.assertFalse(journal.folder(states).exists())
        self.assertIsNone(journal.meta(states))
        self.assertFalse(journal.wanted(states))  # a game with a save is never recorded again
        journal.forget(states)  # nothing left: no error

    def fake(self, name, rp=None):
        j = journal.Journal(name, self.root / "states" / name)
        j.f = open(self.root / f"{name}.log", "a", encoding="utf-8")
        self.addCleanup(lambda: j.f and j.f.close())
        return types.SimpleNamespace(name=name, rp=rp, journal=j)

    def forget(self, g, game):
        with mock.patch.object(server, "ROOT", self.root):
            return server.Game.dash_forget(g, {"op": "forget", "game": game})

    def test_the_game_being_recorded_stops_first(self):
        d = recording(self.root / "states" / "cristal")
        g = self.fake("cristal")
        j = g.journal
        self.assertEqual(self.forget(g, "cristal"), {"ok": True})
        self.assertIsNone(g.journal)
        self.assertIsNone(j.f)
        self.assertFalse(d.exists())

    def test_another_game_only_loses_its_folder(self):
        d = recording(self.root / "states" / "firered")
        g = self.fake("cristal")
        self.assertEqual(self.forget(g, "firered"), {"ok": True})
        self.assertIsNotNone(g.journal)
        self.assertFalse(d.exists())

    def test_the_recording_played_again_is_refused(self):
        d = recording(self.root / "states" / "cristal")
        g = self.fake("cristal", rp=object())
        self.assertIn("REPLAY", self.forget(g, "cristal")["error"])
        self.assertTrue(d.exists())

    def test_an_unknown_game_is_refused(self):
        g = self.fake("cristal")
        self.assertIn("FORGET", self.forget(g, "../x")["error"])

    def test_forget_is_answered_at_once(self):
        self.assertIn("forget", server.DASH_OPS)


if __name__ == "__main__":
    unittest.main()
