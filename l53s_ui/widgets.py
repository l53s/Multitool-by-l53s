"""Branded building blocks for l53s tool pages."""
import _tkinter
import os
import textwrap
import threading
import time
import tkinter as tk
import weakref
from contextlib import contextmanager
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk

from . import brand, motion, tokens, winapi
from .brand import C
from .errors import error_detail, error_key
from .i18n import t
from .jobs import CallQueue, Cancelled, swapped

HOST = "l53s"


def font(size=tokens.FONT_BODY, weight="normal"):
    return ctk.CTkFont(size=size, weight=weight)


def raw_font(widget, size=tokens.FONT_BODY):
    """The app's font for a plain tk widget, in the scaled size customtkinter would use."""
    return brand.family(), -round(size * ctk.ScalingTracker.get_widget_scaling(widget))


def no_flush(widget):
    """customtkinter calls update_idletasks() whenever it draws a scrollbar or an option
    menu. That lays out the whole window again in the middle of the work — seconds, when a
    big page is built. Drawing works the same without it, at the next idle moment."""
    canvas = getattr(widget, "_canvas", None)
    if canvas is not None:
        canvas.update_idletasks = lambda: None
    return widget


@contextmanager
def building():
    """The same for everything that is created meanwhile: widgets already flush while they are
    being made. Can be nested."""
    with swapped(ctk.CTkCanvas, "update_idletasks", lambda self: None):
        yield


def paint_now(widget, limit=0.2):
    """Paint everything the widget shows and come back when it is on the screen. Tk usually
    draws whenever Windows gets round to asking for it; here Windows has to ask at once, and
    the answers are waited for. (update_idletasks() doesn't deal with these requests.)

    Clicks and wheel turns may arrive meanwhile. What must not start in the middle of it looks
    at painting(): scrolling is timed for later anyway, page changes wait in _after_paint."""
    app = widget._root()
    if painting(app):
        return
    app._painting = True
    try:
        widget.update_idletasks()              # a move that is still pending comes first
        if winapi.repaint(widget.winfo_id()):
            end = time.perf_counter() + limit
            while time.perf_counter() < end and app.tk.dooneevent(
                    _tkinter.WINDOW_EVENTS | _tkinter.IDLE_EVENTS | _tkinter.DONT_WAIT):
                pass
    finally:
        app._painting = False
        waiting, app._after_paint = getattr(app, "_after_paint", None), None
        if waiting:
            app.after(1, waiting)


def painting(app):
    return getattr(app, "_painting", False)


def bracket(text):
    return f"[ {text.upper()} ]"


# ── motion ──
class Animator:
    """Runs every animation of the app. Each one has a key that names its target: a new
    animation for the same key replaces the old one, so there is never more than one timer
    per target. Callers start from what is currently visible."""
    FRAME_MS = 16

    def __init__(self, app):
        self.app = app
        self.speed = "normal"              # the user's setting, see motion.SPEEDS
        self._running = {}

    @property
    def enabled(self):
        return motion.SPEEDS.get(self.speed, 1.0) > 0

    def animate(self, key, ms, easing, on_frame, on_done=None):
        """Call on_frame(progress 0…1) about 60 times a second for ms, then on_done(). With
        animations off or the window minimized it jumps to the end at once."""
        # the next frame comes when the replaced animation would have had it: replaced again and
        # again in less than a frame, by a wheel turned fast, nothing would move otherwise
        due = self._running.get(key, {}).get("due")
        self.cancel(key)
        seconds = motion.duration(ms, self.speed) / 1000
        if seconds <= 0 or self.app.state() == "iconic":
            on_frame(1.0)
            if on_done:
                on_done()
            return
        tween = motion.Tween(0.0, 1.0, seconds, easing, time.perf_counter())
        run = self._running[key] = {}

        def frame(due=None):
            now = time.perf_counter()
            try:
                on_frame(tween.value(now))
            except tk.TclError:            # the target was destroyed meanwhile
                self._running.pop(key, None)
                return
            if self._running.get(key) is not run:
                return                     # replaced from within on_frame
            if tween.done(now):
                del self._running[key]
                if on_done:
                    on_done()
            else:
                run["due"] = due or now + self.FRAME_MS / 1000
                run["job"] = self.app.after(max(1, round((run["due"] - now) * 1000)), frame)
        frame(due)

    def cancel(self, key):
        run = self._running.pop(key, None)
        if run and "job" in run:
            try:
                self.app.after_cancel(run["job"])
            except tk.TclError:
                pass

    def busy(self):
        return bool(self._running)


def animator(widget):
    return widget._root().anim


def smooth_set(bar, value, animate=True):
    """Move a progress bar to a value; tiny steps are set directly."""
    start = bar.get()
    if not animate or abs(value - start) < 0.01:
        animator(bar).cancel(("bar", str(bar)))
        return bar.set(value)
    animator(bar).animate(("bar", str(bar)), 200, motion.ease_out_cubic,
                          lambda p: bar.set(motion.lerp(start, value, p)))


# ── basic widgets ──
def _press_feedback(b):
    """Darken a button a little while the mouse button is held down."""
    key = ("press", str(b))

    def press(_):
        if not b.winfo_exists() or b.cget("state") == "disabled":
            return
        b._l53s_hover = hover = b.cget("hover_color")
        dark = brand.mix(hover, C.bg, 0.45)

        def frame(p):
            b.configure(hover_color=motion.lerp_color(hover, dark, p))
            b._on_enter()                  # customtkinter paints hover_color only here
        animator(b).animate(key, 80, motion.ease_out_cubic, frame)

    def release(_):
        if b.winfo_exists() and getattr(b, "_l53s_hover", None):
            animator(b).cancel(key)
            b.configure(hover_color=b._l53s_hover)
            b._l53s_hover = None
    b.bind("<ButtonPress-1>", press, add="+")
    # before customtkinter's own handler: that one runs the command, which may change the button
    for part in (b._canvas, b._text_label):
        if part is not None:
            old = part.bind("<ButtonRelease-1>")
            new = part.register(release)
            part.tk.call("bind", part._w, "<ButtonRelease-1>", f"{new} %#\n{old}")


def _kind_style(kind):
    return {"primary": dict(fg_color=C.tint, hover_color=C.hover, border_color=C.accent, text_color=C.accent),
            "ghost": dict(fg_color=C.panel2, hover_color=C.tint, border_color=C.muted, text_color=C.text),
            "danger": dict(fg_color=brand.shade(C.danger, "tint"), hover_color=brand.shade(C.danger, "hover"),
                           border_color=C.danger, text_color=C.danger)}[kind]


def button(parent, text, command, kind="primary", **kw):
    """kind: primary | ghost | danger. A `width` is only the minimum, longer texts grow it."""
    kw.setdefault("height", tokens.H_BUTTON)
    bold = font(tokens.FONT_BODY, "bold")
    kw["width"] = max(kw.get("width", 0), bold.measure(bracket(text)) + 28)
    b = ctk.CTkButton(parent, text=bracket(text), command=command, font=bold, **{**_kind_style(kind), **kw})
    _press_feedback(b)
    return b


def icon_button(parent, symbol, command, tip, **kw):
    """A small button that shows only a symbol, explained by a tooltip (text key)."""
    kw = {"width": tokens.H_CONTROL, "height": tokens.H_CONTROL, "font": font(tokens.FONT_BODY, "bold"),
          **_kind_style("ghost"), **kw}
    b = ctk.CTkButton(parent, text=symbol, command=command, **kw)
    tooltip(b, tip)
    return b


class Choice(ctk.CTkSegmentedButton):
    """One of a few options. The chosen one looks like the current page in the sidebar: accent
    text on a tinted ground, with a line at its left."""

    def __init__(self, parent, values, **kw):
        kw.setdefault("font", font())
        super().__init__(parent, values=values, text_color=C.muted, **kw)
        self._line = tk.Frame(self, bg=C.accent, width=3)

    def _create_button(self, index, value):
        b = super()._create_button(index, value)
        b.configure(width=self._font.measure(value) + 18)      # room for the line
        return b

    def _unselect_button_by_value(self, value):
        super()._unselect_button_by_value(value)
        if value in self._buttons_dict:
            self._buttons_dict[value].configure(text_color=C.muted)

    def _select_button_by_value(self, value):
        super()._select_button_by_value(value)
        b = self._buttons_dict[value]
        b.configure(text_color=C.accent)
        self._line.place(in_=b, x=0, y=0, relheight=1)
        self._line.lift()


