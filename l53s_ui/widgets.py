"""Branded building blocks for l53s tool pages."""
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
        self.configure(state="disabled")

    def _put(self, text, tag=None):
        self.configure(state="normal")
        self.insert("end", text, tag)
        self.see("end")
        self.configure(state="disabled")

    def run(self, command):
        """Clear and show a prompt line with the command."""
        self.configure(state="normal")
        self.delete("1.0", "end")
        self.configure(state="disabled")
        self._put(f"{self.host}@{brand_tool()}:~$ ", "prompt")
        self._put(command + "\n", "hl")

    def out(self, text="", tag=None):
        self._put(text + "\n", tag)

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
        ctk.CTkLabel(head, text=f"> {title}", text_color=C.accent, font=font(26, "bold")).pack(anchor="w")
        ctk.CTkLabel(head, text=f"// {t('d_' + self.key)}", text_color=C.muted, font=font(13)).pack(anchor="w")
        ctk.CTkFrame(head, height=1, fg_color=C.line, corner_radius=0).pack(fill="x", pady=(10, 0))
        self.build()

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
        p = Path(var.get()).expanduser()
        if p.is_dir():
            return p
        messagebox.showerror("l53s", t("nofolder", p))

    def terminal(self):
        term = Terminal(self)
        term.pack(fill="both", expand=True)
        return term

    def confirm(self, text):
        return messagebox.askyesno(t("confirm"), text)

    def later(self, ms, func, *args):
        job = self.after(ms, func, *args)
        self.jobs.add(job)
        return job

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
                messagebox.showerror("l53s", t("error", error))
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
