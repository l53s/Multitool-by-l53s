"""Long content on one drawing surface. Everything here is drawn on a single tk.Canvas, which
prepares its picture off-screen: nothing can tear, however long the list is. (A frame full of
widgets consists of hundreds of windows, see widgets.ScrollFrame.)

CanvasList   rows that an owner draws, only those on screen exist
CardCanvas   cards with values and bars that change while they are shown"""
import tkinter as tk
import tkinter.font

import customtkinter as ctk

from . import brand, motion, rows, tokens
from .brand import C
from .widgets import _kind_style, animator, bracket, no_flush, raw_font


class CanvasView(ctk.CTkFrame):
    """A canvas that scrolls smoothly, with a scrollbar that only appears when it is needed."""
    WHEEL_PX = 60              # per notch
    GLIDE_MS = 110

    def __init__(self, parent, border=True, background=None):
        background = background or C.term
        super().__init__(parent, fg_color=background, border_width=1 if border else 0)
        self.scale = ctk.ScalingTracker.get_widget_scaling(self)
        self.canvas = tk.Canvas(self, bg=background, highlightthickness=0, bd=0, yscrollincrement=1, takefocus=1,
                                yscrollcommand=self._moved)
        self.scrollbar = no_flush(ctk.CTkScrollbar(self, command=self._bar_moved))
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self.canvas.grid(row=0, column=0, sticky="nsew", padx=1 if border else 0, pady=1 if border else 0)
        self.width = self.height = 0       # of the content, in pixels
        self._target = None                # where a running glide ends
        self._bar = False
        self._fonts = {}
        self.canvas.bind("<Configure>", self._resized)
        for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.canvas.bind(seq, self._wheel)
        for seq, func in (("<Up>", lambda: self.scroll_by(-self.px(self.WHEEL_PX))),
                          ("<Down>", lambda: self.scroll_by(self.px(self.WHEEL_PX))),
                          ("<Prior>", lambda: self.scroll_by(-self.view_height() * 0.9)),
                          ("<Next>", lambda: self.scroll_by(self.view_height() * 0.9)),
                          ("<Home>", lambda: self.glide(0)), ("<End>", lambda: self.glide(self.height))):
            self.canvas.bind(seq, lambda e, f=func: (f(), "break")[1])

    # ── sizes: everything is drawn in real pixels
    def px(self, value):
        return round(value * self.scale)

    def font(self, size=tokens.FONT_BODY, bold=False):
        """(font, width of a character, height of a line)"""
        if (size, bold) not in self._fonts:
            name = (*raw_font(self, size), "bold" if bold else "normal")
            f = tkinter.font.Font(root=self, font=name)
            self._fonts[size, bold] = name, max(1, f.measure("0" * 20) / 20), f.metrics("linespace")
        return self._fonts[size, bold]

    def wrap(self, text, width, size=tokens.FONT_BODY, bold=False):
        """The lines of a text in this width. All fonts of the app are monospace."""
        return rows.wrap(text, int(width / self.font(size, bold)[1]))

    # ── to be filled in
    def relayout(self):
        """The width has changed: calculate and draw again. Has to set self.height."""

    def fill(self):
        """The position has changed: draw what has come into view."""

    # ── scrolling
    def view_height(self):
        return self.canvas.winfo_height()

    def position(self):
        return round(self.canvas.canvasy(0))

    def region(self):
        """Tell the canvas how large the content is."""
        self.canvas.configure(scrollregion=(0, 0, max(1, self.width), max(1, self.height)))

    def _resized(self, event):
        if event.width != self.width and event.width > 1:
            self.width = event.width
            self.relayout()
        self.fill()

    def _moved(self, first, last):
        self.scrollbar.set(first, last)
        need = self.height > self.view_height() > 1
        if need != self._bar:              # can't alternate: with the bar the content only gets longer
            self._bar = need
            if need:
                self.scrollbar.grid(row=0, column=1, sticky="ns", pady=2, padx=(0, 2))
            else:
                self.scrollbar.grid_remove()
        self.fill()

    def jump(self, y):
        """Go to a position at once."""
        animator(self).cancel(("scroll", str(self)))
        self._target = None
        self._go(y)

    def _go(self, y):
        y = max(0, min(round(y), self.height - self.view_height()))
        if y != (now := self.position()):
            self.canvas.yview_scroll(y - now, "units")
            self.fill()                    # now: _moved() is only called once this has been drawn

    def _step(self, y):
        """_go(), and on the screen before the next wheel or mouse event: the canvas only draws
        when nothing else is waiting, and a wheel turned fast leaves no such moment."""
        self._go(y)
        self.canvas.update_idletasks()

    def glide(self, y):
        start, self._target = self.position(), max(0, min(round(y), self.height - self.view_height()))
        end = self._target

        def done():
            self._target = None
        animator(self).animate(("scroll", str(self)), self.GLIDE_MS, motion.ease_out_cubic,
                               lambda p: self._step(motion.lerp(start, end, p)), done)

    def scroll_by(self, pixels):
        self.glide((self.position() if self._target is None else self._target) + pixels)

    def _wheel(self, event):
        notches = {4: 1, 5: -1}.get(event.num) or event.delta / 120
        self.scroll_by(-notches * self.px(self.WHEEL_PX))
        return "break"

    def _bar_moved(self, how, amount, *_):
        if how == "moveto":
            self.jump(float(amount) * self.height)
            self.canvas.update_idletasks()
        else:
            self.scroll_by(motion.wheel_pixels(float(amount), self.px(self.WHEEL_PX)))

    def destroy(self):
        animator(self).cancel(("scroll", str(self)))
        super().destroy()