class TabBar(ctk.CTkFrame):
    """Tabs like in a browser: a click selects one, × or the middle button closes it, + opens
    another one. They go on in a second line if there is no room. The owner keeps the list:
    select(key), close(key) and add() only tell it what the user wants, show() draws the result."""

    def __init__(self, parent, select, close, add):
        super().__init__(parent, fg_color="transparent", height=tokens.H_SMALL)
        self._select, self._close, self._tabs, self._lines = select, close, {}, None
        self._plus = icon_button(self, "+", add, "tab_new", width=tokens.H_SMALL, height=tokens.H_SMALL)
        tk.Misc.bind(self, "<Configure>", lambda e: e.widget is self and self._place(e.width), add="+")

    def show(self, items, current, more=True):
        """items: [(key, text, whether something new is in it)]. more: whether + is offered."""
        for key in set(self._tabs) - {key for key, _, _ in items}:
            self._tabs.pop(key)[0].destroy()
        for key, text, news in items:
            if key not in self._tabs:
                self._tabs[key] = self._make(key)
            box, name, cross = self._tabs[key]
            on, single = key == current, len(items) == 1
            # room for the dot and the × is always there, so nothing moves when they appear
            room = font(tokens.FONT_SMALL, "bold").measure(text + " ●") + 22
            box.configure(width=room + 28, fg_color=C.tint if on else C.panel, border_color=C.accent if on else C.line)
            name.configure(text=text + (" ●" if news else ""), width=room, text_color=C.accent if on or news else C.muted,
                           fg_color=C.tint if on else C.panel, hover_color=C.hover if on else C.tint)
            cross.configure(fg_color=C.tint if on else C.panel)
            if single:
                cross.pack_forget()
            elif not cross.winfo_manager():
                cross.pack(side="right", padx=(0, 3), pady=3)
        self._order, self._more, self._lines = [key for key, _, _ in items], more, None
        self._place(self.winfo_width())

    def _make(self, key):
        box = ctk.CTkFrame(self, height=tokens.H_SMALL, border_width=1, corner_radius=2)
        box.pack_propagate(False)
        look = dict(height=tokens.H_SMALL - 6, border_width=0, corner_radius=2)
        name = ctk.CTkButton(box, font=font(tokens.FONT_SMALL, "bold"), command=lambda: self._select(key), **look)
        name.pack(side="left", padx=(3, 0), pady=3)
        cross = ctk.CTkButton(box, text="×", width=20, font=font(tokens.FONT_BODY, "bold"), text_color=C.muted,
                              hover_color=brand.shade(C.danger, "hover"), command=lambda: self._close(key), **look)
        tooltip(cross, "tab_close")
        for w in (name, cross):
            w.bind("<Button-2>", lambda e: self._close(key))
        return box, name, cross

    def _place(self, room):
        if room <= 1 or not self._tabs:
            return
        f, gap = ctk.ScalingTracker.get_widget_scaling(self), tokens.SPACE_XS
        shown = [self._tabs[key][0] for key in self._order] + ([self._plus] if self._more else [])
        lines = motion.flow([w.cget("width") * f for w in shown], room, gap * f)
        if lines == self._lines:
            return
        self._lines, items, height = lines, iter(shown), tokens.H_SMALL + gap
        for n, line in enumerate(lines):
            for x in line:
                next(items).place(x=x / f, y=n * height)
        if not self._more:
            self._plus.place_forget()
        self.configure(height=len(lines) * height - gap)


def label(parent, text, muted=False, size=tokens.FONT_BODY, bold=False, color=None, **kw):
    return ctk.CTkLabel(parent, text=text, text_color=color or (C.muted if muted else C.text),
                        font=font(size, "bold" if bold else "normal"), **kw)


def section(parent, text):
    """Small panel heading like '── RAM ─────'."""
    return ctk.CTkLabel(parent, text=f"── {text.upper()} ", text_color=C.accent,
                        font=font(tokens.FONT_SECTION, "bold"))


_layout_jobs = set()        # paths of the widgets that will change their layout in a moment


def _layout_soon(widget, func):
    """Run func() once at the next idle moment; when_settled() knows about it."""
    path = str(widget)
    if path in _layout_jobs:
        return
    _layout_jobs.add(path)

    def run():
        _layout_jobs.discard(path)
        if widget.winfo_exists():
            func()
    widget._root().after_idle(run)         # of the root: it also runs if the widget is gone


def when_settled(view, then, limit_ms=150):
    """Call then() once the layout of a placed view stands still, after limit_ms at the latest.
    It returns to the event loop between the rounds: only there <Configure> and <Map> arrive,
    and they are what makes customtkinter and auto_wrap() change the layout once more."""
    now = time.perf_counter
    judge, inside = motion.Settled(limit_ms / 1000, now()), str(view) + "."
    app = view._root()

    def look():
        if not view.winfo_exists():
            return
        frames = [f for f in list(ScrollFrame.every) if str(f).startswith(inside) and f.winfo_exists()]
        for f in frames:
            f.decide_bar()
        view.update_idletasks()
        signature = (view.winfo_width(), view.winfo_height(), [w.winfo_reqheight() for w in view.winfo_children()],
                     [(f.winfo_reqheight(), f.bar_state()) for f in frames])
        if judge.look(signature, any(p.startswith(inside) for p in _layout_jobs), now()):
            then()
        else:
            app.after(1, look)
    look()


def auto_wrap(lab, padding=32):
    """Wrap a label at the width of its container, also when that changes."""
    parent, state = lab.master, {"width": 0, "wrap": None}

    def fit():
        wrap = max(120, round(state["width"] / ctk.ScalingTracker.get_widget_scaling(lab)) - padding)
        if wrap != state["wrap"]:
            state["wrap"] = wrap
            lab.configure(wraplength=wrap)

    def resized(event):
        if event.widget is parent and abs(event.width - state["width"]) > 1:
            state["width"] = event.width
            _layout_soon(lab, fit)
    tk.Misc.bind(parent, "<Configure>", resized, add="+")
    lab.configure(justify="left")
    return lab


def flag_field(entry, ms=2000):
    """Give a field a red border for a moment."""
    entry.configure(border_color=C.danger)
    old = getattr(entry, "_l53s_flag", None)
    if old:
        entry.after_cancel(old)
    entry._l53s_flag = entry.after(ms, lambda: entry.winfo_exists() and entry.configure(border_color=C.line))


# ── tooltips, toasts, dialogs ──
def _fade(window, key, ms, start, end, on_done=None):
    """Fade a toplevel window; where -alpha isn't supported it just appears."""
    def frame(p):
        try:
            window.attributes("-alpha", motion.lerp(start, end, p))
        except tk.TclError:
            if not window.winfo_exists():
                raise
    animator(window).animate(key, ms, motion.ease_out_cubic, frame, on_done)


_tips = {}                 # path of the widget → function that hides its open tooltip


def hide_tooltips():
    """Take away an open tooltip. True if there was one."""
    found = list(_tips.values())
    for hide in found:
        hide()
    return bool(found)


def tooltip(widget, text_key, delay_ms=450):
    """Explain a widget in a small window next to the pointer. text_key: a text key, or a
    function that returns the text (an empty one shows nothing)."""
    state = {"job": None, "win": None}

    def pointed_at():
        """Is the pointer on the widget, and nothing (a menu, a dialog) in between?"""
        if not widget.winfo_exists():
            return False
        under = str(widget.tk.call("winfo", "containing", *widget.winfo_pointerxy()))
        return under == str(widget) or under.startswith(f"{widget}.")

    def watch():
        """<Leave> alone is not enough: it doesn't come if a menu or dialog opens, if the widget
        is built anew, or if its outermost line of pixels is the last thing the pointer touches."""
        if pointed_at():
            state["job"] = root.after(150, watch)
        else:
            state["job"] = None
            hide()

    def hide(_=None):
        if state["job"]:
            root.after_cancel(state["job"])
        if state["win"] is not None and state["win"].winfo_exists():
            state["win"].destroy()
        state["job"] = state["win"] = None
        _tips.pop(str(widget), None)

    def show():
        state["job"] = None
        app = root
        if not pointed_at() or not app.tool_settings["tooltips"]:
            return
        text = text_key() if callable(text_key) else t(text_key)
        if not text:
            return
        win = state["win"] = tk.Toplevel(app, bg=C.accent)
        _tips[str(widget)] = hide
        win.overrideredirect(True)
        try:
            win.attributes("-alpha", 0.0)
            win.attributes("-topmost", True)
        except tk.TclError:
            pass
        tk.Label(win, text=text, bg=C.panel2, fg=C.text, font=(brand.family(), tokens.FONT_HINT - 1),
                 padx=8, pady=4, wraplength=360, justify="left").pack(padx=1, pady=1)
        win.update_idletasks()
        x, y = widget.winfo_pointerxy()
        right = app.winfo_vrootx() + app.winfo_vrootwidth()
        win.geometry(f"+{max(0, min(x + 12, right - win.winfo_reqwidth()))}+{y + 18}")
        _fade(win, ("tooltip", str(win)), 100, 0.0, 1.0)
        state["job"] = root.after(150, watch)

    def enter(_):
        if state["win"] is None:
            hide()
            state["job"] = root.after(delay_ms, show)

    def leave(_):
        # moving between the parts of a widget also counts as leaving one of them
        x, y = widget.winfo_pointerxy()
        x, y = x - widget.winfo_rootx(), y - widget.winfo_rooty()
        if not (0 <= x < widget.winfo_width() and 0 <= y < widget.winfo_height()):
            hide()
    root = widget._root()
    widget.bind("<Enter>", enter, add="+")
    widget.bind("<Leave>", leave, add="+")
    for n in (1, 2, 3):                    # each by its number: a plain <ButtonPress> loses against <Button-3>
        widget.bind(f"<ButtonPress-{n}>", hide, add="+")
    for gone in ("<Unmap>", "<Destroy>"):
        tk.Misc.bind(widget, gone, hide, add="+")


