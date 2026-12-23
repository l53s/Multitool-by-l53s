# Inventory of `l53s/Multitool-by-l53s` before the move

Taken on 2026-12-23, before the repository was renamed to `l53s/windows-multitool` (plan A). A rename keeps the history, tags, releases, assets, issues, stars and download counts, and redirects the old name.

## Repository

| | |
|---|---|
| Description | A fast, fully local Windows toolbox — 11 tools in one window: YouTube→MP3/MP4 downloader (up to 4K), media converter, duplicate finder, folder sorter, checksums, network tools, live CPU/GPU/RAM info, and backup. No account, no telemetry, no ads. Built in Python. |
| Website | https://github.com/l53s/Multitool-by-l53s/releases/latest |
| Topics | backup, customtkinter, desktop-app, open-source, python, system-information, toolbox, utility, windows, youtube-downloader, yt-dlp |
| Default branch / branches | main / main only |
| Commits on main | 35 |
| Stars / watchers / forks | 1 / 0 / 0 |
| Issues | none, open or closed |
| Discussions / Wiki / Pages | off / on / off |
| License | MIT |

## Tags and releases

No drafts are visible without signing in, no pre-releases. Every version from 1.0 to 1.3 has a tag and a release.

| Tag | Commit | Title | Published | Assets |
|---|---|---|---|---|
| v1.0 | `af7b463` | v1.0 - l53s multtool | 2026-12-12 | `Multitool.zip` (107232 bytes, 2 downloads) |
| v1.1 | `a1203b3` | v1.1 - Media, Backup & richer System info | 2026-12-16 | none |
| v1.2 | `96a2c8d` | v1.2 - White mode, in-menu settings & one-click updates | 2026-12-18 | none |
| v1.3 | `4e6e833` | v1.3 — Terminal, IP Lookup, Proxy Checker & Link Scanner | 2026-12-20 | none |

SHA256 of the only asset (downloaded and compared with the digest GitHub shows, they match):

```
a69ff42581d4139a87bffc8f8defb906da1ef0eb2d299702d796d6324ed108d4  v1.0/Multitool.zip
```

Download: https://github.com/l53s/Multitool-by-l53s/releases/download/v1.0/Multitool.zip

## Gaps

- None of the old releases has an `.exe` or a checksum file. The updater of older copies can therefore only open the release page for them.
- The notes of v1.1, v1.2 and v1.3 mention a `Multitool.zip`, but it isn't attached. GitHub's own *Source code (zip)* contains the same files. The old releases were left unchanged.
- `1.4.1` was in the code for one commit (`98aea77`) and was never tagged or released; it became part of 1.4.

## Hard-coded references

- `core.py`: `_REPO`
- `main.py`: `WEBSITE`

Both were changed to `l53s/windows-multitool`. README and RELEASING used relative links.

## Original release texts

<details><summary><b>v1.0</b> — v1.0 - l53s multtool</summary>

## l53s // MULTITOOL v1.0

An easy-to-use toolbox for Windows 10 / 11.

### Get started in 3 steps
1. Download **Multitool.zip** below and extract it (right-click → **Extract All**).
2. Double-click **`build_exe.bat`**.
3. Press **Y**. That's it.

`build_exe.bat` sets everything up for you: it installs what the tool needs, builds **`Multitool.exe`**
and opens the folder. From then on just double-click `Multitool.exe`, or pin it to Start or the taskbar.

