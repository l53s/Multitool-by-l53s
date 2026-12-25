"""Media download (yt-dlp) and conversion (ffmpeg) for the l53s Multitool.

Downloads need the Python package `yt-dlp`; audio extraction and merged MP4 need the
external `ffmpeg` program, YouTube a JavaScript runtime such as Deno. All are detected at
runtime so the rest of the tool keeps working even when they are missing — the Media pages
then explain what to install.
"""
import os
import shutil
import subprocess
import sys
import threading
import time
import types
import zipfile
from pathlib import Path

import core
from core import silent_unlink
from l53s_ui.winapi import CREATE_NO_WINDOW
from l53s_ui.i18n import t
from l53s_ui.jobs import Cancelled, check_cancel


def _base_dir():
    # folder of the running exe / script, so an ffmpeg next to it is found
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).parent


def _find_program(name, *folders):
    """The path of a program, or None. Order: bundled inside the exe, then PATH, then next to
    the program or in one of `folders` there."""
    exe = name + ".exe" if os.name == "nt" else name
    if meipass := getattr(sys, "_MEIPASS", None):       # build_exe.bat adds it to the exe
        if (cand := Path(meipass) / exe).is_file():
            return str(cand)
    if found := shutil.which(name):
        return found
    for cand in (_base_dir() / folder / exe for folder in ("", *folders)):
        if cand.is_file():
            return str(cand)
    return None


def find_ffmpeg():
    """The path to ffmpeg, or None."""
    return _find_program("ffmpeg", "ffmpeg", "ffmpeg/bin")


def find_js_runtimes():
    """The JavaScript runtimes on this PC as {name for yt-dlp: path}. YouTube only gives out all
    formats to somebody who can run its scripts. yt-dlp checks the versions itself."""
    found = {name: _find_program(exe, name) for name, exe in (("deno", "deno"), ("node", "node"), ("bun", "bun"), ("quickjs", "qjs"))}
    own = core.deno_folder() / "deno.exe"  # from get_deno(); an installed one goes first
    if not found["deno"] and own.is_file():
        found["deno"] = str(own)
    return {name: path for name, path in found.items() if path}


# One fixed version, so its checksum can be written down here and not fetched from where the file comes from.
DENO = types.SimpleNamespace(
    version="2.9.10", size=44231544, unpacked=101156128,
    sha256="a450f28de01bcad49005eb4a1963883e871c19a0a1f642292882e5d079f3482d",
    url="https://github.com/denoland/deno/releases/download/v2.9.10/deno-x86_64-pc-windows-msvc.zip")


def get_deno(progress=None, cancel=None):
    """Download Deno into our own data folder and return its path. progress(0…1). Without the
    right checksum nothing is unpacked, and whatever goes wrong, nothing half is left."""
    folder = core.deno_folder()
    folder.mkdir(parents=True, exist_ok=True)
    exe, new, packed = (folder / name for name in core.DENO_FILES)
    try:
        core.fetch_verified(DENO.url, packed, DENO.sha256, progress, cancel, limit=DENO.size)
        with zipfile.ZipFile(packed) as z, z.open("deno.exe") as source, open(new, "wb") as target:
            while chunk := source.read(1 << 20):
                check_cancel(cancel)
                target.write(chunk)
        os.replace(new, exe)
    finally:
        silent_unlink(packed)
        silent_unlink(new)
        if not exe.is_file():
            try:
                folder.rmdir()
            except OSError:
                pass
    return str(exe)


def ytdlp_version():
    """Return the installed yt-dlp version string, or None if it isn't installed."""
    try:
        import yt_dlp
        return getattr(yt_dlp.version, "__version__", "?")
    except Exception:
        return None


def _hook_factory(on_line, cancel=None):
    def hook(d):
        check_cancel(cancel)
        status = d.get("status")
        if status == "downloading":
            pct = (d.get("_percent_str") or "").strip()
            speed = (d.get("_speed_str") or "").strip()
            eta = (d.get("_eta_str") or "").strip()
            on_line("progress", f"{pct:>6}  {speed:>11}  ETA {eta}")
        elif status == "finished":
            on_line("ok", t("m_processing"))
    return hook


class BotCheck(Exception):
    """Raised when the site asks for a sign-in / bot check (fixable with browser cookies)."""


class NeedFfmpeg(Exception):
    """Raised when the download can't be assembled without ffmpeg."""


class CookiesLocked(Exception):
    """Raised when the browser doesn't let anybody else read its cookies."""


class IsPlaylist(Exception):
    """Raised for a link to a whole playlist, before anything is loaded."""

    def __init__(self, title, count):
        super().__init__(title)
        self.title, self.count = title, count