class Veil:
    """What the user sees while the page below is exchanged: a picture of the old one, which
    then fades out. It is a window of its own, so Windows blends it and the widgets below don't
    have to be painted again in every frame."""

    def __init__(self, app, area):
        self.app, self.area = app, area    # area: the widget it covers
        self.visible = False
        self._image, self._rect, self._holes, self._done = None, None, [], None
        self._budget = motion.PictureBudget()
        self._win = self._label = None

    def _make(self):
        win = self._win = tk.Toplevel(self.app, bg=C.bg, bd=0, highlightthickness=0)
        win.withdraw()
        win.overrideredirect(True)
        win.transient(self.app)            # above the app, but not above other programs
        # below 1 at first: from then on it is a window that can be blended (WS_EX_LAYERED)
        win.attributes("-alpha", 0.0)
        self._label = tk.Label(win, bg=C.bg, bd=0, highlightthickness=0, padx=0, pady=0, anchor="nw")
        self._label.place(x=0, y=0, relwidth=1, relheight=1)

    def _where(self):
        a = self.area
        return a.winfo_rootx(), a.winfo_rooty(), a.winfo_width(), a.winfo_height()

    def _picture(self, rect):
        if not self._budget.allowed():
            return None
        ppm = winapi.screen_picture(*rect)
        try:
            return ppm and tk.PhotoImage(master=self.app, data=ppm, format="ppm")
        except tk.TclError:
            return None

    def show(self):
        """Cover the area. False if that isn't possible: then the page changes without it."""
        self._done = None
        self.app.anim.cancel("veil")
        try:
            if self.visible:               # quick clicks: keep the picture, never take one of a half-faded page
                self._win.attributes("-alpha", 1.0)
                return True
            x, y, w, h = rect = self._where()
            if w <= 1 or h <= 1:
                return False
            if hide_tooltips():
                winapi.next_picture()
            if self._win is None:
                self._make()
            start = time.perf_counter()
            image = self._picture(rect)
            if image is None:              # an empty area instead would look like a flash
                return False
            self._label.configure(image=image)
            old, self._image, self._rect, self._holes = self._image, image, rect, []
            del old                        # only now: the label doesn't show it any more
            win = self._win
            win.geometry(f"{w}x{h}+{x}+{y}")
            win.attributes("-alpha", 0.0)
            win.deiconify()
            win.lift(self.app)
            win.update_idletasks()         # draws the picture before anyone sees the window
            self._budget.note(w * h, time.perf_counter() - start)
            self._hwnd = int(win.wm_frame(), 16)
            winapi.let_through(self._hwnd)
            self._cut_out(fresh=True)
            win.attributes("-alpha", 1.0)
            self.visible = True
            return True
        except (tk.TclError, ValueError):
            self._withdraw()
            return False

    def _cut_out(self, fresh=False):
        """Messages at the edge aren't part of the page: they stay live, through holes."""
        holes, (x, y, w, h) = list(self._holes), self._rect
        for card in getattr(self.app, "_toasts", ()):
            if card.winfo_exists() and card.winfo_ismapped():
                hole = card.winfo_rootx() - x, card.winfo_rooty() - y, card.winfo_width(), card.winfo_height()
                if hole not in holes:
                    holes.append(hole)
        if fresh or holes != self._holes:
            self._holes = holes
            winapi.cut_holes(self._hwnd, w, h, holes)

    def fade(self, ms, on_done):
        """Fade out, then call on_done(). Without a visible veil that happens at once."""
        if not self.visible:
            return on_done()
        self._done = on_done

        def frame(p):
            self._cut_out()
            self._win.attributes("-alpha", 1.0 - p)
        self.app.anim.animate("veil", ms, motion.ease_out_cubic, frame, self.drop)

    def drop(self):
        """Disappear at once. A switch that was fading is finished with that."""
        if not self.visible:
            return
        self.app.anim.cancel("veil")
        self._withdraw()
        done, self._done = self._done, None
        if done:
            done()

    def _withdraw(self):
        self.visible = False
        try:
            if self._win is not None:
                self._win.withdraw()
                self._label.configure(image="")
        except tk.TclError:
            pass
        self._image = None

    def check(self):
        """The window has changed: a picture that doesn't lie exactly over its page has to go."""
        if self.visible and self._where() != self._rect:
            self.drop()

    def destroy(self):
        self._done = None
        self.app.anim.cancel("veil")
        self.visible, self._image = False, None
        if self._win is not None and self._win.winfo_exists():
            self._win.destroy()
        self._win = None


_TOAST = {"ok": ("[+]", "accent"), "info": ("[*]", "muted"), "warn": ("[!]", "warn"), "err": ("[-]", "danger")}
_TOAST_MAX = 3


def toast(app, text, kind="ok", ms=3000, detail=""):
    """A short message that slides in at the bottom right of the content area and goes away
    by itself or on a click. detail: a dim second line for technical information."""
    host = getattr(app, "contentwrap", None)
    if host is None or not host.winfo_exists():
        return

    def alive():
        app._toasts = [w for w in getattr(app, "_toasts", []) if w.winfo_exists()]
        return app._toasts
    sign, color = _TOAST[kind]
    color = getattr(C, color)
    card = ctk.CTkFrame(host, fg_color=C.panel2, border_width=1, border_color=color)
    ctk.CTkFrame(card, width=3, height=1, corner_radius=0, fg_color=color).pack(side="left", fill="y", padx=1, pady=1)
    body = ctk.CTkFrame(card, fg_color="transparent")
    body.pack(side="left", padx=tokens.SPACE_M, pady=tokens.SPACE_S)
    lines = [label(body, f"{sign} {text}", color=C.text, wraplength=340, justify="left")]
    if detail:
        lines.append(label(body, detail[:200], muted=True, size=tokens.FONT_HINT, wraplength=340, justify="left"))
    for w in lines:
        w.pack(anchor="w")
    anim = app.anim

    def move(w, y, on_done=None):
        start = w._l53s_y

        def frame(p):
            w._l53s_y = motion.lerp(start, y, p)
            w.place(relx=1.0, rely=1.0, anchor="se", x=-tokens.SPACE_S, y=w._l53s_y)
        anim.animate(("toast", str(w)), 200, motion.ease_out_cubic, frame, on_done)

    def height(w):
        return w.winfo_reqheight() / ctk.ScalingTracker.get_widget_scaling(w)

    def stack():
        y = -tokens.SPACE_S
        for w in reversed(alive()):
            move(w, y)
            y -= height(w) + tokens.SPACE_S

    def close(w=card):
        if w in alive():
            app._toasts.remove(w)
            move(w, height(w) + tokens.SPACE_M, w.destroy)
            stack()
    card._l53s_close = close
    card.update_idletasks()
    card._l53s_y = height(card) + tokens.SPACE_M
    alive().append(card)
    if len(app._toasts) > _TOAST_MAX:
        app._toasts[0]._l53s_close()
    stack()
    card.lift()
    for w in (card, body, *lines):
        w.bind("<Button-1>", lambda e: close(), add="+")
    card.after(ms, close)
    return card


def ask(app, title, text, buttons=(("yes", "primary"), ("no", "ghost")), danger=False):
    """Ask a question in a dialog that looks like the app. buttons: (text key, kind), the
    last one is what Esc means. With danger=True the last, safe button has the focus.
    Returns the chosen text key."""
    safe = buttons[-1][0]
    if getattr(app, "veil", None) is not None:
        app.veil.drop()                    # nothing may lie over the dialog
    try:
        dlg = ctk.CTkToplevel(app)
    except Exception:                      # keep the question answerable whatever happens
        return buttons[0][0] if messagebox.askyesno(title, text) else safe
    result = {"key": safe}
    dlg.title(title)
    dlg.resizable(False, False)
    dlg.transient(app)
    card = ctk.CTkFrame(dlg, border_width=1, border_color=C.danger if danger else C.line)
    card.pack(fill="both", expand=True, padx=1, pady=1)
    label(card, f"> {title.upper()}", color=C.danger if danger else C.accent, size=16,
          bold=True).pack(anchor="w", padx=tokens.SPACE_XL, pady=(tokens.SPACE_XL, tokens.SPACE_S))
    label(card, text, wraplength=460, justify="left").pack(anchor="w", padx=tokens.SPACE_XL)
    row = ctk.CTkFrame(card, fg_color="transparent")
    row.pack(fill="x", padx=tokens.SPACE_XL, pady=tokens.SPACE_XL)

    def choose(key):
        result["key"] = key
        dlg.destroy()
    made = []
    for key, kind in buttons:
        b = button(row, t(key), lambda k=key: choose(k), kind="danger" if danger and kind == "primary" else kind,
                   width=120)
        made.append(b)
    for b in reversed(made):
        b.pack(side="right", padx=(tokens.SPACE_S, 0))
    focus = {"i": len(made) - 1 if danger else 0}

    def mark(step=0):
        focus["i"] = (focus["i"] + step) % len(made)
        for i, b in enumerate(made):
            b.configure(border_width=3 if i == focus["i"] else 1)
        return "break"
    for seq, func in (("<Return>", lambda e: choose(buttons[focus["i"]][0])), ("<Escape>", lambda e: choose(safe)),
                      ("<Right>", lambda e: mark(1)), ("<Left>", lambda e: mark(-1)),
                      ("<Tab>", lambda e: mark(1)), ("<Shift-Tab>", lambda e: mark(-1))):
        dlg.bind(seq, func)
    mark()
    dlg.update_idletasks()
    w, h = dlg.winfo_reqwidth(), dlg.winfo_reqheight()
    x = app.winfo_rootx() + (app.winfo_width() - w) // 2
    y = app.winfo_rooty() + (app.winfo_height() - h) // 3
    tk.Wm.geometry(dlg, f"+{max(0, x)}+{max(0, y)}")

    def ready():
        if dlg.winfo_exists():
            dlg.lift()
            dlg.focus_force()
            try:
                dlg.grab_set()
            except tk.TclError:            # not on screen yet
                dlg.after(30, ready)
    dlg.after(30, ready)
    app._painting = False                  # the click may have come while something was painted
    app.wait_window(dlg)
    return result["key"]


