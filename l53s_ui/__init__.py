"""l53s_ui – the shared look of all l53s tools. See README.md.

Only the GUI-free parts (texts, storage) are imported right away. Everything that needs
customtkinter is loaded on first access (PEP 562), so logic modules and tests can use
l53s_ui.storage / l53s_ui.i18n on a Python without tkinter."""
from . import i18n, storage
from .i18n import t, register
from .storage import DATA_DIR, data_file

_WIDGETS = ("Page", "Terminal", "Meter", "ScrollFrame", "button", "label", "section", "font")


def __getattr__(name):
    # plain import statements (no importlib), so PyInstaller still sees the modules
    if name == "BrandApp":
        from .shell import BrandApp as value
    elif name in _WIDGETS:
        from . import widgets
        value = getattr(widgets, name)
    else:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    globals()[name] = value
    return value


__all__ = ["BrandApp", "DATA_DIR", "data_file", "i18n", "register", "storage", "t", *_WIDGETS]