def _format_options(fmt, quality, ffmpeg, audio_bitrate):
    """What yt-dlp should pick and make of it."""
    if fmt == "mp3":
        if not ffmpeg:
            raise NeedFfmpeg()
        # bestaudio, fall back to best; ffmpeg then extracts the audio to mp3
        return {"format": "ba/b",
                "postprocessors": [{"key": "FFmpegExtractAudio", "preferredcodec": "mp3",
                                    "preferredquality": str(audio_bitrate)}]}
    limit = f"[height<={int(quality)}]" if quality else ""
    if not ffmpeg:
        # only a single already-combined file is possible; prefer a real .mp4 so the result
        # actually plays as one, and warn if none exists
        return {"format": f"b[ext=mp4]{limit}/b[ext=mp4]/b{limit}/b" if quality else "b[ext=mp4]/b"}
    # bv*+ba = best video + best audio, merged by ffmpeg; /b = any single-file
    # fallback. Never relies on a muxed 'best' alone (YouTube often has none).
    return {"merge_output_format": "mp4",
            # resolution first, or "4K" would never be more than 1080p: YouTube has H.264
            # only up to there. At the same resolution prefer H.264 + AAC, which plays
            # everywhere (1440p/4K come as VP9/AV1, which some older players can't show)
            "format_sort": ["res", "vcodec:h264", "acodec:m4a"],
            "format": f"bv*{limit}+ba/b{limit}/bv*+ba/b" if quality else "bv*+ba/b"}


def _explain(error, ffmpeg):
    """The exception to raise instead of yt-dlp's own, or "retry" if a less demanding choice of
    the format may help."""
    m = str(error).lower()
    if "dpapi" in m or ("could not copy" in m and "cookie database" in m):
        return CookiesLocked()
    if "sign in to confirm" in m or "not a bot" in m or ("confirm you" in m and "bot" in m) or "use --cookies" in m:
        return BotCheck()
    if "requested format is not available" in m:
        return "retry" if ffmpeg else NeedFfmpeg()
    if any(k in m for k in ("unable to extract", "nsig", "player response", "precondition check", "failed to extract")):
        return RuntimeError(_extract_hint(error))
    return error


class _Quiet:
    """yt-dlp's messages while a playlist is loaded: only what went wrong with a video."""

    def __init__(self, on_line):
        self.debug = self.info = self.warning = lambda *_: None
        self.error = lambda text, *_: on_line("warn", str(text).strip()[:300])


def download(url, fmt, quality, out_dir, on_line, cookies_browser=None, audio_bitrate="192", cancel=None, playlist=False):
    """fmt: 'mp3' or 'mp4'. quality: max height for mp4 (int) or None. on_line(tag, text).
    cookies_browser: a browser name (e.g. 'chrome') to borrow cookies from, or None.
    audio_bitrate: kbps for mp3 (e.g. '320', '192'). cancel: threading.Event; raises
    Cancelled soon after it is set (the .part file stays, so a new try continues it).
    playlist: load all of a playlist; without it, a link to one raises IsPlaylist."""
    import yt_dlp

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    ffmpeg = find_ffmpeg()
    opts = {
        # not in one piece: a %( in the folder's name would be taken for a placeholder
        "paths": {"home": str(out_dir)},
        "outtmpl": "%(title).200B [%(id)s].%(ext)s",
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "progress_hooks": [_hook_factory(on_line, cancel)],
        "postprocessor_hooks": [lambda d: check_cancel(cancel)],
        "restrictfilenames": False,
        "js_runtimes": {name: {"path": path} for name, path in find_js_runtimes().items()},
        **_format_options(fmt, quality, ffmpeg, audio_bitrate),
    }
    found = []

    def look(info, *, incomplete=False):
        """yt-dlp asks this about every video, and about a playlist before it opens it."""
        # the videos in a playlist have a number, the playlist itself has none
        if info.get("playlist") and not info.get("playlist_index") and info.get("playlist_count") != 1:
            found.append(IsPlaylist(info.get("playlist_title") or info.get("playlist") or url, info.get("playlist_count")))
            raise yt_dlp.utils.DownloadCancelled("playlist")
    if playlist:
        opts.update(noplaylist=False, ignoreerrors="only_download", logger=_Quiet(on_line))
    else:
        opts["match_filter"] = look
    if ffmpeg:
        opts["ffmpeg_location"] = ffmpeg
    if cookies_browser:
        opts["cookiesfrombrowser"] = (cookies_browser,)

    class Loader(yt_dlp.YoutubeDL):
        def get_output_path(self, dir_type="", filename=None):
            """yt-dlp would replace $HOME and the like in "paths", even if a folder is called so."""
            return yt_dlp.utils.sanitize_path(os.path.join(str(out_dir), filename or ""))

    def _run(o):
        check_cancel(cancel)
        try:
            with Loader(o) as ydl:
                return ydl.extract_info(url, download=True)
        except Exception:
            check_cancel(cancel)            # yt-dlp may wrap our exception in one of its own
            if found:
                raise found[0] from None
            raise

    on_line("info", t("m_fetching", url))
    try:
        info = _run(opts)
    except (Cancelled, IsPlaylist):
        raise
    except Exception as e:
        reason = _explain(e, ffmpeg)
        if reason is e:
            raise
        if reason != "retry":
            raise reason from e
        # ffmpeg is here but the chosen quality had no match — retry with the
        # most permissive selector before giving up.
        on_line("warn", t("m_retry"))
        try:
            info = _run({**opts, "format": "bv*+ba/b/bv+ba"})
        except (Cancelled, IsPlaylist):
            raise
        except Exception as e2:
            reason = _explain(e2, ffmpeg)
            raise reason if isinstance(reason, (BotCheck, CookiesLocked)) else RuntimeError(_extract_hint(e2)) from e2
    title = info.get("title", "?") if isinstance(info, dict) else "?"
    # without ffmpeg a true .mp4 may not exist — tell the user the result may be WebM
    if fmt == "mp4" and not ffmpeg and isinstance(info, dict) and (info.get("ext") or "").lower() != "mp4":
        on_line("warn", t("m_not_mp4"))
    return title


