# -*- coding: utf-8 -*-
#
# zyngui/zynthian_text_fit.py, the one text fitter of the PH screens (zynthian-ui#219), on a
# stand-in font whose every character is 0.6 of the size wide and whose line is 1.2 of it: measured,
# never split inside a word, stepped down to MIN_FS, cut at a whole word and saying so. tests/test_zones_fit.py runs the
# same functions in real Tk with the kits' fonts.
#
# Copyright (C) 2026 Pau Aliagas <linuxnow@gmail.com>
# SPDX-License-Identifier: GPL-2.0-or-later

import importlib.util
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("zynthian_text_fit_under_test",
                                              os.path.join(ROOT, "zyngui", "zynthian_text_fit.py"))
fit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fit)


class Mono:
    """Every character 0.6 of the size wide, a line 1.2 of it high."""

    def width(self, text, size):
        return len(text) * 0.6 * size

    def linespace(self, size):
        return 1.2 * size


M = Mono()


class Wrap(unittest.TestCase):

    def test_breaks_between_words_and_refuses_a_word_wider_than_the_place(self):
        self.assertEqual(fit.wrap("Num of Voices", 40, M, 10), ["Num of", "Voices"])
        self.assertIsNone(fit.wrap("Resonance", 40, M, 10), "a word is never split")
        self.assertEqual(fit.wrap("a\n\nb", 40, M, 10), ["a", "", "b"])


class Largest(unittest.TestCase):

    def test_one_size_for_all_the_largest_at_which_every_text_fits(self):
        size, lines = fit.largest(["Gain", "Resonance"], 60, M, 16)
        self.assertEqual(size, 11)  # Resonance: 9 x 0.6 x 11 = 59.4 <= 60
        self.assertEqual(lines, {"Gain": ["Gain"], "Resonance": ["Resonance"]})

    def test_none_when_nothing_fits_at_the_floor(self):
        self.assertIsNone(fit.largest(["Resonance"], 30, M, 16))


class Labels(unittest.TestCase):

    def test_one_line_while_it_stays_readable(self):
        size, lines = fit.labels(["Cutoff", "Gain"], 80, M, 16)
        self.assertEqual((size, lines["Cutoff"]), (16, ["Cutoff"]))

    def test_two_lines_only_under_the_readable_floor_and_never_inside_a_word(self):
        # one line: Num of Voices 13 chars in 70 px -> 8, under 0.7 x 16; two lines: "Num of" 6 chars -> 16... but
        # "Resonance" (9) caps it at 12
        size, lines = fit.labels(["Num of Voices", "Resonance"], 70, M, 16)
        self.assertEqual(size, 12)
        self.assertEqual(lines["Num of Voices"], ["Num of", "Voices"])
        self.assertEqual(lines["Resonance"], ["Resonance"])

    def test_at_worst_one_line_at_min_fs_cut_with_an_ellipsis(self):
        size, lines = fit.labels(["Supercalifragilistic"], 40, M, 16)
        self.assertEqual(size, fit.MIN_FS)
        self.assertTrue(lines["Supercalifragilistic"][0].endswith(fit.ELLIPSIS))
        self.assertLessEqual(M.width(lines["Supercalifragilistic"][0], size), 40)


class Line(unittest.TestCase):

    def test_steps_down_then_cuts_at_a_whole_word(self):
        self.assertEqual(fit.line("chain +0 fr", 200, M, 12), (12, "chain +0 fr"))
        size, text = fit.line("one two three four five six", 60, M, 12)
        self.assertEqual(size, fit.MIN_FS)
        self.assertEqual(text, "one two" + fit.ELLIPSIS)


class Block(unittest.TestCase):

    def test_the_largest_size_at_which_it_all_fits(self):
        size, lines = fit.block("one two three four", 60, 40, M, 12)
        self.assertLessEqual(len(lines) * M.linespace(size), 40)
        self.assertEqual(" ".join(lines).split(), "one two three four".split(), "nothing lost")

    def test_too_long_even_at_the_floor_ends_with_tap_for_more_and_stays_inside(self):
        text = "word " * 400
        size, lines = fit.block(text, 100, 60, M, 12)
        self.assertEqual(size, fit.MIN_FS)
        self.assertLessEqual(len(lines) * M.linespace(size), 60)
        self.assertTrue(lines[-1].endswith(fit.MORE))
        for line in lines:
            self.assertLessEqual(M.width(line, size), 100)


if __name__ == "__main__":
    unittest.main()