def popup(parent):
    """An empty menu in the colors of the app."""
    return tk.Menu(parent, tearoff=0, bg=C.panel, fg=C.text, activebackground=C.tint, activeforeground=C.accent, bd=0,
                   font=(brand.family(), tokens.FONT_HINT - 1))


def show_menu(menu, x, y):
    """Open a menu at this place of the screen."""
    try:
        menu.tk_popup(x, y)
    finally:
        menu.grab_release()


def show_bar(view, need):
    """Show or hide view.scrollbar in the grid column next to its content."""
    if need != view._bar:
        view._bar = need
        if need:
            view.scrollbar.grid(row=0, column=1, sticky="ns", pady=2, padx=(0, 2))
        else:
            view.scrollbar.grid_remove()


def copy_text(widget, text, flash=None):
    """Put text on the clipboard and say so. flash: a label that lights up for a moment."""
    app = widget._root()
    app.clipboard_clear()
    app.clipboard_append(text)
    toast(app, t("copied"), "ok", 1500)
    if flash is not None:
        old = flash.cget("text_color")
        flash.configure(text_color=C.text if old == C.accent else C.accent)
        flash.after(300, lambda: flash.winfo_exists() and flash.configure(text_color=old))


def copyable(widget, get_text):
    """Clicking the widget copies get_text()."""
    def click(_):
        if text := get_text():
            copy_text(widget, text, widget)
    widget.configure(cursor="hand2")
    widget.bind("<Button-1>", click, add="+")
    tooltip(widget, "tip_copy")
    return widget


# ── background work ──
class _Busy:
    """What the user sees of a running job: its button (dots, or CANCEL) and the entry in
    the status bar. Restores the button exactly afterwards."""
    NOTIFY_AFTER = 10

    def __init__(self, owner, b, cancel, text):
        self.app, self.owner, self.button, self.cancel = owner._root(), owner, b, cancel
        self.progress = self.thread = None
        self.started = time.monotonic()
        self.old = {k: b.cget(k) for k in ("text", "command", "fg_color", "hover_color",
                                           "border_color", "text_color")}
        self.name = self.old["text"].strip("[ ]")
        self.text = text or self.name.lower()
        b._l53s_busy, b._l53s_hover = self, None
        if cancel is not None:
            b.configure(text=bracket(t("cancel")), command=self.stop_request, **_kind_style("danger"))
        else:
            b.configure(state="disabled")
            self.dots(0)
        self.app.jobs_running.append(self)

    def stop_request(self):
        self.cancel.set()
        self.button.configure(state="disabled")

    def abandon(self):
        """What it was for goes away: stop it as far as possible, and forget it."""
        if self.cancel is not None:
            self.cancel.set()
        if self in self.app.jobs_running:
            self.app.jobs_running.remove(self)

    def dots(self, n):
        b = self.button
        if getattr(b, "_l53s_busy", None) is not self or not b.winfo_exists():
            return
        moving = self.app.anim.enabled
        b.configure(text=bracket(f"{self.name} {'·' * (n % 3 + 1 if moving else 3):<3}"))
        if moving:
            b.after(300, self.dots, n + 1)

    def end(self):
        b, app = self.button, self.app
        if self in app.jobs_running:
            app.jobs_running.remove(self)
        if b.winfo_exists():
            b._l53s_busy = None
            b.configure(state="normal", **self.old)
        if time.monotonic() - self.started > self.NOTIFY_AFTER:
            app.notify_done()


def is_busy(b):
    return getattr(b, "_l53s_busy", None) is not None


class UiJobs:
    """Background work for widgets (Page, BrandApp). Tk may only be touched from the main
    thread, so worker threads just put callables into one queue; a single main-thread
    timer runs them, and it only ticks while jobs are open."""
    _UI_MS = 50             # while there is something to do
    _ui_idle_ms = _UI_MS    # while a job is open but silent; a page may set this higher

    def _ui_init(self):
        self._ui_calls = CallQueue()
        self._ui_open = 0
        self._ui_timer = None
        self._ui_awake = 0.0

    def post(self, func, *args):
        """From any thread: run func(*args) in the main thread. Only while a job is open
        (inside bg(), or between ui_begin() and ui_end())."""
        self._ui_calls.put(func, *args)

    def throttled(self, func, every=0.1):
        """A version of post(func, …) for progress callbacks that fire very often. The
        newest call is always delivered, see CallQueue.throttled."""
        return self._ui_calls.throttled(func, every)

    def ui_begin(self):
        """Main thread: a job starts, keep the queue timer running until ui_end()."""
        self._ui_open += 1
        self.ui_wake()

    def ui_end(self):
        self._ui_open -= 1

    def ui_wake(self):
        """Main thread: output is expected any moment, so look for it at the fast pace
        for a second even if _ui_idle_ms is higher."""
        self._ui_awake = time.monotonic() + 1
        if self._ui_timer is None or not self._ui_soon:              # don't put off one that is due anyway
            self._ui_cancel()
            self._ui_next(True)

    def _ui_next(self, soon):
        self._ui_soon = soon
        self._ui_timer = self.after(self._UI_MS if soon else self._ui_idle_ms, self._ui_drain)

    def _ui_drain(self):
        self._ui_timer = None
        stop = time.monotonic() + 0.04          # a flood of output must not freeze the window
        while time.monotonic() < stop:
            job = self._ui_calls.next()
            if job is None:
                break
            self._ui_awake = time.monotonic() + 1
            try:
                job[0](*job[1])
            except Exception:
                self._report_exception()
            try:
                if not self.winfo_exists():
                    return
            except tk.TclError:            # that was the end of the whole app
                return
        waiting = not self._ui_calls.empty()
        if self._ui_timer is None and (self._ui_open > 0 or waiting):
            self._ui_next(waiting or time.monotonic() < self._ui_awake)

    def _ui_cancel(self):
        if self._ui_timer is not None:
            try:
                self.after_cancel(self._ui_timer)
            except tk.TclError:
                pass
            self._ui_timer = None

    def toast(self, text, kind="ok", ms=3000, detail=""):
        return toast(self._root(), text, kind, ms, detail)

    def _job_failed(self, error):
        key, detail = error_key(error), error_detail(error)
        self.toast(t(key) if key else t("error", detail), "err", 6000, detail if key else "")

    def bg(self, work, done, *disable, always=None, failed=None, cancel=None, cancelled=None, busy=None, text=None):
        """Run work() in a thread, then in the main thread: always() (success or not),
        followed by done(result), failed(error) or, after a cancel, cancelled(). Without
        `failed`, an error is shown as a message. The `disable` buttons are locked while it
        runs. busy: the button that started it, it shows that something is going on; with
        cancel=threading.Event() it turns into CANCEL and work(cancel) gets the event.
        text: how the status bar calls the job."""
        if busy is not None and is_busy(busy):
            return                         # this button's job is still running
        for b in disable:
            b.configure(state="disabled")
        shown = _Busy(self, busy, cancel, text) if busy is not None else None
        self.ui_begin()

        def finish(result, error):
            self.ui_end()
            if shown:
                shown.end()
            for b in disable:
                if b.winfo_exists():
                    b.configure(state="normal")
            if always:
                always()
            if error is None:
                done(result)
            elif isinstance(error, Cancelled):
                if cancelled:
                    cancelled()
            else:
                (failed or self._job_failed)(error)

        def run():
            try:
                result, error = (work() if cancel is None else work(cancel)), None
            except Exception as e:
                result, error = None, e
            self.post(finish, result, error)
        thread = threading.Thread(target=run, daemon=True)
        if shown:
            shown.thread = thread
        thread.start()

    def job_progress(self, b, frac):
        """Main thread: tell the status bar how far the job of button b is (0…1)."""
        if is_busy(b):
            b._l53s_busy.progress = frac


