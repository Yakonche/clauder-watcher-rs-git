"""The agents' command line (`./g op args`, src/play.py `parse`) -> the server's command.

    .venv\\Scripts\\python -m unittest discover tests
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import play  # noqa: E402


class Parse(unittest.TestCase):
    def test_free_text_ops(self):
        self.assertEqual(play.parse("press", ["a", "wait30", "b"]), {"op": "press", "seq": "a wait30 b"})
        self.assertEqual(play.parse("catch", ["super", "ball"]), {"op": "catch", "ball": "super ball"})
        self.assertEqual(play.parse("catch", []), {"op": "catch"})            # no ball: catch picks one
        self.assertEqual(play.parse("box", []), {"op": "box", "arg": ""})      # always sent

    def test_numbers(self):
        self.assertEqual(play.parse("goto", ["10", "-4"]), {"op": "goto", "dx": 10, "dy": -4})
        self.assertEqual(play.parse("touch", ["1", "2", "5"]), {"op": "touch", "x": 1, "y": 2, "n": 5})
        self.assertEqual(play.parse("text", []), {"op": "text"})
        self.assertEqual(play.parse("goto", ["-3", "-4"]), {"op": "goto", "dx": -3, "dy": -4})   # negative numbers
        with self.assertRaises(play.Usage):
            play.parse("walk", ["3"])
        with self.assertRaises(play.Usage):
            play.parse("goto", ["a", "b"])

    def test_force_flag_and_its_old_bare_spelling(self):
        for word in ("--force", "force"):
            self.assertEqual(play.parse("run", [word]), {"op": "run", "force": True})
            self.assertEqual(play.parse("fight", [word, "3", "1"]), {"op": "fight", "force": True, "n": 3, "target": 1})
        self.assertEqual(play.parse("fight", ["2"]), {"op": "fight", "n": 2})

    def test_help_exits_cleanly(self):
        with self.assertRaises(SystemExit) as e, open(os.devnull, "w") as quiet:
            sys.stdout, out = quiet, sys.stdout
            try:
                play.parse("goto", ["--help"])
            finally:
                sys.stdout = out
        self.assertEqual(e.exception.code, 0)

    def test_type_flags_inside_quotes(self):
        self.assertEqual(play.parse("type", ["Zek --fin"]), {"op": "type", "add": False, "fin": True, "text": "Zek"})

    def test_stroke_frames(self):
        self.assertEqual(play.parse("stroke", ["1,2", "3,4", "6"]), {"op": "stroke", "points": "1,2 3,4", "n": 6})
        self.assertEqual(play.parse("stroke", ["1,2"]), {"op": "stroke", "points": "1,2"})

    def test_dash_words_are_kept_as_text(self):
        self.assertEqual(play.parse("press", ["-x"]), {"op": "press", "seq": "-x"})
        self.assertEqual(play.parse("catch", ["--force", "x"]), {"op": "catch", "ball": "--force x"})
        self.assertEqual(play.parse("save", ["--", "a"]), {"op": "save", "name": "--"})
        self.assertEqual(play.parse("load", ["-old"]), {"op": "load", "name": "-old"})
        self.assertEqual(play.parse("stroke", []), {"op": "stroke", "points": ""})

    def test_unknown_option_is_said_not_dropped(self):
        with self.assertRaises(play.Usage):
            play.parse("speed", ["2", "--force"])
        with self.assertRaises(play.Usage):
            play.parse("save", [])
        self.assertEqual(play.parse("goto", ["1", "2", "x"]), {"op": "goto", "dx": 1, "dy": 2})   # (extra words: ignored)

    def test_unknown_op_goes_as_it_is(self):
        self.assertEqual(play.parse("state", ["x"]), {"op": "state"})


class Main(unittest.TestCase):
    """The whole `./g` run (parse, send, print), the server faked: 1.2.0 shipped a `main` that crashed on every
    command (a name left over from before argparse) while every `parse` test passed."""

    def run_g(self, *argv):
        sent = []
        saved = play.ensure_server, play.send
        play.ensure_server = lambda: None
        play.send = lambda cmd, *a, **k: sent.append(cmd) or {"msg": "ok"}
        out, sys.stdout = sys.stdout, open(os.devnull, "w", encoding="utf-8")
        try:
            play.main(list(argv))
        finally:
            sys.stdout.close()
            sys.stdout = out
            play.ensure_server, play.send = saved
        return sent

    def test_commands_reach_the_server(self):
        self.assertEqual(self.run_g("state"), [{"op": "state"}])
        self.assertEqual(self.run_g("goto", "1", "2"), [{"op": "goto", "dx": 1, "dy": 2}])
        self.assertEqual(self.run_g("run", "force"), [{"op": "run", "force": True}])
        self.assertEqual(self.run_g("press", "a", "--json"), [{"op": "press", "seq": "a"}])


if __name__ == "__main__":
    unittest.main()
