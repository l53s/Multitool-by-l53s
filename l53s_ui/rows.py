"""The math behind canvaslist.py (GUI-free): how text breaks into lines, where each row of a
long list is and which ones are on screen."""
import unicodedata
from bisect import bisect_right


def cells(text):
    """How many columns of a monospace font the text takes; Chinese, emoji, … need two."""
    return len(text) if text.isascii() else sum(
        0 if unicodedata.combining(c) else 2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in text)


def wrap(text, columns):
    """Break a text into lines of at most `columns`: at a space, after a \\ or / of a path, or
    in the middle of a word that is too long. Always returns at least one line."""
    columns, out = max(4, columns), []
    for line in text.split("\n"):
        while cells(line) > columns:
            cut, width, good = 0, 0, 0
            for i, c in enumerate(line):
                width += cells(c)
                if width > columns:
                    # a space may stick out: it isn't visible
                    good = i if c == " " else good
                    break
                cut = i + 1
                if c in " \\/":
                    good = cut
            # a break far to the left would waste the line
            cut = good if good > columns // 3 else max(1, cut)
            out.append(line[:cut].rstrip(" "))
            line = line[cut:].lstrip(" ")
        out.append(line)
    return out


class RowMap:
    """Rows of different heights below each other."""

    def __init__(self, heights=()):
        self.set(heights)

    def set(self, heights):
        self.tops = [0]
        for h in heights:
            self.tops.append(self.tops[-1] + h)

    def __len__(self):
        return len(self.tops) - 1

    @property
    def total(self):
        return self.tops[-1]

    def span(self, i):
        """(top, bottom) of a row."""
        return self.tops[i], self.tops[i + 1]

    def at(self, y):
        """The row at this height, None outside of all rows."""
        return bisect_right(self.tops, y) - 1 if 0 <= y < self.total else None

    def visible(self, top, height, margin=0):
        """The range of rows between top and top + height, plus a margin on both sides."""
        if not len(self) or height <= 0:
            return range(0)
        first = max(0, bisect_right(self.tops, max(0, top - margin)) - 1)
        last = bisect_right(self.tops, min(top + height + margin, self.total) - 1)
        return range(min(first, len(self)), min(max(last, first), len(self)))

    def limit(self, y, height):
        """The nearest allowed scroll position."""
        return round(max(0, min(y, self.total - height)))

    def reveal(self, i, top, height):
        """The scroll position that brings row i into view with the least movement."""
        a, b = self.span(i)
        if a < top or b - a > height:
            return self.limit(a, height)
        return self.limit(b - height, height) if b > top + height else top


def step_to(i, step, allowed):
    """From row i to the next one that can be selected, `step` rows or more further; None stays
    where it is if there is no other. allowed: sorted row numbers."""
    if not allowed:
        return None
    if i is None:
        return allowed[0] if step > 0 else allowed[-1]
    if step > 0:
        later = [n for n in allowed if n >= i + step]
        return later[0] if later else allowed[-1]
    earlier = [n for n in allowed if n <= i + step]
    return earlier[-1] if earlier else allowed[0]