class Row:
    """Draws one row of a CanvasList; positions count from its top left corner."""

    def __init__(self, view, top):
        self.view, self.top, self.ids = view, top, []

    def _add(self, item, group):
        self.ids.append(item)
        if group is not None:
            self.view.canvas.addtag_withtag(group, item)
        return item

    def action(self, func):
        """A clickable part: pass the result as `part` to what belongs to it."""
        view = self.view
        view._parts += 1
        name = f"part{view._parts}"
        view._actions[name] = func, []
        self.ids.append(name)              # goes away together with the row
        return name

    def text(self, x, y, text, color=None, size=tokens.FONT_BODY, bold=False, part=None, hover=None, anchor="nw"):
        """Lines of text (a string or a list). Returns the height."""
        lines = [text] if isinstance(text, str) else text
        font, _, line = self.view.font(size, bold)
        item = self._add(self.view.canvas.create_text(x, self.top + y, text="\n".join(lines), fill=color or C.text, font=font,
                                                      anchor=anchor), part)
        if part and hover:
            self.view._actions[part][1].append((item, "fill", color or C.text, hover))
        return line * len(lines)

    def box(self, x0, y0, x1, y1, fill="", outline="", part=None, hover=None):
        item = self._add(self.view.canvas.create_rectangle(x0, self.top + y0, x1, self.top + y1, fill=fill, outline=outline), part)
        if part and hover:
            self.view._actions[part][1].append((item, "fill", fill, hover))

    def button(self, right, y, text, func, kind="primary", height=tokens.H_SMALL):
        """A button like widgets.button(), its right edge at `right`. Returns its left edge."""
        view, look, text = self.view, _kind_style(kind), bracket(text)
        font, char, line = view.font(tokens.FONT_BODY, True)
        left, part = right - round(char * rows.cells(text)) - view.px(24), self.action(func)
        h = view.px(height)
        self.box(left, y, right, y + h, look["fg_color"], look["border_color"], part, look["hover_color"])
        self.text((left + right) / 2, y + h / 2, text, look["text_color"], tokens.FONT_BODY, True, part, anchor="center")
        return left


