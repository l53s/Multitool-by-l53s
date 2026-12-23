"""Tests for the math behind scrolling: rows.py, motion.ScrollTarget and motion.flow."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from l53s_ui import jobs, motion, rows  # noqa: E402


class Wrap(unittest.TestCase):
    def test_breaks_at_spaces_and_folders(self):
        self.assertEqual(rows.wrap("some words about this", 12), ["some words", "about this"])
        self.assertEqual(rows.wrap("C:\\Users\\me\\Pictures\\a.jpg", 14), ["C:\\Users\\me\\", "Pictures\\a.jpg"])

    def test_long_words_and_empty_texts(self):
        self.assertEqual(rows.wrap("a" * 25, 10), ["a" * 10, "a" * 10, "a" * 5])
        self.assertEqual(rows.wrap("", 10), [""])
        self.assertEqual(rows.wrap("a\n\nb", 10), ["a", "", "b"])

    def test_nothing_gets_lost_or_too_long(self):
        for text in ("x " * 40, "D:\\very\\deep\\" * 9, "日本語のとても長い名前" * 5, "emoji 🎉 " * 9):
            for columns in (4, 7, 30):
                lines = rows.wrap(text, columns)
                self.assertTrue(all(rows.cells(line) <= columns for line in lines), (text, columns, lines))
                self.assertEqual("".join(lines).replace(" ", ""), text.replace(" ", ""))

    def test_wide_characters_count_twice(self):
        self.assertEqual((rows.cells("abc"), rows.cells("日本"), rows.cells("e\u0301")), (3, 4, 1))


class RowMap(unittest.TestCase):
    def setUp(self):
        self.map = rows.RowMap([10, 20, 30, 40])

    def test_hit(self):
        self.assertEqual([self.map.at(y) for y in (-1, 0, 9, 10, 59, 60, 99, 100)], [None, 0, 0, 1, 2, 3, 3, None])
        self.assertEqual((self.map.span(2), self.map.total, len(self.map)), ((30, 60), 100, 4))

    def test_only_what_is_on_screen(self):
        self.assertEqual(self.map.visible(0, 10), range(0, 1))
        self.assertEqual(self.map.visible(9, 2), range(0, 2))
        self.assertEqual(self.map.visible(30, 30), range(2, 3))
        self.assertEqual(self.map.visible(30, 30, margin=1), range(1, 4))
        self.assertEqual(self.map.visible(90, 500), range(3, 4))
        self.assertEqual(rows.RowMap().visible(0, 100), range(0))
        many = rows.RowMap([20] * 10000)
        self.assertEqual(many.visible(100000, 400), range(5000, 5020))

    def test_positions(self):
        self.assertEqual([self.map.limit(y, 40) for y in (-5, 33.4, 90)], [0, 33, 60])
        self.assertEqual(self.map.limit(50, 400), 0)                 # everything fits
        self.assertEqual(self.map.reveal(1, 0, 40), 0)               # already in view
        self.assertEqual(self.map.reveal(3, 0, 40), 60)
        self.assertEqual(self.map.reveal(0, 50, 40), 0)
        self.assertEqual(self.map.reveal(3, 0, 25), 60)              # taller than the view: its top

    def test_keyboard_steps_over_headings(self):
        files = [2, 3, 6, 7]
        self.assertEqual([rows.step_to(i, s, files) for i, s in ((None, 1), (None, -1), (3, 1), (6, -1), (7, 1), (2, -1), (2, 4), (7, -99))],
                         [2, 7, 6, 3, 7, 2, 6, 2])
        self.assertIsNone(rows.step_to(None, 1, []))


class ScrollSteps(unittest.TestCase):
    def test_everything_waiting_becomes_one_step(self):
        goal = motion.ScrollTarget()
        for _ in range(10):
            goal.by(60, now=100, most=5000)
        self.assertEqual(goal.take(), 700)
        self.assertIsNone(goal.take())
        goal.by(60, now=700, most=5000)                              # what comes in during a step adds to it
        self.assertEqual(goal.take(), 760)

    def test_limits_and_whole_pixels(self):
        goal = motion.ScrollTarget()
        goal.by(1 << 20, 0, 333.4)
        self.assertEqual(goal.take(), 333)
        goal.by(-500, 100, 333)
        self.assertEqual(goal.take(), 0)
        goal.to(50.6, -10)                                           # the content is smaller than the view
        self.assertEqual(goal.take(), 0)

    def test_tabs_break_into_lines(self):
        self.assertEqual(motion.flow([50, 50, 50], 160, 5), [[0, 55, 110]])
        self.assertEqual(motion.flow([50, 50, 50], 159, 5), [[0, 55], [0]])
        self.assertEqual(motion.flow([500, 50], 100, 5), [[0], [0]])


class Swapped(unittest.TestCase):
    class Base:
        def f(self):
            return "original"

    class Child(Base):
        pass

    def test_nested(self):
        c = self.Child()
        with jobs.swapped(self.Child, "f", lambda self: 1):
            with jobs.swapped(self.Child, "f", lambda self: 2):
                self.assertEqual(c.f(), 2)
            self.assertEqual(c.f(), 1)
        self.assertEqual(c.f(), "original")
        self.assertNotIn("f", vars(self.Child))

    def test_put_back_after_an_error(self):
        with self.assertRaises(ZeroDivisionError), jobs.swapped(self.Child, "f", None):
            1 / 0
        self.assertEqual(self.Child().f(), "original")


if __name__ == "__main__":
    unittest.main()
