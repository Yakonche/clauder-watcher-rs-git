"""`./g text`'s "lu :" (src/game_text.py): the box lines joined as running text, and Gen 1/2's new lines from one
read of the message box to the next. Lines taken from the agents' games.

    .venv\\Scripts\\python -m unittest discover tests
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from game_text import new_box_lines, quote_lines  # noqa: E402


class Quote(unittest.TestCase):
    def test_sentences_cut_over_lines_read_as_one(self):
        self.assertEqual(quote_lines(["FOUINAR", "lance", "COMBO-GRIFFE!", "Le TENTACOOL", "ennemi est K.O!",
                                      "TOGEPI gagne", "178 Points EXP!", "FOUINAR gagne", "178 Points EXP!",
                                      "FOUINAR monte", "au niveau 25!"]),
                         "FOUINAR lance COMBO-GRIFFE! Le TENTACOOL ennemi est K.O! TOGEPI gagne 178 Points EXP! "
                         "FOUINAR gagne 178 Points EXP! FOUINAR monte au niveau 25!")
        # Gen 3 (Emerald), a Frontier trainer in capitals
        self.assertEqual(quote_lines(["JE VAIS ETRE", "INVINCIBLE HE! HE! HE!"]), "JE VAIS ETRE INVINCIBLE HE! HE! HE!")

    def test_a_word_cut_by_a_hyphen_is_joined_back(self):
        self.assertEqual(quote_lines(["cette TOUR CEN-", "DREE..."]), "cette TOUR CEN-DREE...")
        self.assertEqual(quote_lines(["Sa folie lui in-", "flige des dégâts!"]), "Sa folie lui in-flige des dégâts!")

    def test_another_speaker_keeps_its_mark(self):
        self.assertEqual(quote_lines(["UNE MAUVIETTE", "ARBITRE: Le vainqueur est ELOISE!"]),
                         "UNE MAUVIETTE / ARBITRE: Le vainqueur est ELOISE!")
        self.assertEqual(quote_lines(["Bravo!", "ARBITRE: Le vainqueur est Claude!"]),
                         "Bravo! ARBITRE: Le vainqueur est Claude!")

    def test_empty_and_single(self):
        self.assertEqual(quote_lines([]), "")
        self.assertEqual(quote_lines(["Okay..."]), "Okay...")


class Box(unittest.TestCase):
    def test_first_read_and_no_box(self):
        self.assertEqual(new_box_lines(None, ["TOGEPI gagne", "178 Points EXP!"]), ["TOGEPI gagne", "178 Points EXP!"])
        self.assertEqual(new_box_lines(["a", "b"], None), [])

    def test_the_same_box_says_nothing_new(self):
        self.assertEqual(new_box_lines(["FOUINAR", "lance"], ["FOUINAR", "lance"]), [])

    def test_scrolled_up_only_the_second_line_is_new(self):
        self.assertEqual(new_box_lines(["FOUINAR", "lance"], ["lance", "COMBO-GRIFFE!"]), ["COMBO-GRIFFE!"])

    def test_a_new_box_repeating_a_line_keeps_it(self):
        # (dropped while lines were compared with the last 4 read: Fouinar's EXP, the 2nd "lance")
        self.assertEqual(new_box_lines(["TOGEPI gagne", "178 Points EXP!"], ["FOUINAR gagne", "178 Points EXP!"]),
                         ["FOUINAR gagne", "178 Points EXP!"])
        self.assertEqual(new_box_lines(["JASMINE CHAMPION", "veut se battre!"], ["JASMINE CHAMPION", "envoie"]),
                         ["JASMINE CHAMPION", "envoie"])

    def test_the_second_line_printed_since(self):
        self.assertEqual(new_box_lines(["Le TENTACOOL", ""], ["Le TENTACOOL", "ennemi est K.O!"]), ["ennemi est K.O!"])
        self.assertEqual(new_box_lines(["Le TENTACOOL", "ennemi"], ["Le TENTACOOL", "ennemi est K.O!"]),
                         ["ennemi est K.O!"])


if __name__ == "__main__":
    unittest.main()
