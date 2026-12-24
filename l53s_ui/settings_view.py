"""The settings, in sections: only one is on screen, so there is (almost) nothing to scroll.
Each one is built when it is opened for the first time. Two kinds of settings:
- behaviour (switches, motion, terminal …) is stored and applied the moment it is changed;
- appearance (scheme, mode, font, size, density, language) needs a rebuild of the window,
  so it is collected in `pending` until APPLY."""
import tkinter as tk

import customtkinter as ctk

from . import brand, colors, i18n, keys, motion, tokens
from .brand import C
from .i18n import t
from .textview import TextView
from .widgets import (ScrollFrame, animator, auto_wrap, building, button, font, label, no_flush, page_title, paint_now,
                      section, when_settled)


class SettingsView(ctk.CTkFrame):
    VISUAL = ("scheme", "mode", "font", "scale", "density")
    # name → (text key of the tab, text key of the heading)
    SECTIONS = {"look": ("tab_look", "set_look"), "start": ("tab_start", "set_start"), "terminal": ("terminal", "terminal"),
                "behaviour": ("set_behaviour", "set_behaviour"), "updates": ("tab_updates", "tab_updates"),
                "keys": ("tab_keys", "set_keys"), "danger": ("danger_zone", "danger_zone")}

    def __init__(self, parent, app):
        super().__init__(parent, fg_color="transparent")
        self.app = app
        self.tool = app.tool_settings
        self._setters = {}                 # pending key -> function that shows a value in its control
        self._autostart = None
        self.pending = self.saved()
        self.sections = [s for s in self.SECTIONS if not (s == "updates" and not hasattr(app, "check_update"))
                         and not (s == "danger" and not hasattr(app, "uninstall_app"))]
        self._built = {}                   # name -> frame of the section
        self.section = None
        self._bar()
        label(self, f"> {t('settings').upper()}", color=C.accent, size=24, bold=True).pack(anchor="w")
        label(self, f"// {t('d_settings')}", muted=True).pack(anchor="w", pady=(0, tokens.SPACE_S))
        self._tabs()
        self._area = ctk.CTkFrame(self, fg_color="transparent")
        self._area.pack(fill="both", expand=True, pady=(tokens.SPACE_S, 0))
        # the section that was open before, also after APPLY has rebuilt the window
        self.open(getattr(app, "settings_section", "look"))

    # ── sections ──
    def _tabs(self):
        """The row of tabs; it breaks into two lines in a narrow window. With the focus on it
        the arrow keys go to the next section."""
        row = self.tabs = ctk.CTkFrame(self, fg_color="transparent", height=1)
        row.pack(fill="x")
        self._tab = {}
        for name in self.sections:
            b = ctk.CTkButton(row, text=self._tab_text(name), width=font().measure(self._tab_text(name)) + 28,
                              height=tokens.H_SMALL, border_width=1, font=font(), command=lambda n=name: (self.open(n), row.focus_set()))
            self._tab[name] = b
        tk.Misc.configure(row, takefocus=1)
        tk.Misc.bind(row, "<Configure>", lambda e: e.widget is row and self._place_tabs(e.width), add="+")
        for event in ("<FocusIn>", "<FocusOut>"):
            tk.Misc.bind(row, event, lambda e: self._paint_tabs(), add="+")
        for seq, step in (("<Right>", 1), ("<Down>", 1), ("<Left>", -1), ("<Up>", -1)):
            tk.Misc.bind(row, seq, lambda e, s=step: self._step(s))

    def _tab_text(self, name):
        text = t(self.SECTIONS[name][0])
        return text[0].upper() + text[1:]

    def _place_tabs(self, room):
        f, gap = ctk.ScalingTracker.get_widget_scaling(self), tokens.SPACE_XS
        lines = motion.flow([b.winfo_reqwidth() for b in self._tab.values()], room, round(gap * f))
        if lines == getattr(self, "_lines", None):
            return
        self._lines = lines
        items = iter(self._tab.values())
        height = tokens.H_SMALL + gap
        for n, line in enumerate(lines):
            for x in line:
                next(items).place(x=x / f, y=n * height)
        self.tabs.configure(height=len(lines) * height)

    def _step(self, step):
        self.open(self.sections[(self.sections.index(self.section) + step) % len(self.sections)])
        return "break"

    def _paint_tabs(self):
        focused = self.focus_get() is self.tabs
        changed = {"look"} if self.dirty() else set()
        for name, b in self._tab.items():
            on = name == self.section
            look = dict(text=self._tab_text(name) + (" ●" if name in changed else ""),
                        fg_color=C.tint if on else C.panel, hover_color=C.hover if on else C.tint,
                        text_color=C.accent if on else C.muted,
                        border_color=C.text if on and focused else C.accent if on else C.line)
            if any(b.cget(k) != v for k, v in look.items()):
                b.configure(**look)
        self._lines = None                 # a dot makes a tab wider
        if self.tabs.winfo_width() > 1:
            self.after_idle(lambda: self.winfo_exists() and self._place_tabs(self.tabs.winfo_width()))

    def _frame(self, name):
        """The frame of a section, built on its first use."""
        if name not in self._built:
            outer = ctk.CTkFrame(self._area, fg_color="transparent")
            with building():
                if name == "keys":
                    self._keyboard(outer)
                else:
                    box = ScrollFrame(outer, fg_color="transparent")
                    box.pack(fill="both", expand=True)
                    card = ctk.CTkFrame(box, border_width=1)
                    card.pack(fill="x", padx=(0, tokens.SPACE_XS))
                    section(card, t(self.SECTIONS[name][1])).pack(anchor="w", padx=tokens.SPACE_L,
                                                                  pady=(tokens.SPACE_M, tokens.SPACE_XS))
                    getattr(self, "_" + name)(card)
            self._built[name] = outer
        return self._built[name]

    def open(self, name):
        """Show a section. It gets its size behind the current one first."""
        if name not in self.sections:
            name = "look"
        if name == self.section:
            return
        self.section = self.app.settings_section = name
        frame = self._frame(name)
        self._changed()
        frame.place(x=0, y=0, relwidth=1, relheight=1)
        frame.lower()

        def ready():
            if self.section != name:
                return
            frame.lift()
            for other in self._built.values():
                if other is not frame:
                    other.place_forget()
            if frame.winfo_viewable():     # not while the view is being prepared
                paint_now(self)
        when_settled(frame, ready)

    # ── pending appearance ──
    def saved(self):
        return {**{k: brand.settings[k] for k in self.VISUAL}, "font": brand.family(), "lang": i18n.current}

    def dirty(self):
        return self.pending != self.saved()

    def refresh(self):
        """Called on every visit: show the current values, but keep staged changes."""
        if not self.dirty():
            self.discard()
        if self._autostart is not None:
            self._read_autostart()
        self.app.show_update_state()

    def _read_autostart(self):
        """The registry is read in a thread."""
        self.app.bg(self.app.autostart_state, self._show_autostart, failed=lambda e: self._show_autostart(None))

    def discard(self):
        self.pending = self.saved()
        for key, show in self._setters.items():
            show(self.pending[key])
        self._changed()

    def _stage(self, key, value):
        self.pending[key] = value
        self._changed()

    def _changed(self):
        dirty = self.dirty()
        self.hint.configure(text=("● " + t("unapplied")) if dirty else "// " + t("apply_hint"),
                            text_color=C.warn if dirty else C.muted)
        if dirty:
            self.discard_btn.pack(side="right", padx=(tokens.SPACE_S, 0), pady=(tokens.SPACE_XS, tokens.SPACE_S), before=self.reset_btn)
        else:
            self.discard_btn.pack_forget()
        if hasattr(self, "_chips"):
            self._paint_preview()
        self._paint_tabs()
        self.app.mark_pending(dirty)

    def apply(self):
        """Take over the staged appearance and rebuild the window with it."""
        if not self.dirty() or not self.app.may_reload():
            return
        p, saved = self.pending, True
        if p["lang"] != i18n.current:
            saved = i18n.set_lang(p["lang"])
        for k in self.VISUAL:
            brand.settings[k] = p[k]
        saved = brand.save() and saved
        if not saved:                      # still applied for this session
            self.app._after_reload = t("save_fail")
        self.app._reload()

    # ── building blocks ──
    def _bar(self):
        """The apply bar, pinned to the bottom."""
        wrap = ctk.CTkFrame(self, fg_color="transparent")
        wrap.pack(side="bottom", fill="x")
        ctk.CTkFrame(wrap, height=2, corner_radius=0, fg_color=C.accent).pack(fill="x")
        # the hint has its own line, so it never gets squeezed between long button texts
        text = ctk.CTkFrame(wrap, fg_color=C.panel, corner_radius=0, height=1)
        text.pack(fill="x")
        self.hint = label(text, "", muted=True, size=tokens.FONT_HINT, anchor="w")
        auto_wrap(self.hint, 16).pack(anchor="w", padx=tokens.SPACE_S, pady=(tokens.SPACE_XS, 0))
        bar = ctk.CTkFrame(wrap, fg_color=C.panel, corner_radius=0)
        bar.pack(fill="x")
        ctk.CTkButton(bar, text=f"[ {t('apply').upper()} ]", command=self.apply,
                      fg_color=C.accent, hover_color=C.dim, text_color=C.bg, font=font(15, "bold"),
                      width=200, height=40, corner_radius=2, border_width=0).pack(
                          side="right", padx=(tokens.SPACE_S, 2), pady=(tokens.SPACE_XS, tokens.SPACE_S))
        self.reset_btn = button(bar, t("reset"), self.app.reset_settings, kind="ghost", height=40)
        self.reset_btn.pack(side="right", padx=(tokens.SPACE_S, 0), pady=(tokens.SPACE_XS, tokens.SPACE_S))
        self.discard_btn = button(bar, t("discard"), self.discard, kind="ghost", height=40)

    def _row(self, card, text_key, note_key=None):
        """A line with the name on the left; the control goes to the right. Returns
        (row, function that shows "saved ✓" for a moment)."""
        row = ctk.CTkFrame(card, fg_color="transparent")
        row.pack(fill="x", padx=tokens.SPACE_L, pady=(tokens.SPACE_XS, tokens.SPACE_S))
        names = ctk.CTkFrame(row, fg_color="transparent")
        # packed after the control (see _put), so a long name wraps instead of pushing it out
        row.names = names
        auto_wrap(label(names, t(text_key), anchor="w"), 8).pack(anchor="w")
        if note_key:
            auto_wrap(label(names, f"// {t(note_key)}", muted=True, size=tokens.FONT_HINT, anchor="w"),
                      8).pack(anchor="w")
        note = label(row, "", color=C.accent, size=tokens.FONT_HINT)

        def confirm():
            note.configure(text=t("saved_ok"), text_color=C.accent)
            anim, key = animator(self), ("saved", str(note))
            anim.cancel(key)
            if getattr(note, "_job", None):
                note.after_cancel(note._job)
            note._job = note.after(1500, lambda: anim.animate(
                key, 200, motion.ease_out_cubic,
                lambda p: note.configure(text_color=motion.lerp_color(C.accent, C.panel, p)),
                lambda: note.configure(text="")))
        row.note = note
        return row, confirm

    @staticmethod
    def _put(row, control):
        control.pack(side="right")
        row.note.pack(side="right", padx=tokens.SPACE_M)
        row.names.pack(side="left", fill="x", expand=True)
        return control

    def _store(self, key, value, confirm, then=None):
        self.tool[key] = value
        if self.app.save_now():
            confirm()
        if then:
            then(value)

    def _switch(self, card, key, text_key, note_key=None, then=None):
        """A behaviour switch: stored at once."""
        row, confirm = self._row(card, text_key, note_key)
        sw = ctk.CTkSwitch(row, text="", width=44, command=lambda: self._store(key, bool(sw.get()), confirm, then))
        if self.tool[key]:
            sw.select()
        return self._put(row, sw)

    def _choice(self, card, text_key, options, current, command, note_key=None):
        """A drop-down. options: [(value, shown text)]; command(value, confirm)."""
        row, confirm = self._row(card, text_key, note_key)
        names = dict(options)
        values = {shown: value for value, shown in options}
        menu = ctk.CTkOptionMenu(row, values=[shown for _, shown in options], width=230, height=tokens.H_CONTROL,
                                 font=font(), command=lambda shown: command(values[shown], confirm))
        no_flush(menu).set(names.get(current, options[0][1]))
        menu.show = lambda value: menu.set(names.get(value, options[0][1]))
        return self._put(row, menu)

    def _tool_choice(self, card, key, text_key, options, note_key=None, then=None):
        return self._choice(card, text_key, options, self.tool[key],
                            lambda v, confirm: self._store(key, v, confirm, then), note_key)

    # ── the cards ──
    def _look(self, card):
        p = self.pending
        self.preview = ctk.CTkFrame(card, border_width=1, corner_radius=0)
        self.preview.pack(fill="x", padx=tokens.SPACE_L, pady=(tokens.SPACE_S, tokens.SPACE_M))
        self._pv_button = ctk.CTkLabel(self.preview, text="[ OK ]", width=70, height=28, font=font(12, "bold"))
        self._pv_button.pack(side="left", padx=tokens.SPACE_M, pady=tokens.SPACE_M)
        self._pv_track = ctk.CTkFrame(self.preview, width=180, height=8, corner_radius=0)
        self._pv_track.pack(side="left", padx=(0, tokens.SPACE_M))
        self._pv_fill = ctk.CTkFrame(self._pv_track, width=112, height=8, corner_radius=0)
        self._pv_fill.place(x=0, y=0)
        self._pv_text = ctk.CTkLabel(self.preview, text="", font=font(12))
        self._pv_text.pack(side="left")

        grid = ctk.CTkFrame(card, fg_color="transparent")
        grid.pack(fill="x", padx=tokens.SPACE_L, pady=(0, tokens.SPACE_S))
        self._chips = {}
        for name in brand.SCHEMES:
            b = ctk.CTkButton(grid, width=60, height=tokens.H_SMALL, anchor="w", font=font(tokens.FONT_BODY, "bold"),
                              command=lambda n=name: self._stage("scheme", n))
            self._chips[name] = b

        def arrange(width):
            """Two lines of chips if there is room for them, otherwise three."""
            cols = 7 if width / ctk.ScalingTracker.get_widget_scaling(grid) > 640 else 5
            if cols != getattr(grid, "_cols", 0):
                grid._cols = cols
                for c in range(7):
                    grid.grid_columnconfigure(c, weight=int(c < cols), uniform="chip" if c < cols else "")
                for i, b in enumerate(self._chips.values()):
                    b.grid(row=i // cols, column=i % cols, padx=(0, tokens.SPACE_S), pady=tokens.SPACE_XS, sticky="ew")
        arrange(0)
        tk.Misc.bind(grid, "<Configure>", lambda e: e.widget is grid and arrange(e.width), add="+")
        self._setters["scheme"] = lambda v: None        # painted by _paint_preview()

        row, _ = self._row(card, "lightmode")
        mode = ctk.CTkSwitch(row, text="", width=44,
                             command=lambda: self._stage("mode", "light" if mode.get() else "dark"))
        self._setters["mode"] = lambda v: mode.select() if v == "light" else mode.deselect()
        self._setters["mode"](p["mode"])
        self._put(row, mode)

        fonts = self._choice(card, "fontl", [(f, f) for f in brand.available_fonts()], p["font"],
                             lambda v, _: self._stage("font", v))
        self._setters["font"] = fonts.show

        row, _ = self._row(card, "size")
        side = ctk.CTkFrame(row, fg_color="transparent")
        value = label(side, f"{p['scale']}%", color=C.accent, width=50)
        value.pack(side="right")

        def moved(v):
            value.configure(text=f"{round(v)}%")
            self._stage("scale", round(v))
        slider = ctk.CTkSlider(side, from_=brand.SCALE_MIN, to=brand.SCALE_MAX, number_of_steps=7, width=180,
                               command=moved)
        slider.pack(side="right")

        def show(v):
            slider.set(v)
            value.configure(text=f"{v}%")
        self._setters["scale"] = show
        show(p["scale"])
        self._put(row, side)

        density = self._choice(card, "density", [(d, t("density_" + d)) for d in tokens.DENSITIES], p["density"],
                               lambda v, _: self._stage("density", v))
        self._setters["density"] = density.show
        self._tool_choice(card, "motion", "motion", [(m, t("motion_" + m)) for m in motion.SPEEDS],
                          "motion_note", then=self.app.set_motion)
        lang = self._choice(card, "language", list(enumerate(i18n.NAMES)), p["lang"],
                            lambda v, _: self._stage("lang", v))
        self._setters["lang"] = lang.show

    def _paint_preview(self):
        """The preview strip and the chips in the staged scheme and mode, without APPLY."""
        mode = self.pending["mode"]
        sc, pal = brand.scheme_display(self.pending["scheme"], mode), brand.LIGHT if mode == "light" else brand.DARK
        self.preview.configure(fg_color=pal["panel"], border_color=sc["dim"])
        self._pv_button.configure(fg_color=sc["tint"], text_color=sc["accent"])
        self._pv_track.configure(fg_color=pal["panel2"])
        self._pv_fill.configure(fg_color=sc["accent"])
        self._pv_text.configure(text=f"// {t('c_' + self.pending['scheme'])}", text_color=pal["muted"],
                                fg_color=pal["panel"])
        for name, b in self._chips.items():
            chosen, own = name == self.pending["scheme"], brand.scheme_display(name, mode)
            b.configure(text=("▌ " if chosen else "  ") + t(f"c_{name}"), fg_color=own["tint"],
                        hover_color=own["hover"], text_color=colors.readable(own["accent"], own["tint"]),
                        border_color=own["accent"] if chosen else own["dim"], border_width=2 if chosen else 1)

    def _start(self, card):
        app = self.app
        self._tool_choice(card, "start_page", "start_page",
                          [("last", t("start_last")), *((p.key, page_title(p)) for p in app.PAGES)])
        row, confirm = self._row(card, "boot")

        def boot():
            brand.settings["boot"] = bool(sw.get())
            if brand.save():
                confirm()
            else:
                app.toast(t("save_fail"), "err", 6000)
        sw = ctk.CTkSwitch(row, text="", width=44, command=boot)
        if brand.settings["boot"]:
            sw.select()
        self._put(row, sw)
        self._switch(card, "remember_window", "remember_window")
        if hasattr(app, "autostart_state"):
            row, confirm = self._row(card, "autostart")
            auto = self._autostart = self._put(row, ctk.CTkSwitch(row, text="", width=44, state="disabled"))

            def store():
                on = bool(auto.get())
                app.bg(lambda: app.set_autostart(on), lambda _: confirm(),
                       failed=lambda e: (app._job_failed(e), self._show_autostart(not on)))
            auto.configure(command=store)
            self._read_autostart()

    def _show_autostart(self, on):
        auto = self._autostart
        if auto is None or not auto.winfo_exists():
            return
        auto.configure(state="normal")
        auto.select() if on else auto.deselect()
        if on is None:                     # can't be read, so it can't be changed here either
            auto.configure(state="disabled")

    def _terminal(self, card):
        self._tool_choice(card, "term_default_shell", "term_default_shell",
                          [("cmd", t("trm_cmd")), ("powershell", t("trm_ps"))])

        def history(on):
            if not on:                     # don't leave the old commands lying around
                self.tool["term_history_items"] = []
                self.app.save_soon()
        self._switch(card, "term_history", "term_history", "term_history_note", then=history)
        self._switch(card, "term_keep_output", "term_keep_output", "term_keep_note")

    def _behaviour(self, card):
        self._switch(card, "confirm_recycle", "confirm_recycle")
        self._switch(card, "confirm_temp", "confirm_temp", "confirm_temp_note")
        self._switch(card, "confirm_sort", "confirm_sort")
        self._tool_choice(card, "notify_done", "notify_done",
                          [(n, t("notify_" + n)) for n in ("off", "flash", "flash_sound")], "notify_note")
        self._switch(card, "tooltips", "tooltips")
        self._switch(card, "prebuild_pages", "prebuild_pages", "prebuild_note")
        self._tool_choice(card, "clock", "clock", [(c, t("clock_" + c)) for c in ("24h", "12h", "off")])

    def _updates(self, card):
        app = self.app
        self._switch(card, "startup_update_check", "startup_update")
        row = ctk.CTkFrame(card, fg_color="transparent")
        row.pack(fill="x", padx=tokens.SPACE_L, pady=(tokens.SPACE_XS, 0))
        button(row, t("check_updates"), app._check_update, kind="ghost").pack(side="left")
        app._upd_now = button(row, t("update_now"), app._do_update, width=160,
                              state="disabled" if app._update_running else "normal")
        app._upd_status = label(card, "", muted=True, size=tokens.FONT_SMALL, anchor="w")
        auto_wrap(app._upd_status).pack(anchor="w", padx=tokens.SPACE_L, pady=(tokens.SPACE_S, tokens.SPACE_M))
        app.show_update_state()

    def _danger(self, card):
        button(card, t("uninstall"), self.app._uninstall, kind="danger").pack(
            anchor="w", padx=tokens.SPACE_L, pady=(tokens.SPACE_S, tokens.SPACE_L))

    def _keyboard(self, parent):
        view = TextView(parent, border=True)
        view.pack(fill="both", expand=True)
        view.tag("head", color=C.accent, bold=True, above=tokens.SPACE_M, below=tokens.SPACE_S)
        keep = max(font().measure(combo) for combo, _ in keys.listing()) + tokens.SPACE_XL
        view.tag("key", color=C.accent, hanging=keep)
        view.tag("text", color=C.muted, hanging=keep)
        view.write(f"── {t('set_keys').upper()}\n", "head")
        for combo, text_key in keys.listing():
            view.write(combo + "\t", "key")
            view.write(t(text_key) + "\n", "text")
        view.done()