class CanvasList(CanvasView):
    """A list of any length. The owner decides what a row looks like:
        row_height(view, item) → pixels
        draw_row(row, item)    draws it with a Row
        row_selectable(item)   whether the arrow keys stop there
        row_key(item, what)    "enter", "space" or "double" (a double-click)
        row_menu(item, event)  a right-click (optional)"""

    def __init__(self, parent, owner, **kw):
        super().__init__(parent, **kw)
        self.owner = owner
        self.items, self.map = [], rows.RowMap()
        self.cursor = None                 # number of the selected row
        self._drawn = {}                   # number of a row → what is on the canvas for it
        self._parts, self._actions = 0, {}     # clickable part → (function, what changes under the pointer)
        self._hot = self._pressed = self._allowed = None
        c = self.canvas
        c.bind("<Motion>", lambda e: self._point(self._part_at(e)))
        c.bind("<Leave>", lambda e: self._point(None))
        c.bind("<ButtonPress-1>", self._press)
        c.bind("<ButtonRelease-1>", self._release)
        c.bind("<Double-Button-1>", self._double)
        c.bind("<Button-3>", self._menu)
        for seq in ("<FocusIn>", "<FocusOut>"):
            c.bind(seq, lambda e: self._focus_changed())
        page = lambda: max(1, len(self.map.visible(self.position(), self.view_height())) - 1)      # noqa: E731
        for seq, func in (("<Up>", lambda: self.move(-1)), ("<Down>", lambda: self.move(1)),
                          ("<Prior>", lambda: self.move(-page())), ("<Next>", lambda: self.move(page())),
                          ("<Home>", lambda: self.move(-len(self.items))), ("<End>", lambda: self.move(len(self.items))),
                          ("<space>", lambda: self._key("space")), ("<Return>", lambda: self._key("enter"))):
            c.bind(seq, lambda e, f=func: (f(), "break")[1])

    # ── contents
    def set_items(self, items, keep=False):
        """keep: stay at the same place, for a list that only changed a little."""
        y = self.position() if keep else 0
        selected = self.items[self.cursor] if keep and self.cursor is not None else None
        self.items = list(items)
        self._allowed = None
        self.cursor = next((i for i, item in enumerate(self.items) if item is selected), None) if selected is not None else None
        self.relayout()
        self.jump(y)
        self.fill()

    def relayout(self):
        # the row at the top stays there although all heights may change
        anchor = self.map.at(self.position()) if len(self.map) == len(self.items) else None
        offset = self.position() - self.map.span(anchor)[0] if anchor is not None else 0
        self._erase(list(self._drawn))
        if self.width <= 1:
            return
        self.map.set([self.owner.row_height(self, item) for item in self.items])
        self.height = self.map.total + self.px(6)
        self.region()
        if anchor is not None:
            self._go(self.map.span(anchor)[0] + offset)
        self.fill()

    def redraw(self, item=None):
        """The look of a row (or all) has changed, but not its height."""
        self._erase([i for i in self._drawn if item is None or self.items[i] is item])
        self.fill()

    def _erase(self, numbers):
        for i in numbers:
            for item in self._drawn.pop(i):
                if isinstance(item, str):
                    self._actions.pop(item, None)
                    if self._hot == item:
                        self._hot = None
                else:
                    self.canvas.delete(item)

    def fill(self):
        height = self.view_height()
        if self.width <= 1 or height <= 1:
            return
        wanted = self.map.visible(self.position(), height, height // 2)
        self._erase([i for i in self._drawn if i not in wanted])
        for i in wanted:
            if i not in self._drawn:
                top, bottom = self.map.span(i)
                row = Row(self, top)
                self.owner.draw_row(row, self.items[i])
                if i == self.cursor:
                    row.box(self.px(2), 0, self.width - self.px(3), bottom - top - 1,
                            outline=C.accent if self.focus_get() is self.canvas else C.line)
                self._drawn[i] = row.ids

    # ── mouse
    def _part_at(self, event):
        # not the tag "current": that one is gone when a row is drawn again under the pointer
        c = self.canvas
        x, y = c.canvasx(event.x), c.canvasy(event.y)
        for item in reversed(c.find_overlapping(x, y, x, y)):
            for tag in c.gettags(item):
                if tag in self._actions:
                    return tag
        return None

    def _place_of(self, part):
        """(row, which of its parts): stays the same when the row is drawn again."""
        for i, ids in self._drawn.items():
            if part in ids:
                return i, [x for x in ids if isinstance(x, str)].index(part)
        return None

    def _point(self, part):
        if part == self._hot:
            return
        for name, state in ((self._hot, 2), (part, 3)):
            for look in self._actions.get(name, (None, ()))[1]:
                self.canvas.itemconfigure(look[0], {look[1]: look[state]})
        self._hot = part
        self.canvas.configure(cursor="hand2" if part else "")

    def _press(self, event):
        self.canvas.focus_set()
        self._pressed = self._place_of(self._part_at(event))
        i = self.map.at(self.canvas.canvasy(event.y))
        if i is not None and self.owner.row_selectable(self.items[i]):
            self._select(i)

    def _release(self, event):
        pressed, self._pressed = self._pressed, None
        part = self._part_at(event)
        if pressed is not None and self._place_of(part) == pressed:
            self._actions[part][0]()
            self._point(self._part_at(event) if self.winfo_exists() else None)

    def _double(self, event):
        i = self.map.at(self.canvas.canvasy(event.y))
        if i is not None and self._part_at(event) is None:
            self.owner.row_key(self.items[i], "double")

    def _menu(self, event):
        i = self.map.at(self.canvas.canvasy(event.y))
        if i is not None and hasattr(self.owner, "row_menu") and self.owner.row_selectable(self.items[i]):
            self.canvas.focus_set()
            self._select(i)
            self.owner.row_menu(self.items[i], event)

    # ── keyboard
    def _select(self, i):
        if i != self.cursor:
            old, self.cursor = self.cursor, i
            self._erase([n for n in (old, i) if n in self._drawn])
            self.fill()

    def move(self, step):
        if self._allowed is None:
            self._allowed = [i for i, item in enumerate(self.items) if self.owner.row_selectable(item)]
        i = rows.step_to(self.cursor, step, self._allowed)
        if i is not None:
            self._select(i)
            self.glide(self.map.reveal(i, self.position(), self.view_height()))

    def _key(self, what):
        if self.cursor is not None:
            self.owner.row_key(self.items[self.cursor], what)

    def _focus_changed(self):
        self.configure(border_color=C.accent if self.focus_get() is self.canvas else C.line)
        if self.cursor is not None and self.cursor in self._drawn:
            self._erase([self.cursor])
            self.fill()


class CardCanvas(CanvasView):
    """Cards with facts ("name  value") and bars, all drawn. set() says what there is, update()
    changes values in place; only if a text needs another number of lines all is laid out again."""

    def __init__(self, parent):
        super().__init__(parent, border=False, background=C.bg)
        self.cards, self.values = [], {}   # key → {"value", "color", "frac"}
        self._items, self._lines = {}, {}  # key → (text item, bar item, left, right, top, bottom), number of lines

    def set(self, cards):
        """cards: [(title, [(kind, key, name)], note)] with kind "fact" or "bar"."""
        if cards != self.cards:
            self.cards = cards
            self.relayout()

    def _wrapped(self, key):
        return self.wrap(self.values.get(key, {}).get("value", ""), self._room)

    def relayout(self):
        c, px = self.canvas, self.px
        for key in self._items:
            animator(self).cancel(("bar", str(self), key))
        c.delete("all")
        self._items, self._lines = {}, {}
        if self.width <= 1:
            return
        left, right, y = px(tokens.SPACE_L), self.width - px(tokens.SPACE_L) - 1, 0
        body, char, line = self.font()
        names = [rows.cells(name) for _, items, _ in self.cards for kind, _, name in items if kind == "fact"]
        column = left + round(char * max(names, default=0)) + px(tokens.SPACE_XL)
        self._room = right - column
        for title, items, note in self.cards:
            top, y = y, y + px(tokens.SPACE_M)
            frame = c.create_rectangle(0, top, self.width - 1, top, fill=C.panel, outline=C.line)
            c.create_text(left, y, text=f"── {title.upper()}", anchor="nw", fill=C.accent, font=self.font(tokens.FONT_SECTION, True)[0])
            y += line + px(tokens.SPACE_S)
            for kind, key, name in items:
                now = self.values.setdefault(key, {})
                if kind == "fact":
                    lines = self._wrapped(key)
                    c.create_text(left, y, text=name, anchor="nw", fill=C.muted, font=body)
                    item = c.create_text(column, y, text="\n".join(lines), anchor="nw", fill=now.get("color") or C.text, font=body)
                    self._items[key], self._lines[key] = (item,), len(lines)
                    y += line * len(lines) + px(5)
                else:
                    c.create_text(left, y, text=name, anchor="nw", fill=C.text, font=self.font(tokens.FONT_BODY, True)[0])
                    item = c.create_text(right, y, text=now.get("value", ""), anchor="ne", fill=C.muted, font=body)
                    y += line + px(7)
                    end = y + px(8)
                    c.create_rectangle(left, y, right, end, fill=C.panel2, width=0)
                    bar = c.create_rectangle(left, y, left, end, width=0, fill=now.get("color") or C.accent)
                    self._items[key] = item, bar, left, right, y, end
                    self._length(key, now.get("frac", 0))
                    y = end + px(tokens.SPACE_M)
            for text in self.wrap(note, right - left, tokens.FONT_SMALL) if note else ():
                font, _, small = self.font(tokens.FONT_SMALL)
                c.create_text(left, y + px(3), text=text, anchor="nw", fill=C.muted, font=font)
                y += small
            y += px(tokens.SPACE_M)
            c.coords(frame, 0, top, self.width - 1, y)
            y += px(tokens.SPACE_M)
        self.height = max(0, y - px(tokens.SPACE_M) + 1)
        self.region()

    def _length(self, key, frac):
        _, bar, left, right, top, bottom = self._items[key]
        end = left + (right - left) * max(0.0, min(1.0, frac))
        self.canvas.coords(bar, left, top, end, bottom)
        self.canvas.itemconfigure(bar, state="normal" if end - left >= 1 else "hidden")

    def fact(self, key, value, color=None):
        now = self.values.setdefault(key, {})
        if (now.get("value"), now.get("color")) == (value, color):
            return
        now.update(value=value, color=color)
        if key in self._items:
            lines = self._wrapped(key)
            if len(lines) != self._lines[key]:
                return self.relayout()
            self.canvas.itemconfigure(self._items[key][0], text="\n".join(lines), fill=color or C.text)

    def bar(self, key, used, total, text, animate=True):
        """Like Meter.set(): filled by used / total, colored by how full it is."""
        now = self.values.setdefault(key, {})
        frac, start = used / total if total else 0, now.get("frac", 0)
        now.update(value=f"{text}   {frac * 100:5.1f}%", color=brand.level_color(frac), frac=frac)
        if key not in self._items:
            return
        self.canvas.itemconfigure(self._items[key][0], text=now["value"])
        self.canvas.itemconfigure(self._items[key][1], fill=now["color"])
        name = ("bar", str(self), key)
        if not animate or abs(frac - start) < 0.01:
            animator(self).cancel(name)
            return self._length(key, frac)
        animator(self).animate(name, 200, motion.ease_out_cubic,
                               lambda p: key in self._items and self._length(key, motion.lerp(start, frac, p)))
