"""A read-only text with styles that scrolls (tk.Text). One window draws all of it, so it can't
tear — for long texts, where a label per line would be hundreds of windows."""
import tkinter as tk

import customtkinter as ctk

from . import tokens
from .brand import C
from .widgets import copy_text, no_flush, raw_font


class TextView(ctk.CTkFrame):
    def __init__(self, parent, border=False, background=None):
        background = background or (C.panel if border else C.bg)
        super().__init__(parent, fg_color=background, border_width=1 if border else 0)
        self.scale = ctk.ScalingTracker.get_widget_scaling(self)
        pad = self.px(tokens.SPACE_L) if border else 0
        self.text = tk.Text(self, wrap="word", bd=0, highlightthickness=0, padx=pad, pady=pad and self.px(4), cursor="arrow",
                            bg=background, fg=C.text, font=raw_font(self), selectbackground=C.hover,
                            selectforeground=C.text, inactiveselectbackground=C.hover, insertwidth=0, spacing1=1, spacing3=1)
        self.scrollbar = no_flush(ctk.CTkScrollbar(self, command=self.text.yview))
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self.text.grid(row=0, column=0, sticky="nsew", padx=border and 2, pady=border and 2)
        self.text.configure(yscrollcommand=self._moved)
        self._bar = False
        self.text.bind("<Control-c>", self._copy)

    def px(self, value):
        return round(value * self.scale)

    def _moved(self, first, last):
        """The scrollbar only shows up while there is something to scroll."""
        self.scrollbar.set(first, last)
        need = (float(first), float(last)) != (0.0, 1.0)
        if need != self._bar:
            self._bar = need
            if need:
                self.scrollbar.grid(row=0, column=1, sticky="ns", pady=2, padx=(0, 2))
            else:
                self.scrollbar.grid_remove()

    def tag(self, name, color=None, size=tokens.FONT_BODY, bold=False, above=0, below=0, indent=0, hanging=0, background=None,
            command=None):
        """A style. hanging: where the text goes on after a tab and in the lines that follow."""
        family, pixels = raw_font(self, size)
        options = dict(foreground=color or C.text, font=(family, pixels, "bold" if bold else "normal"),
                       spacing1=self.px(above) + 1, spacing3=self.px(below) + 1, lmargin1=self.px(indent),
                       lmargin2=self.px(indent + hanging))
        if hanging:
            options["tabs"] = (self.px(indent + hanging),)
        if background:
            options["background"] = background
        self.text.tag_configure(name, **options)
        if command:
            self.text.tag_bind(name, "<Button-1>", lambda e: command())
            self.text.tag_bind(name, "<Enter>", lambda e: self.text.configure(cursor="hand2"))
            self.text.tag_bind(name, "<Leave>", lambda e: self.text.configure(cursor="arrow"))

    def write(self, text, *tags):
        self.text.insert("end", text, tags)

    def done(self):
        """Nothing more follows: no empty line at the end, and nobody types in here."""
        self.text.delete("end-1c")
        self.text.configure(state="disabled")

    def _copy(self, _):
        if self.text.tag_ranges("sel"):
            copy_text(self, self.text.get("sel.first", "sel.last"))
        return "break"
