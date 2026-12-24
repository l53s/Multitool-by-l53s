# Contributing

Ideas, bug reports and pull requests are welcome.

## Run from source

```bat
python -m pip install --user customtkinter yt-dlp
pythonw main.py
```

## Check your change

```bat
python -m pip install --user pyflakes
python -m unittest discover -s tests
python -m pyflakes *.py l53s_ui/*.py tests/*.py tools/*.py
```

All tests must pass. With customtkinter and a screen they also open every page once (on Linux: `xvfb-run -a python -m unittest discover -s tests`). pyflakes may only report the intentional `strings` imports (they register the texts).

Changed something about scrolling, lists or page switches? Then also run this on Windows, without touching mouse and keyboard until it is done:

```bat
tools\ui_check.bat
```

It scrolls every page, compares what is on the screen with a full repaint and writes `ui_check_report.txt`. It uses its own temporary settings, not yours.

## Rules

- **Texts in 4 languages.** Everything the user can read lives in `strings.py` or `l53s_ui/i18n.py` as (English, Deutsch, Español, Français), with the same number of `{}` in each.
- **Tk only on the main thread.** Long work goes through `self.bg(work, done)`; report progress with `self.post(...)`, never with `after()` from a worker.
- **`core.py`, `guard.py`, `media.py` and the parts of `l53s_ui` without a window (`jobs.py`, `motion.py`, `rows.py`, …) stay GUI-free**, so they can be tested without a window.
- **Long lists are drawn on a `CanvasList`**, not built from hundreds of widgets in a `ScrollFrame`: every widget has to be painted again with each step.
- **Nothing is deleted or installed without asking first.**
- `build_exe.bat` keeps its CRLF line endings.