> Only requirement: [Python](https://www.python.org/downloads/) must be installed
> (tick **"Add python.exe to PATH"** during setup).

### What's inside
- **System info**: live CPU, RAM, drives and uptime
- **Notes**: save paths with a name and open them in Explorer with one click
- **Sort folder**: sort files into folders by type
- **Duplicates**: find identical files and move copies to the Recycle Bin
- **Largest files**: see what takes up your disk space
- **Checksum**: MD5 / SHA1 / SHA256
- **Network**: IP, ping, port check, speed test
- **Cleanup**: empty folders and old temp files

4 languages · 5 color schemes · boot animation · **Check for updates** button that opens the latest release

### Safe to use
- Runs fully local, no account, no telemetry
- `build_exe.bat` shows exactly what it will install and asks before doing anything
- Files are only moved or deleted after confirmation, and duplicates go to the Recycle Bin

</details>

<details><summary><b>v1.1</b> — v1.1 - Media, Backup & richer System info</summary>

## l53s Multitool v1.1

### Media
- **Download** - paste a YouTube (and more) link and save it as MP3 (128-320 kbps) or MP4 (up to 4K). Optional browser login for age-restricted videos.
- **Convert** - turn local video/audio files into MP3 at the bitrate you choose.
- build_exe.bat now updates yt-dlp and builds ffmpeg straight into Multitool.exe, so Media works out of the box.

### Backup
- Export your notes and settings to a .zip and restore them in a new version, so everything carries over.

### System info
- Now shows CPU (name, cores/threads, clock), GPU(s) with driver version/date and a freshness estimate, plus RAM, drives and uptime.

### Look & feel
- 13 curated color schemes and a sidebar grouped into System / Files / Media / Network with collapsible headers.

**Get it:** download Multitool.zip, extract, run build_exe.bat, press Y.

</details>

<details><summary><b>v1.2</b> — v1.2 - White mode, in-menu settings & one-click updates</summary>

## What's new in v1.2

**New**
- 🌓 **Light / white mode** that works with all 13 color schemes
- 🔔 **What's-new bell** next to the title — shows the changes of the version you're running
- ⚙️ **Settings now live inside the menu** (no separate window), with a sticky **Apply** button
- ⬆️ **One-click update system**: check and update from inside the app, plus a start-up banner when an update is waiting
- 📊 **System info**: live **CPU/RAM usage** and **temperatures** (GPU + driver already shown)
- ✨ **Smooth slide-in animation** on every menu switch
- 🚀 **Start with Windows** (optional autostart) and a clean in-app **uninstall**
- ⚡ **Faster builds**: ffmpeg is bundled into the app and cached

**Fixes**
- Removed a wrong "driver up to date" status, added a download retry hint
- Fixed a black background in light mode when toggling at runtime
- Fixed nav tabs becoming invisible after a color change
- Loading screen now fully hides the UI rebuild

---

### Install
1. Download **Multitool.zip** below and extract it
2. Double-click **build_exe.bat** and press **Y**
3. **Multitool.exe** opens in the `dist` folder

> Only requirement: [Python 3.9+](https://www.python.org/downloads/) (tick *"Add python.exe to PATH"*).

Made by one person — Discord: **l53s**. Feedback and bug reports are very welcome 🙌

</details>

<details><summary><b>v1.3</b> — v1.3 — Terminal, IP Lookup, Proxy Checker & Link Scanner</summary>

## What's new in v1.3

**New modules**
- 🖥️ **Terminal** — a real terminal inside the app. Pick **PowerShell** or **CMD**, run commands and see the output live (ANSI colors, full UTF-8). Save editable multi-command **shortcuts**, type or paste **directly** in the terminal, and optionally run **as Administrator**.
- 🔎 **IP lookup** — enter an IP or host and pull everything public about it: location, ISP, ASN, timezone, reverse DNS and proxy/hosting flags.
- 🛰️ **Proxy checker** — paste a list or load a file and test every proxy at once. Handles `host:port` and `user:pass@host:port`, and shows which are **alive** (with latency) and which are **dead**.
- 🛡️ **Link scanner** — check a suspicious link for phishing/scam traits **before you open it**. Follows the redirect chain and flags look-alike brands, raw IPs, punycode, missing HTTPS, odd TLDs, shorteners and more, then gives a clear verdict.

**Quality of life**
- ⭐ **Favorites bar** — pin the modules you use most.
- 🔍 **Module search** — jump straight to any of the 15 modules by name.
- 🔔 **What's-new bell** now shows the full version history as collapsible tabs (current version open by default, older ones expand on demand).
- ⚡ **Faster builds** — `build_exe.bat` skips re-downloading yt-dlp/ffmpeg when they're already there (use `build_exe.bat update` to refresh them).

**Get it**
Download the zip under **Assets**, extract it, run `build_exe.bat` and press `Y`. Needs Python 3.9+.

---
Built by one person (me, l53s). I test as much as I can, but bugs can still slip through — sorry in advance! Ideas and bug reports are very welcome on Discord: **`l53s`**.

</details>
