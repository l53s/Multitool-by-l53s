"""Branded building blocks for l53s tool pages."""
import re
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk

from . import brand
from .brand import C
from .i18n import t

HOST = "l53s"


def font(size=13, weight="normal"):
    return ctk.CTkFont(size=size, weight=weight)


def button(parent, text, command, kind="primary", **kw):
    """kind: primary | ghost | danger"""
    kw.setdefault("height", 38)
    style = {"primary": {},
             "ghost": dict(fg_color=C.panel2, hover_color=C.tint, border_color=C.muted, text_color=C.text),
             "danger": dict(fg_color=brand.shade(C.danger, "tint"), hover_color=brand.shade(C.danger, "hover"),
                            border_color=C.danger, text_color=C.danger)}[kind]
    return ctk.CTkButton(parent, text=f"[ {text.upper()} ]", command=command,
                         font=font(13, "bold"), **{**style, **kw})


def label(parent, text, muted=False, size=13, bold=False, color=None, **kw):
    return ctk.CTkLabel(parent, text=text, text_color=color or (C.muted if muted else C.text),
                        font=font(size, "bold" if bold else "normal"), **kw)


def section(parent, text):
    """Small panel heading like '── RAM ─────'."""
    return ctk.CTkLabel(parent, text=f"── {text.upper()} ", text_color=C.accent, font=font(13, "bold"))