# ── terminal ──
class Terminal(ctk.CTkTextbox):
    MAX_LINES = 5000

    def __init__(self, parent, host=HOST, **kw):
        self._follow = True                # stay at the end unless the user scrolls up
        self._pill = self._hint = None
        super().__init__(parent, font=font(tokens.FONT_BODY), wrap="none", **kw)
        self.host = host
        for tag, color in (("prompt", C.muted), ("ok", C.accent), ("warn", C.warn), ("err", C.danger),
                           ("hl", C.accent), ("dim", C.muted), ("flash", C.accent)):
            self.tag_config(tag, foreground=color)
        self.tag_config("copy", underline=False)
        self.tag_bind("copy", "<Enter>", lambda e: self.configure(cursor="hand2"))
        self.tag_bind("copy", "<Leave>", lambda e: self.configure(cursor="xterm"))
        self.tag_bind("copy", "<Button-1>", self._copy_clicked)
        self._progress_active = False
        self._links, self._link_no = {}, 0     # tag → [(event, Tcl command)] of the links on screen
        self.configure(state="disabled")
        no_flush(self._y_scrollbar)
        no_flush(self._x_scrollbar)
        # everything the user can scroll with ends in _scrolled()
        self._y_scrollbar.configure(command=self.yview)
        for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>", "<B1-Motion>", "<KeyRelease-Prior>",
                    "<KeyRelease-Next>", "<KeyRelease-Up>", "<KeyRelease-Down>", "<Control-KeyRelease-Home>"):
            self.bind(seq, lambda e: self.after_idle(self._scrolled), add="+")
        self.bind("<End>", lambda e: self.jump_to_end(), add="+")
        self.bind("<Configure>", lambda e: self._follow and self.see("end"), add="+")

    # ── following the output ──
    def yview(self, *args):
        result = super().yview(*args)
        if args:
            self._scrolled()
        return result

    def _at_end(self):
        return super().yview()[1] >= 0.999 or self.dlineinfo("end-1c") is not None

    def _scrolled(self):
        if self.winfo_exists():
            self._follow = self._at_end()
            if self._follow:
                self._show_pill(False)

    def _show_pill(self, on):
        if on and self._pill is None:
            self._pill = ctk.CTkButton(self, text=f"▼ {t('new_output')}", height=26, width=10, font=font(tokens.FONT_HINT),
                                       **_kind_style("primary"), command=self.jump_to_end)
            self._pill.place(relx=1.0, rely=1.0, x=-24, y=-24, anchor="se")
        elif not on and self._pill is not None:
            self._pill.destroy()
            self._pill = None

    def jump_to_end(self):
        self._follow = True
        self._show_pill(False)
        self.see("end")

    def _after_output(self):
        self._trim()
        if self._follow:
            self.see("end")
        else:
            self._show_pill(True)

    # ── output ──
    def hint(self, text):
        """A dim line in the middle, until there is any output."""
        self._hint = label(self, text, muted=True, fg_color=C.term, wraplength=420)
        self._hint.place(relx=0.5, rely=0.5, anchor="center")

    def _drop_hint(self):
        if self._hint is not None:
            self._hint.destroy()
            self._hint = None

    def _trim(self):
        """Keep the terminal from growing without bound: drop the oldest lines once
        it passes MAX_LINES (streaming a chatty shell can print tens of thousands)."""
        try:
            total = int(self.index("end-1c").split(".")[0])
            if total > self.MAX_LINES + 200:
                self.delete("1.0", f"{total - self.MAX_LINES}.0")
                self._drop_links([name for name in self._links if not self.tag_ranges(name)])
        except tk.TclError:
            pass

    def _put(self, text, tag=None):
        self._drop_hint()
        self.configure(state="normal")
        if self._progress_active:              # the live progress line has no line break yet
            self.insert("end", "\n")
            self._progress_active = False
        self.insert("end", text, tag)
        self._after_output()
        self.configure(state="disabled")

    def progress(self, text):
        """Show a single live progress line, replacing the previous one instead of
        printing a new line each time (used for download progress)."""
        self._drop_hint()
        self.configure(state="normal")
        if self._progress_active:
            self.delete("end-1l linestart", "end-1c")
        elif not self.index("end-1c").endswith(".0"):
            self.insert("end", "\n")
        self.insert("end", text, "dim")
        self._progress_active = True
        self._after_output()
        self.configure(state="disabled")

    def out_copy(self, before, value, after="", tag=None):
        """A line in which a click on `value` copies it."""
        self._put(before, tag)
        self._put(value, ("copy", tag) if tag else "copy")
        self._put(after + "\n", tag)

    def out_link(self, before, value, command, after="", tag=None):
        """A line in which a click on `value` runs command()."""
        self._link_no += 1
        name = f"link{self._link_no}"

        def look(cursor, underline):
            return lambda e: (self.configure(cursor=cursor), self.tag_config(name, underline=underline))
        self._links[name] = [(event, self._textbox.tag_bind(name, event, func)) for event, func in (
            ("<Enter>", look("hand2", True)), ("<Leave>", look("xterm", False)),
            ("<Button-1>", lambda e: self.after_idle(command)))]
        self._put(before, tag)
        self._put(value, (name, tag) if tag else name)
        self._put(after + "\n", tag)

    def _drop_links(self, names):
        """The text stays, the link goes, with its Tcl commands: they would pile up otherwise."""
        for name in names:
            for event, command in self._links.pop(name):
                self._textbox.tag_unbind(name, event, command)
            self._textbox.tag_delete(name)
        if names:
            self.configure(cursor="xterm")     # the pointer may still be on one of them

    def _copy_clicked(self, event):
        found = self.tag_prevrange("copy", f"@{event.x},{event.y} + 1c")
        if found:
            copy_text(self, self.get(*found))
            self.tag_add("flash", *found)
            self.after(300, lambda: self.winfo_exists() and self.tag_remove("flash", "1.0", "end"))

    def run(self, command):
        """Show a prompt line with the command in an empty terminal, or below a separator
        if the user wants to keep the output of earlier runs."""
        keep = self._root().tool_settings["term_keep_output"] and self.compare("end-1c", ">", "1.0")
        self._drop_links(list(self._links))
        if keep:
            self.jump_to_end()
            self._put(f"\n── {time.strftime('%H:%M:%S')} ──\n", "dim")
        else:
            self.clear()
        self.mark_set("run", "end-1c")
        self.mark_gravity("run", "left")
        self._put(f"{self.host}@{brand_tool()}:~$ ", "prompt")
        self._put(command + "\n", "hl")

    def to_run(self):
        """Scroll to where the output of the last run() starts."""
        self.update_idletasks()
        self._textbox.yview("run")
        self._scrolled()

    def out(self, text="", tag=None):
        self._put(text + "\n", tag)

    def clear(self):
        self._drop_hint()
        self._drop_links(list(self._links))
        self.configure(state="normal")
        self.delete("1.0", "end")
        self._progress_active = False
        self._follow = True
        self._show_pill(False)
        self.configure(state="disabled")

    def ok(self, text):
        self.out(f"[+] {text}", "ok")

    def info(self, text):
        self.out(f"[*] {text}", "dim")

    def warn(self, text):
        self.out(f"[!] {text}", "warn")

    def err(self, text, detail=""):
        self.out(f"[-] {text}", "err")
        if detail:
            self.out(f"    {detail}", "dim")

    def error(self, error, prefix=""):
        """Explain an exception; the technical message goes on a dim second line."""
        key, detail = error_key(error), error_detail(error)
        self.err(prefix + (t(key) if key else detail), detail if key else "")


_tool = {"name": "tool"}


def brand_tool():
    return _tool["name"]