def _extract_hint(err):
    """Friendly message for 'can't get a format / can't extract' failures, with the
    real yt-dlp reason appended and advice that fits a built exe vs running from source."""
    ver = ytdlp_version() or "?"
    tail = [ln for ln in str(err).strip().splitlines() if ln.strip()][-1:]
    detail = ("  (" + tail[0].strip()[:200] + ")") if tail else ""
    base = t("m_nofmt_frozen", ver) if getattr(sys, "frozen", False) else t("m_nofmt_src", ver)
    return base + detail


def _duration(ffmpeg, src):
    """Length of a media file in seconds, None if unknown."""
    probe = Path(ffmpeg).with_name(Path(ffmpeg).name.replace("ffmpeg", "ffprobe"))
    if not probe.is_file():
        return None
    try:
        r = subprocess.run([str(probe), "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(src)],
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, creationflags=CREATE_NO_WINDOW, timeout=30)
        return float(r.stdout.strip()) or None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


class _FfmpegOutput(threading.Thread):
    """Reads what ffmpeg says: its position (from -progress) and, in between, error messages."""

    def __init__(self, stream):
        super().__init__(daemon=True)
        self.stream, self.seconds, self.changed, self.errors = stream, 0.0, time.monotonic(), []

    def run(self):
        for line in self.stream:
            key, equals, value = line.strip().partition("=")
            if key in ("out_time_us", "total_size") and value.strip().isdigit():
                now = int(value)
                if key == "out_time_us" and now / 1e6 > self.seconds:
                    self.seconds, self.changed = now / 1e6, time.monotonic()
            elif line.strip() and not (equals and key.replace("_", "").isalnum() and key.islower()):
                self.errors = [*self.errors, line.strip()][-20:]


def to_mp3(input_path, out_dir, bitrate, on_line, cancel=None, progress=None, limit=120):
    """Convert a local audio/video file to MP3 with ffmpeg. bitrate like '192k'. progress(0…1).
    limit: how many seconds ffmpeg may go on without getting any further."""
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError(t("no_ffmpeg"))
    src = Path(input_path)
    if not src.is_file():
        raise FileNotFoundError(src)
    out_dir = Path(out_dir) if out_dir else src.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    dest = out_dir / (src.stem + ".mp3")
    i = 1
    while dest.exists():
        dest = out_dir / f"{src.stem} ({i}).mp3"
        i += 1
    on_line("info", t("m_converting", src.name))
    length = _duration(ffmpeg, src) if progress else None
    cmd = [ffmpeg, "-y", "-nostats", "-loglevel", "error", "-progress", "pipe:1", "-i", str(src),
           "-vn", "-b:a", bitrate, "-ar", "44100", str(dest)]
    proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, encoding="utf-8", errors="replace", creationflags=CREATE_NO_WINDOW)
    said = _FfmpegOutput(proc.stdout)
    said.start()
    while True:
        try:
            proc.wait(timeout=0.2)
            break
        except subprocess.TimeoutExpired:
            stopped = cancel is not None and cancel.is_set()
            if stopped or time.monotonic() - said.changed > limit:
                proc.kill()
                proc.wait()
                proc.stdout.close()
                silent_unlink(dest)
                raise Cancelled if stopped else RuntimeError(t("ff_timeout"))
            if progress and length:
                progress(min(1.0, said.seconds / length))
    said.join(5)
    proc.stdout.close()
    if proc.returncode != 0:
        silent_unlink(dest)
        # ffmpeg's last line is usually just "Conversion failed!"; show the last few
        # meaningful lines so the real reason is visible
        raise RuntimeError(" | ".join(said.errors[-3:]) or t("ff_failed"))
    return dest
