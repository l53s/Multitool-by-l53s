"""Readable messages for exceptions (GUI-free)."""
import socket
import urllib.error

# the first match wins, so subclasses come before their parents
_TYPES = ((socket.gaierror, "err_host"), (TimeoutError, "err_timeout"), (PermissionError, "err_access"),
          (FileNotFoundError, "nofile"), (ConnectionRefusedError, "err_refused"),
          (ConnectionError, "err_connection"))
# codes that core raises itself
_CODES = {"no-data": "bk_none", "bad": "bk_bad", "empty": "invalid", "invalid": "invalid",
          "checksum-mismatch": "err_checksum", "download-failed": "err_download", "no-permission": "err_access"}


def error_key(error):
    """The text key that explains this exception, or None if there is no better text than
    its own message."""
    if isinstance(error, urllib.error.URLError) and isinstance(error.reason, Exception):
        return error_key(error.reason)
    for kind, key in _TYPES:
        if isinstance(error, kind):
            return key
    return _CODES.get(str(error).strip())


def error_detail(error):
    """The technical detail for a second line, or "" if it says nothing new."""
    msg = str(error).strip()
    return "" if msg in _CODES else (msg or type(error).__name__)