class Console(Terminal):
    """The window of a console: shows its screen and passes on every key, as Windows Terminal
    does. on_input(text, pasted) gets what the user types, on_resize(cols, rows) how much fits in;
    show() draws what Screen.take() returns. What doesn't fit any more can be scrolled back to."""
    # name of the key → the end of its escape code: a letter, or a number in front of "~"
    KEYS = {"Up": "A", "Down": "B", "Right": "C", "Left": "D", "Home": "H", "End": "F",
            "Insert": 2, "Delete": 3, "Prior": 5, "Next": 6, "F1": "P", "F2": "Q", "F3": "R", "F4": "S",
            "F5": 15, "F6": 17, "F7": 18, "F8": 19, "F9": 20, "F10": 21, "F11": 23, "F12": 24}
    SHIFT, CTRL, ALT = 0x1, 0x4, 0x20000 if os.name == "nt" else 0x8

    def __init__(self, parent, on_input, on_resize, **kw):
        self._on_input, self._on_resize, self._size, self._sizing = on_input, on_resize, None, None
        super().__init__(parent, **kw)
        self._first = self._count = 0      # the number of the line at the top of the widget, and how many there are
        self._app_keys = False
        self._ansi, self._styles, self._most_styles = brand.ansi_palette(), set(), self.MAX_STYLES
        inner = self._textbox
        inner.configure(spacing1=0, spacing2=0, spacing3=0, takefocus=True)
        for event in ("<End>", "<Control-c>", "<Control-C>"):
            inner.unbind(event)
        inner.bind("<Key>", self._key)
        inner.bind("<<Paste>>", self._paste)
        inner.bind("<Button-1>", lambda e: inner.focus_set(), add="+")
        inner.bind("<Button-3>", self._right_click)
        for event, color in (("<FocusIn>", C.accent), ("<FocusOut>", C.line)):
            inner.bind(event, lambda e, color=color: inner.tag_config("cursor", background=color), add="+")
        inner.tag_config("cursor", background=C.line, foreground=C.term)
        tk.Misc.bind(self, "<Configure>", self._fit_soon, add="+")

    # ── size ──
    def _check_if_scrollbars_needed(self, event=None, continue_loop=False):
        """No bar at the bottom: a line is never longer than the console is wide, at most a few
        pixels because of a character from another font."""
        need = self._textbox.yview() != (0.0, 1.0)
        if need != bool(self._y_scrollbar.winfo_ismapped()):
            self._hide_y_scrollbar = not need
            self._create_grid_for_text_and_scrollbars(re_grid_y_scrollbar=True)
        if continue_loop:
            self.after(self._scrollbar_update_time, lambda: self._check_if_scrollbars_needed(continue_loop=True))

    def fitting(self):
        """(columns, rows) that fit in beside the scrollbar, whether it is there now or not. None
        before the widget has a size."""
        if self.winfo_width() < 50 or self.winfo_height() < 30:
            return None
        f, about = ctk.ScalingTracker.get_widget_scaling(self), self._textbox.tk.call
        letters = self._textbox.cget("font")             # not as a tk Font: that rounds its size
        wide, high = int(about("font", "measure", letters, "0" * 50)) / 50, int(about("font", "metrics", letters, "-linespace"))
        edge = f * max(self._corner_radius, self._border_width + self._border_spacing)
        room = self.winfo_height() - 2 * edge - 2 * int(self._textbox.cget("pady"))
        rows = max(3, int(room / high))
        # what is left over goes above the text: a part of a line would look out there
        self._textbox.grid_configure(pady=(round(edge + max(0, room - rows * high)), 0))
        bar = f * self._y_scrollbar.cget("width") + 6
        return max(20, int((self.winfo_width() - 2 * edge - bar - 4) / wide)), rows

    def _fit_soon(self, _=None):
        if self._sizing is not None:
            self.after_cancel(self._sizing)
        self._sizing = self.after(120, self._fit)        # not for every pixel while the window is dragged

    def _fit(self):
        self._sizing = None
        size = self.fitting()
        if size and size != self._size:
            self._size = size
            self._on_resize(*size)

    # ── what the console shows ──
    def reset(self):
        """Empty, for another console."""
        self.clear()
        self._first = self._count = 0

    MAX_STYLES = 512                       # Tk gets slow with thousands of tags

    @staticmethod
    def _soft(color):
        """32 steps for red, green and blue: nobody sees the difference, and there are fewer tags."""
        if not isinstance(color, str):
            return color
        return "#" + "".join(f"{round(int(color[i:i + 2], 16) / 255 * 31) * 255 // 31:02x}" for i in (1, 3, 5))

    def _drop_styles(self):
        """Forget the looks that no line uses any more."""
        inner = self._textbox
        for name in [name for name in self._styles if not inner.tag_nextrange(name, "1.0")]:
            inner.tag_delete(name)
            self._styles.discard(name)
        self._most_styles = max(self.MAX_STYLES, 2 * len(self._styles))

    def _tags(self, style, cursor):
        if cursor:
            return ("cursor",)
        style = (self._soft(style[0]), self._soft(style[1]), *style[2:])
        if not any(style):                 # also 0: black letters, but they are not False
            if style[0] is None and style[1] is None:
                return ()
        name = "vt" + repr(style)
        if name not in self._styles:
            self._styles.add(name)
            fg, bg = brand.console_colors(self._ansi, *style[:4], style[5])
            look = {"foreground": fg} if fg else {}
            if bg:
                look["background"] = bg
            self._textbox.tag_config(name, underline=style[4], overstrike=style[6], **look)
            for above in ("cursor", "sel"):
                self._textbox.tag_raise(above)
        return (name,)

    def show(self, screen):
        """Draw what has changed."""
        inner, first, lines = self._textbox, self._first, screen.lines
        self._app_keys = screen.app_keys
        if len(self._styles) > self._most_styles:
            self._drop_styles()
        self._drop_hint()
        inner.configure(state="normal")
        if self._count and screen.first >= first + self._count:
            inner.delete("1.0", "end")
            self._count = 0
        elif screen.first > first and self._count:
            inner.delete("1.0", f"{screen.first - first + 1}.0")
            self._count -= screen.first - first
        first = self._first = max(first, screen.first) if self._count else screen.first
        end = first + self._count
        if screen.end < end:               # the window has become lower
            inner.delete(f"{screen.end - first}.0 lineend", "end-1c")
            end, self._count = screen.end, screen.end - first
        new = []
        for number, runs in lines:
            content = [part for text, style, cursor in runs for part in (text, self._tags(style, cursor))]
            if number >= end:
                new += ["\n", (), *content] if new or self._count else content
                self._count += 1
            else:
                at = f"{number - first + 1}.0"
                inner.delete(at, f"{at} lineend")
                if content:
                    inner.insert(at, *content)
        if new:
            inner.insert("end-1c", *new)
        inner.configure(state="disabled")
        if self._follow:
            inner.see("end")
            inner.xview_moveto(0)
        elif new:
            self._show_pill(True)

    # ── keys ──
    def _code(self, event):
        """What a terminal sends for this key; None: it isn't one for the console."""
        key, char, state = event.keysym, event.char, event.state
        shift, ctrl, alt = bool(state & self.SHIFT), bool(state & self.CTRL), bool(state & self.ALT)
        if ctrl and alt and char and char.isprintable():
            return char                    # AltGr: @ \\ | € { [ ] }
        if key == "F1" or (key in ("Left", "F4") and alt) or (key in ("Tab", "ISO_Left_Tab") and ctrl):
            return None                    # keys of the app (see keys.SHORTCUTS) and of Windows
        if key == "Return" or key == "KP_Enter":
            return "\r"
        if key == "BackSpace":
            return "\x08" if ctrl else "\x7f"
        if key == "ISO_Left_Tab" or (key == "Tab" and shift):
            return "\x1b[Z"
        if key in self.KEYS:
            end, more = self.KEYS[key], 1 + shift + 2 * alt + 4 * ctrl
            if isinstance(end, int):
                return f"\x1b[{end};{more}~" if more > 1 else f"\x1b[{end}~"
            if more > 1:
                return f"\x1b[1;{more}{end}"
            return ("\x1bO" if self._app_keys or end in "PQRS" else "\x1b[") + end
        if ctrl:
            if key == "space":
                return "\x00"
            return char if char and char < " " and key.lower() not in ("k", "f") else None
        if not char:
            return None
        return "\x1b" + char if alt else char

    def _key(self, event):
        ctrl, chosen = event.state & self.CTRL, self._textbox.tag_ranges("sel")
        key = event.keysym.lower()
        if ctrl and (key == "insert" or key == "c" and (chosen or event.state & self.SHIFT)):
            self._copy()
            return "break"
        if key == "insert" and event.state & self.SHIFT or key == "v" and ctrl and event.char == "\x16":
            return self._paste()
        code = self._code(event)
        if code is None:
            return None
        self._textbox.tag_remove("sel", "1.0", "end")
        self.jump_to_end()
        self._on_input(code, False)
        return "break"

    def _copy(self):
        chosen = self._textbox.tag_ranges("sel")
        if chosen:
            self.clipboard_clear()         # a console fills its lines up with spaces
            self.clipboard_append("\n".join(line.rstrip() for line in self._textbox.get(*chosen).split("\n")))
            self._textbox.tag_remove("sel", "1.0", "end")

    def _paste(self, _=None):
        try:
            text = self.clipboard_get()
        except tk.TclError:                # empty, or a picture
            text = ""
        if text:
            self.jump_to_end()
            self._on_input(text, True)
        return "break"

    def _right_click(self, _):
        """As in every console: copies what is selected, otherwise pastes."""
        self._textbox.focus_set()
        if self._textbox.tag_ranges("sel"):
            self._copy()
        else:
            self._paste()
        return "break"