class Terminal(ctk.CTkTextbox):
    def __init__(self, parent, host=HOST, **kw):
        super().__init__(parent, font=font(13), wrap="none", **kw)
        self.host = host
        for tag, color in (("prompt", C.muted), ("ok", C.accent), ("warn", C.warn), ("err", C.danger),
                           ("hl", C.accent), ("dim", C.muted)):
            self.tag_config(tag, foreground=color)
        self._ansi_colors = {
            "30": C.muted, "90": C.muted, "31": C.danger, "91": C.danger,
            "32": C.accent, "92": C.accent, "33": C.warn, "93": C.warn,
            "34": "#5aa9ff", "94": "#5aa9ff", "35": C.accent, "95": C.accent,
            "36": "#3fd0c9", "96": "#3fd0c9", "37": C.text, "97": C.text,
        }
        for code, color in self._ansi_colors.items():
            self.tag_config("ansi_" + code, foreground=color)
        self._ansi_tag = None
        self._ansi_buf = ""
        self._progress_active = False
        self.configure(state="disabled")

    MAX_LINES = 5000

    def _trim(self):
        """Keep the terminal from growing without bound: drop the oldest lines once
        it passes MAX_LINES (streaming a chatty shell can print tens of thousands)."""
        try:
            total = int(self.index("end-1c").split(".")[0])
            if total > self.MAX_LINES + 200:
                self.delete("1.0", f"{total - self.MAX_LINES}.0")
        except tk.TclError:
            pass

    def _put(self, text, tag=None):
        self._progress_active = False
        if getattr(self, "_interactive", False):
            # insert output just before the user's current input line, then move
            # the input boundary past it, so whatever they are typing stays at the bottom
            self.insert("input", text, tag)
            self.mark_set("input", "input + %dc" % len(text))
            self._trim()
            self.see("end")
            return
        self.configure(state="normal")
        self.insert("end", text, tag)
        self._trim()
        self.see("end")
        self.configure(state="disabled")

    def progress(self, text):
        """Show a single live progress line, replacing the previous one instead of
        printing a new line each time (used for download progress)."""
        if getattr(self, "_interactive", False):
            return self._put(text + "\n", "dim")
        self.configure(state="normal")
        if self._progress_active:
            self.delete("end-1l linestart", "end-1c")
        elif self.index("end-1c") != "1.0":
            self.insert("end", "\n")
        self.insert("end", text, "dim")
        self._progress_active = True
        self.see("end")
        self.configure(state="disabled")

    def enable_input(self, on_submit):
        """Turn this terminal into an interactive input area: the user can click
        in and type/paste directly; Enter submits the current line(s) via
        on_submit(text). Already-printed output stays read-only."""
        self._on_submit = on_submit
        self._interactive = True
        self.configure(state="normal")
        self.mark_set("input", "end-1c")
        self.mark_gravity("input", "left")
        self.bind("<Return>", self._in_return)
        self.bind("<KeyPress>", self._in_guard)
        self.bind("<BackSpace>", self._in_backspace)
        self.bind("<Delete>", self._in_backspace)

    def _in_return(self, _):
        text = self.get("input", "end-1c")
        self.insert("end", "\n")               # keep the typed command visible
        self.mark_set("input", "end-1c")
        self.see("end")
        if getattr(self, "_on_submit", None):
            self._on_submit(text)
        return "break"

    def _sel_touches_output(self):
        """True if there is a selection that reaches into the read-only output region."""
        try:
            return bool(self.tag_ranges("sel")) and self.compare("sel.first", "<", "input")
        except tk.TclError:
            return False

    def _in_guard(self, event):
        # allow copy (Ctrl+C / Ctrl+Insert) and pure modifier/navigation keys through
        ctrl = bool(event.state & 0x4)
        if ctrl and event.keysym in ("c", "C", "Insert", "a", "A"):
            return
        if event.keysym in ("Left", "Right", "Up", "Down", "Home", "End",
                            "Prior", "Next", "Shift_L", "Shift_R", "Control_L", "Control_R"):
            return
        # a selection that covers old output would be edited/overwritten by this key → block
        if self._sel_touches_output():
            return "break"
        if self.compare("insert", "<", "input"):
            self.mark_set("insert", "end")      # don't let typing edit old output

    def _in_backspace(self, _):
        if self._sel_touches_output():
            return "break"                      # don't delete a selection reaching into output
        if self.compare("insert", "<=", "input"):
            return "break"                      # nothing to delete in the output region

    def run(self, command):
        """Clear and show a prompt line with the command."""
        self.configure(state="normal")
        self.delete("1.0", "end")
        self.configure(state="disabled")
        self._put(f"{self.host}@{brand_tool()}:~$ ", "prompt")
        self._put(command + "\n", "hl")

    def out(self, text="", tag=None):
        self._put(text + "\n", tag)

    def write(self, text, tag=None):
        """Append raw text with no added newline — for streaming a live shell."""
        self._put(text, tag)

    def clear(self):
        self.configure(state="normal")
        self.delete("1.0", "end")
        if getattr(self, "_interactive", False):
            self.mark_set("input", "end-1c")
        else:
            self.configure(state="disabled")

    def write_ansi(self, text):
        """Append text that may contain ANSI escape codes: SGR colors become tags,
        cursor/title/clear sequences are handled or dropped, partial escapes buffered."""
        data = self._ansi_buf + text
        self._ansi_buf = ""
        i, n = 0, len(data)
        while i < n:
            j = data.find("\x1b", i)
            if j == -1:
                self._emit(data[i:])
                break
            if j > i:
                self._emit(data[i:j])
            rest = data[j:]
            if len(rest) < 2:
                self._ansi_buf = rest
                return
            if rest[1] == "[":                       # CSI
                m = re.match(r"\x1b\[([0-9;?]*)([ -/]*[@-~])", rest)
                if not m:
                    if len(rest) < 32:
                        self._ansi_buf = rest
                        return
                    i = j + 1
                    continue
                final = m.group(2)[-1]
                if final == "m":
                    self._apply_sgr(m.group(1))
                elif final == "J":
                    self.clear()
                i = j + m.end()
            elif rest[1] == "]":                     # OSC (window title etc.) -> drop
                # OSC ends with BEL (\x07) or ST (ESC \). Take whichever comes first.
                bel = data.find("\x07", j)
                st = data.find("\x1b\\", j + 2)
                ends = [(pos, length) for pos, length in ((bel, 1), (st, 2)) if pos != -1]
                if not ends:
                    if n - j < 512:
                        self._ansi_buf = rest
                        return
                    i = j + 2
                else:
                    pos, length = min(ends, key=lambda e: e[0])
                    i = pos + length
            else:
                i = j + 2                            # other short escapes -> drop

    def _emit(self, text):
        if text:
            self._put(text, self._ansi_tag)

    def _apply_sgr(self, params):
        codes = params.split(";") if params else ["0"]
        i = 0
        while i < len(codes):
            c = codes[i]
            if c in ("38", "48"):
                # extended color: 38;5;N (256-color) or 38;2;R;G;B (truecolor).
                # We don't render these, but we must skip their parameters so a value
                # like the N in 38;5;33 isn't mistaken for SGR 33 (yellow).
                mode = codes[i + 1] if i + 1 < len(codes) else ""
                i += 3 if mode == "5" else 5 if mode == "2" else 1
                continue
            if c in ("", "0"):
                self._ansi_tag = None
            elif c == "2":
                self._ansi_tag = "dim"
            elif c in self._ansi_colors:
                self._ansi_tag = "ansi_" + c
            i += 1

    def ok(self, text):
        self.out(f"[+] {text}", "ok")

    def info(self, text):
        self.out(f"[*] {text}", "dim")

    def warn(self, text):
        self.out(f"[!] {text}", "warn")

    def err(self, text):
        self.out(f"[-] {text}", "err")


_tool = {"name": "tool"}


def brand_tool():
    return _tool["name"]


class ScrollFrame(ctk.CTkScrollableFrame):
    """Scrollable frame whose scrollbar only shows up when the content is taller than the view."""

    def __init__(self, parent, **kw):
        self._bar_shown = True
        super().__init__(parent, **kw)
        for widget in (self, self._parent_canvas):
            widget.bind("<Configure>", lambda e: self.after_idle(self._autohide), add="+")
        for ms in (50, 300, 1000):
            self.after(ms, self._autohide)

    def _create_grid(self):
        super()._create_grid()
        self._bar_shown = True
        self.after_idle(self._autohide)

    def _autohide(self):
        try:
            if not self.winfo_exists():
                return
            need = self._parent_canvas.yview() != (0.0, 1.0)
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


