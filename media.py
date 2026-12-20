"""Media download (yt-dlp) and conversion (ffmpeg) for the l53s Multitool.

Downloads need the Python package `yt-dlp`; audio extraction and merged MP4 need the
external `ffmpeg` program. Both are detected at runtime so the rest of the tool keeps
working even when they are missing — the Media pages then explain what to install.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

from l53s_ui.i18n import t

HOME = Path.home()
DOWNLOADS = HOME / "Downloads"
NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def _base_dir():
    # folder of the running exe / script, so an ffmpeg next to it is found
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).parent


def find_ffmpeg():
    """Return the path to ffmpeg, or None.
    Order: bundled inside the exe, then PATH, then next to the program."""
    exe = "ffmpeg.exe" if os.name == "nt" else "ffmpeg"
    # 1. bundled into the PyInstaller exe (build_exe.bat adds it)
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        cand = Path(meipass) / exe
        if cand.is_file():
            return str(cand)
    # 2. anywhere on PATH
    found = shutil.which("ffmpeg")
    if found:
        return found
    # 3. next to the program or in an ffmpeg/ folder beside it
    for cand in (_base_dir() / exe, _base_dir() / "ffmpeg" / exe,
                 _base_dir() / "ffmpeg" / "bin" / exe):
        if cand.is_file():
            return str(cand)
    return None


def ytdlp_version():
    """Return the installed yt-dlp version string, or None if it isn't installed."""
    try:
        import yt_dlp
        return getattr(yt_dlp.version, "__version__", "?")
    except Exception:
        return None


def _hook_factory(on_line):
    def hook(d):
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


def download(url, fmt, quality, out_dir, on_line, cookies_browser=None, audio_bitrate="192"):
    """fmt: 'mp3' or 'mp4'. quality: max height for mp4 (int) or None. on_line(tag, text).
    cookies_browser: a browser name (e.g. 'chrome') to borrow cookies from, or None.
    audio_bitrate: kbps for mp3 (e.g. '320', '192')."""
    import yt_dlp

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    ffmpeg = find_ffmpeg()
    opts = {
        "outtmpl": str(out_dir / "%(title).200B [%(id)s].%(ext)s"),
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "progress_hooks": [_hook_factory(on_line)],
        "restrictfilenames": False,
    }
    if ffmpeg:
        opts["ffmpeg_location"] = ffmpeg
    if cookies_browser:
        opts["cookiesfrombrowser"] = (cookies_browser,)

    if fmt == "mp3":
        if not ffmpeg:
            raise NeedFfmpeg()
        # bestaudio, fall back to best; ffmpeg then extracts the audio to mp3
        opts["format"] = "ba/b"
        opts["postprocessors"] = [{"key": "FFmpegExtractAudio",
                                   "preferredcodec": "mp3",
                                   "preferredquality": str(audio_bitrate)}]
    else:
        if ffmpeg:
            # bv*+ba = best video + best audio, merged by ffmpeg; /b = any single-file
            # fallback. Never relies on a muxed 'best' alone (YouTube often has none).
            opts["merge_output_format"] = "mp4"
            # prefer H.264 + AAC so the MP4 plays everywhere (VP9/AV1 in an mp4 fails
            # on many players, phones and TVs)
            opts["format_sort"] = ["vcodec:h264", "res", "acodec:m4a"]
            if quality:
                q = int(quality)
                opts["format"] = f"bv*[height<={q}]+ba/b[height<={q}]/bv*+ba/b"
            else:
                opts["format"] = "bv*+ba/b"
        else:
            # no ffmpeg → only a single already-combined file is possible; prefer a
            # real .mp4 so the result actually plays as one, and warn if none exists
            if quality:
                q = int(quality)
                opts["format"] = f"b[ext=mp4][height<={q}]/b[ext=mp4]/b[height<={q}]/b"
            else:
                opts["format"] = "b[ext=mp4]/b"

    def _is_botcheck(m):
        return ("sign in to confirm" in m or "not a bot" in m
                or "confirm you" in m and "bot" in m or "use --cookies" in m)

    def _run(o):
        with yt_dlp.YoutubeDL(o) as ydl:
            return ydl.extract_info(url, download=True)

    on_line("info", t("m_fetching", url))
    try:
        info = _run(opts)
    except Exception as e:
        msg = str(e).lower()
        if _is_botcheck(msg):
            raise BotCheck()
        if "requested format is not available" in msg:
            if not ffmpeg:
                raise NeedFfmpeg()
            # ffmpeg is here but the chosen quality had no match — retry with the
            # most permissive selector before giving up.
            on_line("warn", "that quality was not available, retrying with best available …")
            opts2 = dict(opts)
            opts2["format"] = "bv*+ba/b/bv+ba"
            try:
                info = _run(opts2)
            except Exception as e2:
                m2 = str(e2).lower()
                if _is_botcheck(m2):
                    raise BotCheck()
                raise RuntimeError(_extract_hint(e2))
        elif any(k in msg for k in ("unable to extract", "nsig", "player response",
                                    "precondition check", "failed to extract")):
            raise RuntimeError(_extract_hint(e))
        else:
            raise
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


def to_mp3(input_path, out_dir, bitrate, on_line):
    """Convert a local audio/video file to MP3 with ffmpeg. bitrate like '192k'."""
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError("ffmpeg is required. See the note on this page.")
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
    cmd = [ffmpeg, "-y", "-i", str(src), "-vn", "-b:a", bitrate, "-ar", "44100", str(dest)]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", creationflags=NO_WINDOW, timeout=1800)
    except subprocess.TimeoutExpired:
        _silent_unlink(dest)
        raise RuntimeError("ffmpeg timed out")
    if proc.returncode != 0:
        _silent_unlink(dest)
        # ffmpeg's last line is usually just "Conversion failed!"; show the last few
        # meaningful lines so the real reason is visible
        lines = [ln.strip() for ln in (proc.stderr or "").strip().splitlines() if ln.strip()]
        raise RuntimeError(" | ".join(lines[-3:]) or "ffmpeg failed")
    return dest


def _silent_unlink(path):
    try:
        Path(path).unlink()
    except OSError:
        pass