class ScrollFrame(ctk.CTkScrollableFrame):
    """Scrollable frame whose scrollbar only shows up when the content is taller than the view."""
    every = weakref.WeakSet()              # for when_settled()

    def __init__(self, parent, **kw):
        self._bar_shown = True
        self._goal = motion.ScrollTarget()
        self._step_job = self._last_job = self._size = None
        super().__init__(parent, **kw)
        no_flush(self._scrollbar)
        self._parent_canvas.configure(yscrollincrement=1)
        self._scrollbar.configure(command=self._bar_moved)
        # instead of customtkinter's own, which redraws the canvas for every move as well
        tk.Misc.bind(self, "<Configure>", self._resized)
        self._parent_canvas.bind("<Configure>", lambda e: _layout_soon(self, self.decide_bar), add="+")
        ScrollFrame.every.add(self)

    # ── scrolling ──
    # The content is one tall window full of other windows. When it moves, Windows copies what
    # is on the screen and only asks for the rest to be painted; another move before that is
    # done copies the gaps and the old rows along. So there is no glide in here: one jump to
    # the newest target, everything painted, and only then the next one.
    WHEEL_PX = 60              # per notch

    def _mouse_wheel_all(self, event):
        inside = getattr(self, "_check_if_valid_scroll", None) or self.check_if_master_is_canvas
        if self._shift_pressed or not self.winfo_exists():
            return super()._mouse_wheel_all(event)
        if inside(event.widget):
            notches = {4: 1, 5: -1}.get(event.num) or event.delta / 120
            self.scroll_by(-notches * self._apply_widget_scaling(self.WHEEL_PX))

    def _most(self):
        return self.winfo_height() - self._parent_canvas.winfo_height()

    def scroll_by(self, pixels):
        """Scroll by so many pixels; what comes in during a step adds up."""
        self._goal.by(pixels, self._parent_canvas.canvasy(0), self._most())
        self._step_soon()

    def scroll_to(self, y):
        self._goal.to(y, self._most())
        self._step_soon()

    def _step_soon(self):
        # a timer: it comes after the events that are waiting already, and never within paint_now()
        if self._step_job is None:
            self._step_job = self.after(1, self._step)

    def _step(self):
        self._step_job = None
        y = self._goal.take() if self.winfo_exists() else None
        canvas = self._parent_canvas
        if y is None or y == (now := round(canvas.canvasy(0))):
            return
        view = canvas.winfo_id()
        winapi.drawing(view, False)
        try:
            canvas.yview_scroll(y - now, "units")      # one unit is one pixel
            canvas.update_idletasks()                  # only this really moves the content
        finally:
            winapi.drawing(view, True)
        paint_now(canvas)
        if self._goal.target is not None:
            self._step_soon()
        if self._last_job is not None:
            self.after_cancel(self._last_job)
        self._last_job = self.after(80, self._once_more)

    def destroy(self):
        for job in (self._step_job, self._last_job):
            if job is not None:
                self.after_cancel(job)
        super().destroy()

    def _once_more(self):
        """A safety net once the scrolling is over."""
        self._last_job = None
        paint_now(self._parent_canvas)

    def _bar_moved(self, how, amount, *_):
        """The scrollbar was dragged ("moveto", 0…1) or the wheel was turned over it."""
        if how == "moveto":
            self.scroll_to(float(amount) * self.winfo_height())
        else:
            self.scroll_by(motion.wheel_pixels(float(amount), self._apply_widget_scaling(self.WHEEL_PX)))

    def _resized(self, event):
        """The content has another size. (A mere move, i.e. scrolling, arrives here as well.)"""
        if event.widget is self and (event.width, event.height) != self._size:
            self._size = event.width, event.height
            self._parent_canvas.configure(scrollregion=self._parent_canvas.bbox("all"))
            _layout_soon(self, self.decide_bar)

    def _create_grid(self):
        super()._create_grid()
        self._bar_shown = True
        _layout_soon(self, self.decide_bar)

    def bar_state(self):
        return self._bar_shown

    def decide_bar(self):
        """Show or hide the scrollbar as the content needs it now.

        It can't alternate: with the bar the texts have less room and only get taller, so what
        doesn't fit without the bar never fits with it."""
        try:
            seen = self._parent_canvas.winfo_height()
            if seen <= 1:
                return                     # never placed so far
            need = self.winfo_reqheight() > seen
            if need == self._bar_shown:
                return
            self._bar_shown = need
            pad = self._apply_widget_scaling(self._parent_frame.cget("corner_radius") + self._parent_frame.cget("border_width"))
            if need:
                self._scrollbar.grid()
                self._parent_canvas.grid_configure(padx=(pad, 0))
            else:
                self._scrollbar.grid_remove()
                self._parent_canvas.grid_configure(padx=(pad, pad + 1))
        except tk.TclError:
            pass


def page_title(page):
    """The translated name of a Page class or instance."""
    return t(page.title_key or page.key)