class Page(ctk.CTkFrame):
    """Base class for a tool page. Set `key` (text key for title, `d_`+key for the subtitle) and implement build()."""
    key = ""
    command = ""

    def __init__(self, master):
        super().__init__(master, fg_color="transparent")
        self.jobs = set()
        head = ctk.CTkFrame(self, fg_color="transparent")
        head.pack(fill="x", pady=(0, 16))
        title = t(self.key).upper().replace(" ", "_")
        trow = ctk.CTkFrame(head, fg_color="transparent")
        trow.pack(fill="x")
        ctk.CTkLabel(trow, text=f"> {title}", text_color=C.accent, font=font(26, "bold")).pack(side="left")
        app = self.winfo_toplevel()
        fav = self.key in getattr(app, "favorites", set())
        self._fav_star = ctk.CTkButton(
            trow, text=("★" if fav else "☆"), width=36, height=36, corner_radius=2,
            fg_color="transparent", hover_color=C.tint, font=font(18),
            text_color=(C.accent if fav else C.muted), command=self._toggle_fav)
        self._fav_star.pack(side="right")
        ctk.CTkLabel(head, text=f"// {t('d_' + self.key)}", text_color=C.muted, font=font(13)).pack(anchor="w")
        ctk.CTkFrame(head, height=1, fg_color=C.line, corner_radius=0).pack(fill="x", pady=(10, 0))
        self.build()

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

    def panel(self, parent=None, expand=False):
        p = ctk.CTkFrame(parent or self, border_width=1)
        p.pack(fill="both" if expand else "x", expand=expand, pady=(0, 12))
        return p

    def row(self, parent, pady=(12, 12), padx=16):
        r = ctk.CTkFrame(parent, fg_color="transparent")
        r.pack(fill="x", padx=padx, pady=pady)
        return r

    def folder_row(self, parent, default=""):
        var = tk.StringVar(value=str(default))
        r = self.row(parent)
        label(r, "PATH>", color=C.accent, bold=True).pack(side="left", padx=(0, 8))
        ctk.CTkEntry(r, textvariable=var, height=38).pack(side="left", fill="x", expand=True)

        def pick():
            if chosen := filedialog.askdirectory(initialdir=var.get() or None):
                var.set(chosen)
        button(r, t("browse"), pick, kind="ghost", width=140).pack(side="left", padx=(10, 0))
        return var

    def get_folder(self, var):
        """Resolve the folder field to a real directory, or show an error and return
        None. An empty field is rejected (never silently falls back to the current
        working directory, which at autostart is C:\\Windows\\System32)."""
        raw = var.get().strip().strip('"')
        if not raw:
            messagebox.showerror("l53s", t("pick_folder"))
            return None
        p = Path(raw).expanduser()
        if not p.is_absolute():
            messagebox.showerror("l53s", t("rel_path"))
            return None
        if p.is_dir():
            return p
        messagebox.showerror("l53s", t("nofolder", p))
        return None

    def terminal(self):
        term = Terminal(self)
        term.pack(fill="both", expand=True)
        return term

    def confirm(self, text):
        return messagebox.askyesno(t("confirm"), text)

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

    def _error_text(self, error):
        """Turn an exception into a readable message: map known internal codes to
        translated text, and never show an empty string."""
        msg = str(error).strip()
        mapped = {"no-data": "bk_none", "bad": "bk_bad", "empty": "invalid",
                  "invalid": "invalid", "no-permission": "upd_manual",
                  "download-failed": "update_fail", "checksum-mismatch": "upd_mismatch",
                  "no-checksum": "upd_manual", "no-exe": "upd_manual"}.get(msg)
        if mapped:
            return t(mapped)
        return t("error", msg or type(error).__name__)

    def bg(self, work, done, *disable):
        """Run work() in a thread, then done(result) on the UI thread."""
        for b in disable:
            b.configure(state="disabled")

        def finish(result, error):
            if not self.winfo_exists():
                return
            for b in disable:
                b.configure(state="normal")
            if error:
                messagebox.showerror("l53s", self._error_text(error))
            else:
                done(result)

        def run():
            try:
                result, error = work(), None
            except Exception as e:
                result, error = None, e
            try:
                self.after(0, finish, result, error)
            except (RuntimeError, tk.TclError):
                pass
        threading.Thread(target=run, daemon=True).start()

    def destroy(self):
        for job in self.jobs:
            try:
                self.after_cancel(job)
            except tk.TclError:
                pass
        super().destroy()


class Meter(ctk.CTkFrame):
    """Label + thin bar + value text, colored by fill level."""

    def __init__(self, parent, name):
        super().__init__(parent, fg_color="transparent")
        top = ctk.CTkFrame(self, fg_color="transparent")
        top.pack(fill="x")
        label(top, name, bold=True).pack(side="left")
        self.value = label(top, "", muted=True)
        self.value.pack(side="right")
        self.bar = ctk.CTkProgressBar(self, height=8)
        self.bar.pack(fill="x", pady=(6, 0))

    def set(self, used, total, text):
        frac = used / total if total else 0
        self.bar.set(frac)
        self.bar.configure(progress_color=brand.level_color(frac))
        self.value.configure(text=f"{text}   {frac * 100:5.1f}%")
