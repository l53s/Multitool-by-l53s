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
python -m pyflakes *.py l53s_ui/*.py tests/*.py
```

All tests must pass. pyflakes may only report the intentional `strings` imports (they register the texts).

## Rules

- **Texts in 4 languages.** Everything the user can read lives in `strings.py` or `l53s_ui/i18n.py` as (English, Deutsch, Español, Français), with the same number of `{}` in each.
- **Tk only on the main thread.** Long work goes through `self.bg(work, done)`; report progress with `self.post(...)`, never with `after()` from a worker.
- **`core.py`, `guard.py` and `media.py` stay GUI-free**, so they can be tested without a window.
- **Nothing is deleted or installed without asking first.**
- `build_exe.bat` keeps its CRLF line endings.