class Page(UiJobs, ctk.CTkFrame):
    """Base class for a tool page. Set `key` (text key for title, `d_`+key for the subtitle)
    and implement build(): input panel(s), an action_row(), then the output with an
    empty_state(). Set initial_focus to the field that gets the focus when the page opens."""
    key = ""
    title_key = ""         # only if the title uses another text key than `key`
    initial_focus = None
    term = None

    def __init__(self, master):
        super().__init__(master, fg_color="transparent")
        self.jobs = set()
        self._ui_init()
        head = ctk.CTkFrame(self, fg_color="transparent")
        head.pack(fill="x", pady=(0, tokens.SPACE_L))
        title = page_title(self).upper().replace(" ", "_")
        trow = ctk.CTkFrame(head, fg_color="transparent")
        trow.pack(fill="x")
        ctk.CTkLabel(trow, text=f"> {title}", text_color=C.accent,
                     font=font(tokens.FONT_TITLE, "bold")).pack(side="left")
        app = self.winfo_toplevel()
        fav = self.key in getattr(app, "favorites", set())
        self._fav_star = ctk.CTkButton(
            trow, text=("★" if fav else "☆"), width=36, height=36, corner_radius=2,
            fg_color="transparent", hover_color=C.tint, font=font(18),
            text_color=(C.accent if fav else C.muted), command=self._toggle_fav)
        self._fav_star.pack(side="right")
        tooltip(self._fav_star, "tip_star")
        sub = label(head, f"// {t('d_' + self.key)}", muted=True, size=tokens.FONT_SUBTITLE, anchor="w")
        auto_wrap(sub, 8).pack(anchor="w")
        ctk.CTkFrame(head, height=1, fg_color=C.line, corner_radius=0).pack(fill="x", pady=(10, 0))
        self.build()

    @property
    def settings(self):
        """The tool's own settings (ToolSettings)."""
        return self._root().tool_settings

    def _toggle_fav(self):
        app = self.winfo_toplevel()
        if hasattr(app, "toggle_favorite"):
            app.toggle_favorite(self.key)

    def set_fav_star(self, on):
        """Update this page's header star without rebuilding the page."""
        star = getattr(self, "_fav_star", None)
        if star is not None and star.winfo_exists():
            star.configure(text=("★" if on else "☆"), text_color=(C.accent if on else C.muted))

    def build(self):
        pass

    def on_shown(self):
        """The page is on screen and stands still: live values, timers and scans start here."""

    def on_hidden(self):
        """Another page has taken its place."""

    # ── layout ──
    def panel(self, parent=None, expand=False):
        p = ctk.CTkFrame(parent or self, border_width=1)
        p.pack(fill="both" if expand else "x", expand=expand, pady=(0, tokens.SPACE_M))
        return p

    def scroll_panels(self, keep=150):
        """A parent for panels that scrolls once the window is too low for them, so that at
        least `keep` stays for the output below. Only as high as its content otherwise."""
        box = ScrollFrame(self, fg_color="transparent", corner_radius=0, height=1)
        box.pack(fill="x")

        def fit():
            f = ctk.ScalingTracker.get_widget_scaling(self)
            head = self.winfo_children()[0]
            room = self.winfo_height() - head.winfo_reqheight() - (keep + tokens.SPACE_L) * f
            height = max(120 * f, min(box.winfo_reqheight(), room))
            if abs(height - box.fitted) > 1:
                box.fitted = height
                box.configure(height=height / f)
        box.fitted = 0
        for w in (self, box):
            tk.Misc.bind(w, "<Configure>", lambda e: e.widget in (self, box) and _layout_soon(self, fit), add="+")
        return box

    def row(self, parent, pady=None, padx=None):
        r = ctk.CTkFrame(parent, fg_color="transparent")
        r.pack(fill="x", padx=tokens.SPACE_L if padx is None else padx,
               pady=(tokens.SPACE_M, tokens.SPACE_M) if pady is None else pady)
        return r

    def field(self, parent, name, width=0):
        """The `NAME>` in front of an input."""
        lab = label(parent, f"{name}>", color=C.accent, bold=True, width=width, anchor="w")
        lab.pack(side="left", padx=(0, tokens.SPACE_S))
        return lab

    def note_line(self, parent, text, pady=(0, 8), color=None):
        """A hint below the inputs that wraps with the window."""
        lab = label(parent, text, muted=color is None, color=color, size=tokens.FONT_SMALL, anchor="w")
        auto_wrap(lab).pack(anchor="w", padx=tokens.SPACE_L, pady=pady)
        return lab

    def action_row(self, primary, secondary=(), danger=(), parent=None):
        """The row with a page's actions, always in the same order: the main action and the
        secondary ones on the left, destructive ones on the right. Each action is (text,
        command). Returns (row, [buttons in that order])."""
        r = self.row(parent or self, (tokens.SPACE_XS, tokens.SPACE_L))
        made = [button(r, *primary, width=150)]
        made[0].pack(side="left")
        for text, command in secondary:
            made.append(button(r, text, command, kind="ghost"))
            made[-1].pack(side="left", padx=(tokens.SPACE_S, 0))
        for text, command in danger:
            made.append(button(r, text, command, kind="danger"))
            made[-1].pack(side="right", padx=(tokens.SPACE_XL, 0))
        return r, made

    def terminal(self):
        term = Terminal(self)
        term.pack(fill="both", expand=True)
        return term

    def empty_state(self, widget, text_key):
        """Say what will appear here, until the first output."""
        if isinstance(widget, Terminal):
            return widget.hint(t(text_key))
        lab = label(widget, t(text_key), muted=True, wraplength=420)
        lab.pack(pady=tokens.SPACE_XL * 2)
        return lab

    # ── files and folders ──
    def quick(self, work, then, busy=None):
        """then(work()) for something that is nearly always done at once, like looking whether a
        path exists. On a network drive that is asleep it takes seconds, and then it goes on in
        the background instead of freezing the window."""
        answer = []

        def run():
            try:
                answer.append((work(), None))
            except Exception as e:
                answer.append((None, e))
        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        thread.join(0.05)

        def result():
            thread.join()
            value, error = answer[0]
            if error is not None:
                raise error
            return value
        if not answer:
            return self.bg(result, then, busy=busy)
        if answer[0][1] is not None:
            return self._job_failed(answer[0][1])
        then(answer[0][0])

    def file_row(self, parent, picked=None, filetypes=(), pady=None):
        """FILE> with CHOOSE FILE. picked() is called after a choice. Returns the StringVar; the
        field itself is var.entry."""
        var = tk.StringVar()
        r = self.row(parent, pady)
        self.field(r, "FILE")

        def pick():
            if chosen := filedialog.askopenfilename(filetypes=[*filetypes, ("*.*", "*.*")] if filetypes else ()):
                var.set(str(Path(chosen)))
                if picked:
                    picked()
        button(r, t("pickfile"), pick, kind="ghost", height=tokens.H_CONTROL).pack(side="right", padx=(tokens.SPACE_S, 0))
        var.entry = ctk.CTkEntry(r, textvariable=var, height=tokens.H_CONTROL)
        var.entry.pack(side="left", fill="x", expand=True)
        return var

    def folder_row(self, parent, default="", parent_pady=None):
        """PATH> with recently used folders, a check while typing, OPEN and BROWSE.
        Returns the StringVar; the field itself is var.entry."""
        var = tk.StringVar(value=str(default))
        r = self.row(parent, parent_pady)
        self.field(r, "PATH")
        button(r, t("browse"), lambda: self._pick_folder(var), kind="ghost",
               height=tokens.H_CONTROL).pack(side="right", padx=(tokens.SPACE_S, 0))
        icon_button(r, "↗", lambda: self._open_folder(var), "tip_open").pack(side="right", padx=(tokens.SPACE_S, 0))
        recent = icon_button(r, "▾", lambda: self._recent_menu(var, recent), "tip_recent")
        recent.pack(side="right", padx=(tokens.SPACE_XS, 0))
        var.entry = ctk.CTkEntry(r, textvariable=var, height=tokens.H_CONTROL)
        var.entry.pack(side="left", fill="x", expand=True)
        job = {"id": None}

        def check():
            job["id"] = None
            raw = var.get()

            def show(ok):
                if raw == var.get() and var.entry.winfo_exists():
                    var.entry.configure(border_color=C.line if ok else C.danger)
            # in a thread: asking for a path on a sleeping network drive can take seconds
            self.bg(lambda: not raw.strip() or Path(raw.strip().strip('"')).expanduser().is_dir(), show,
                    failed=lambda e: show(False))

        def typed(*_):
            if job["id"]:
                self.cancel_later(job["id"])
            job["id"] = self.later(300, check)
        var.trace_add("write", typed)
        return var

    def _pick_folder(self, var):
        if chosen := filedialog.askdirectory(initialdir=var.get() or None):
            var.set(chosen)

    def _open_folder(self, var):
        def show(folder):
            try:
                winapi.explore(folder)
            except OSError as e:
                self._job_failed(e)
        self.with_folder(var, show, remember=False)

    def _recent_menu(self, var, anchor):
        menu = popup(self)
        folders = self.settings["recent_folders"].get(self.key, [])
        for f in folders:
            menu.add_command(label=f, command=lambda f=f: var.set(f))
        if not folders:
            menu.add_command(label=t("no_recent"), state="disabled")
        show_menu(menu, anchor.winfo_rootx(), anchor.winfo_rooty() + anchor.winfo_height())

    def with_folder(self, var, then, busy=None, remember=True):
        """Call then(folder) with the directory in the folder field, or say what is wrong with it.
        An empty field is rejected (never silently falls back to the current working directory,
        which at autostart is C:\\Windows\\System32). busy: the button that was pressed."""
        raw = var.get().strip().strip('"')
        p = Path(raw).expanduser()
        if not raw:
            return self.reject(t("pick_folder"), var.entry)
        if not p.is_absolute():
            return self.reject(t("rel_path"), var.entry)
        def found(there):
            if not there:
                return self.reject(t("nofolder", p), var.entry)
            if remember:
                self.settings.remember_folder(self.key, str(p))
                self._root().save_soon()
            then(p)
        self.quick(p.is_dir, found, busy)

    # ── messages ──
    def reject(self, text, *fields):
        """Say why an input can't be used and mark the field. Returns None."""
        self.toast(text, "warn", 4000)
        for f in fields:
            flag_field(f)

    def say(self, show, text):
        """A longer text in the terminal, which doesn't wrap by itself: show is term.warn, …"""
        width = self.term.winfo_width() / ctk.ScalingTracker.get_widget_scaling(self.term)
        columns = int(width / max(1, self.term.cget("font").measure("0"))) - 9      # [!], margins, scrollbar
        first, *rest = textwrap.wrap(text, max(40, min(columns, 110))) or [""]
        show(first)
        for line in rest:
            self.term.out("    " + line)

    def confirm(self, text, danger=False):
        return ask(self._root(), t("confirm"), text, danger=danger) == "yes"

    def _job_failed(self, error):
        super()._job_failed(error)         # the message goes away, so keep it in the terminal too
        if self.term is not None and not isinstance(self.term, Console):
            self.term.error(error)

    def cancelled(self):
        if self.term is not None:
            self.term.warn(t("cancelled"))
        else:
            self.toast(t("cancelled"), "info")

    # ── keys and timers ──
    def on_enter(self, b, *fields, seq="<Return>"):
        """Enter in one of the fields presses the button, unless its job is still running."""
        def press(_):
            if not is_busy(b):
                b.invoke()
            return "break"
        for f in fields:
            f.bind(seq, press)

    def later(self, ms, func, *args):
        """Like after(), but the job id is dropped from self.jobs once it has run, so
        the set of pending timers doesn't grow without bound on a page that re-arms
        a timer every few hundred milliseconds."""
        holder = {}

        def wrapper():
            self.jobs.discard(holder.get("id"))
            func(*args)
        job = self.after(ms, wrapper)
        holder["id"] = job
        self.jobs.add(job)
        return job

    def cancel_later(self, job):
        """Cancel a timer started with later()."""
        self.jobs.discard(job)
        try:
            self.after_cancel(job)
        except tk.TclError:
            pass

    def destroy(self):
        self._ui_cancel()
        for job in [j for j in self._root().jobs_running if j.owner is self]:
            job.abandon()                  # nobody would hear of it, and nobody could stop it
        for job in list(self.jobs):
            self.cancel_later(job)
        super().destroy()


class Meter(ctk.CTkFrame):
    """Label + thin bar + value text, colored by fill level or always in `color`."""

    def __init__(self, parent, name, color=None):
        super().__init__(parent, fg_color="transparent")
        self.color = color
        top = ctk.CTkFrame(self, fg_color="transparent")
        top.pack(fill="x")
        label(top, name, bold=True).pack(side="left")
        self.value = label(top, "", muted=True)
        self.value.pack(side="right")
        self.bar = ctk.CTkProgressBar(self, height=8)
        self.bar.set(0)
        self.bar.pack(fill="x", pady=(6, 0))

    def set(self, used, total, text, animate=True):
        frac = used / total if total else 0
        smooth_set(self.bar, frac, animate)
        self.bar.configure(progress_color=self.color or brand.level_color(frac))
        self.value.configure(text=f"{text}   {frac * 100:5.1f}%")

    def unknown(self, text):
        """Nothing is measured: say so instead of showing 0 %."""
        smooth_set(self.bar, 0, animate=False)
        self.value.configure(text=text)
